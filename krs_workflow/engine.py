import datetime as dt
from email.utils import parsedate_to_datetime
import json
import math
from pathlib import Path
import time
import uuid
from filelock import FileLock
from .models import RunConfig, SourceObservation, FetchAction, RetryAction
from .parser import parse_source, PARSER_VERSION
from .assessment import assess
from .resources import ResourceGuard, ResourcePause, ResourceUnavailable
from .storage import Store, atomic_json, json_text
from .transport import HttpTransport, endpoint
from .importer import header_key


class RealClock:
    def now(self): return time.time()
    def sleep(self, seconds): time.sleep(seconds)


def retry_after(value, now):
    if value is None: return 0
    try:
        seconds = float(value)
        return max(0, seconds) if math.isfinite(seconds) else 0
    except (ValueError, TypeError):
        try:
            date = parsedate_to_datetime(value)
            if date.tzinfo is None: date = date.replace(tzinfo=dt.timezone.utc)
            return max(0, date.timestamp() - now)
        except (TypeError, ValueError, OverflowError): return 0


class Engine:
    def __init__(self, store: Store, transport=None, clock=None, guard=None, crash_hook=None):
        self.store = store
        self.config = RunConfig.model_validate(store.get("config"))
        self.clock = clock or RealClock()
        self.transport = transport or HttpTransport(self.config)
        self.guard = guard
        self.crash_hook = crash_hook or (lambda stage: None)

    def finalize_company(self, krs):
        rows = list(self.store.db.execute("SELECT status,result,kind,registry,due FROM tasks WHERE krs=? ORDER BY kind", (krs,)))
        results = [json.loads(r["result"]) for r in rows if r["status"] == "DONE"]
        if not results: return
        assessment = assess(krs, results, all(r["status"] == "DONE" for r in rows))
        unfinished = [r for r in rows if r["status"] != "DONE"]
        if unfinished:
            nxt = min(unfinished, key=lambda r:r["due"])
            assessment.next_action = (RetryAction(kind="RETRY_LATER", krs=krs, at=nxt["due"]) if nxt["status"]=="RETRY_WAIT"
                                      else FetchAction(kind="FETCH_CURRENT" if nxt["kind"]=="current" else "FETCH_FULL", krs=krs, registry=nxt["registry"]))
        known = {}
        for row in self.store.db.execute("SELECT data FROM inputs WHERE krs=?", (krs,)):
            for field, value in json.loads(row[0]).items():
                key = header_key(field.split(":", 1)[1])
                if key in {"nazwa", "nazwafirmy", "companyname", "nip"} and value is not None and str(value).strip():
                    target = "nip" if key == "nip" else "nazwa"
                    normalized = str(value).strip().casefold()
                    if target in known and known[target] != normalized:
                        assessment.issues.append("INPUT_SOURCE_CONFLICT:" + target)
                    known.setdefault(target, normalized)
                    actual = assessment.company.get(target)
                    if actual is not None and str(actual).strip().casefold() != normalized:
                        assessment.issues.append("INPUT_API_CONFLICT:" + target)
        assessment.issues = sorted(set(assessment.issues))
        self.store.db.execute("UPDATE companies SET assessment=? WHERE krs=?", (assessment.model_dump_json(), krs))

    def apply_receipt(self, receipt):
        receipt = SourceObservation.model_validate(receipt).model_dump()
        s, now = self.store, receipt["finished"]
        attempt = s.db.execute("SELECT * FROM attempts WHERE id=?", (receipt["request_id"],)).fetchone()
        if not attempt or attempt["state"] == "APPLIED": return
        task = s.db.execute("SELECT * FROM tasks WHERE id=?", (attempt["task_id"],)).fetchone()
        remaining_before = s.pending()
        if receipt["krs"] != task["krs"] or receipt["kind"] != task["kind"] or receipt["registry"] != task["registry"]:
            raise ValueError("RECEIPT_IDENTITY_ERROR")
        body = s.read_raw(receipt)
        code, error = receipt["http_status"], receipt["error"]
        ref = f"receipts/{receipt['request_id']}.json"
        result = {"observation": ref, "retrieved_at": dt.datetime.fromtimestamp(now, dt.timezone.utc).isoformat(), "issues": [], "parsed": None}
        transient = code is None or code == 429 or code is not None and code >= 500
        if error in {"RESPONSE_TOO_LARGE", "RESOURCE_LIMIT"}: transient = False
        delay = retry_after(receipt["headers"].get("Retry-After"), now)
        protective = None
        if code in (401, 403): protective = {"code": "HTTP_ACCESS_DENIED", "http_status": code}
        with s.db:
            if code == 200 and not error and receipt["bytes"]:
                s.set("sample_response_count", s.get("sample_response_count", 0) + 1)
                s.set("total_response_bytes", s.get("total_response_bytes", 0) + receipt["bytes"])
                s.set("max_response_bytes_seen", max(s.get("max_response_bytes_seen", 0), receipt["bytes"]))
            if code == 429:
                pause = max(delay, [5,30,120,600][min(task["attempts"]-1,3)])
                s.set("pause_until", max(s.get("pause_until", 0), now + pause))
            transport_failure = code is None or code is not None and code >= 500
            if transport_failure:
                failures = s.get("consecutive_failures", 0) + 1
                s.set("consecutive_failures", failures)
                if s.get("breaker_open", False):
                    cycles = s.get("failed_recovery_cycles", 0) + 1
                    s.set("failed_recovery_cycles", cycles)
                    if cycles >= 3: protective = {"code": "CIRCUIT_BREAKER_EXHAUSTED"}
                    s.set("pause_until", max(s.get("pause_until", 0), now + 900))
                elif failures >= 5:
                    s.set("breaker_open", True)
                    s.set("pause_until", max(s.get("pause_until", 0), now + 900))
            elif code != 429 and code not in (401,403):
                s.set("consecutive_failures", 0)
                s.set("breaker_open", False)
            if protective:
                # The failed attempt remains counted. An explicit continue is required for access errors.
                due = now + delay
                if task["attempts"] < self.config.max_attempts:
                    s.db.execute("UPDATE tasks SET status='RETRY_WAIT',due=? WHERE id=?", (due, task["id"]))
                else:
                    result["issues"] = ["ATTEMPT_LIMIT", protective["code"]]
                    result["terminal_error"] = True
                    s.db.execute("UPDATE tasks SET status='DONE',result=? WHERE id=?", (json_text(result), task["id"]))
                s.set("status", "NEEDS_INPUT"); s.set("reason", protective)
            elif transient and task["attempts"] < self.config.max_attempts:
                backoff = [5,30,120,600][min(task["attempts"]-1,3)]
                s.db.execute("UPDATE tasks SET status='RETRY_WAIT',due=? WHERE id=?", (now + max(backoff, delay), task["id"]))
            else:
                if code == 200 and not error and body is not None:
                    result["parsed"] = parse_source(body, task["krs"], task["kind"], task["registry"]).model_dump(mode="json")
                else:
                    result["issues"] = [error or f"HTTP_{code}"]
                    result["terminal_error"] = transient or bool(error)
                s.db.execute("UPDATE tasks SET status='DONE',result=? WHERE id=?", (json_text(result), task["id"]))
            s.db.execute("UPDATE attempts SET state='APPLIED',receipt=? WHERE id=?", (ref, receipt["request_id"]))
            if task["status"] != "DONE" and s.db.execute("SELECT status FROM tasks WHERE id=?", (task["id"],)).fetchone()[0] == "DONE":
                s.set("remaining_tasks", max(0, remaining_before - 1))
            s.event(now, "OBSERVATION_APPLIED", request_id=receipt["request_id"], task_id=task["id"], http_status=code, error=error)
            self.finalize_company(task["krs"])

    def recover(self):
        start = time.monotonic()
        s = self.store
        for attempt in s.db.execute("SELECT * FROM attempts WHERE state='INFLIGHT'").fetchall():
            path = s.root / "receipts" / f"{attempt['id']}.json"
            if path.exists():
                self.apply_receipt(json.loads(path.read_text(encoding="utf-8")))
            else:
                task = s.db.execute("SELECT * FROM tasks WHERE id=?", (attempt["task_id"],)).fetchone()
                receipt = {"request_id": attempt["id"], "krs": task["krs"], "kind": task["kind"], "registry": task["registry"],
                           "url": endpoint(task["krs"],task["kind"],task["registry"]), "started": attempt["started"],
                           "finished": self.clock.now(), "http_status": None, "headers": {}, "error": "INTERRUPTED_NO_RECEIPT",
                           "raw_path": None, "sha256": None, "bytes": 0}
                atomic_json(path, receipt)
                self.apply_receipt(receipt)
        s.set("last_recovery_seconds", time.monotonic() - start)
        s.db.commit()
        if s.get("last_recovery_seconds") > self.config.resume_deadline_s:
            raise ResourcePause("RESUME_DEADLINE")

    def run(self, budget=None, wait=False, continue_after_input=False):
        s = self.store
        budget = budget if budget is not None else self.config.session_budget
        if budget <= 0: raise ValueError("Budżet musi być dodatni")
        with FileLock(str(s.root / ".run.lock"), timeout=0):
            try:
                if s.get("status") == "NEEDS_INPUT" and not continue_after_input: return s.get("status")
                if s.get("failed_recovery_cycles", 0) >= 3:
                    s.status("NEEDS_INPUT", {"code": "CIRCUIT_BREAKER_EXHAUSTED", "action": "NEW_RUN_AFTER_RESOLVING_API_FAILURE"})
                    return "NEEDS_INPUT"
                if not s.get("import_complete", False):
                    s.status("NEEDS_INPUT", {"code": "COMPLETE_IMPORT_FIRST"}); return "NEEDS_INPUT"
                if s.get("status") == "FAILED": raise ValueError("FAILED: napraw przyczynę i użyj osobnej procedury odzyskania")
                s.check_balance()
                if not self.guard: self.guard = ResourceGuard(s.root, self.config)
                s.set("environment", self.guard.environment)
                self.recover()
                if s.get("status") == "NEEDS_INPUT" and not continue_after_input: return "NEEDS_INPUT"
                s.set("parser_version", PARSER_VERSION)
                from .operations import plan
                projection = plan(s)
                if projection["fits_configured_budget"] is False:
                    s.status("PAUSED", {"code": "PROJECTED_DISK_BUDGET", "projection": projection})
                    return "PAUSED"
                s.set("session_budget", budget)
                s.status("RUNNING")
                used = 0
                while s.pending():
                    self.guard.check(reserve=self.config.max_response_bytes * 2)
                    if used >= budget:
                        s.status("PAUSED", {"code": "SESSION_BUDGET", "used": used}); return "PAUSED"
                    now = self.clock.now()
                    pause_until = s.get("pause_until", 0)
                    if pause_until > now:
                        if not wait:
                            s.status("PAUSED", {"code": "GLOBAL_PAUSE", "resume_at": pause_until}); return "PAUSED"
                        self.clock.sleep(min(1, pause_until-now)); continue
                    task = s.db.execute("SELECT * FROM tasks WHERE status='PENDING' AND due<=? ORDER BY id LIMIT 1", (now,)).fetchone()
                    if not task:
                        task = s.db.execute("SELECT * FROM tasks WHERE status='RETRY_WAIT' AND due<=? ORDER BY due,id LIMIT 1", (now,)).fetchone()
                    if not task:
                        next_due = s.db.execute("SELECT MIN(due) FROM tasks WHERE status!='DONE'").fetchone()[0]
                        if not wait:
                            s.status("PAUSED", {"code": "RETRY_WAIT", "resume_at": next_due}); return "PAUSED"
                        self.clock.sleep(min(1, max(0.01, (next_due or now+1)-now))); continue
                    next_request = s.get("next_request_at", 0)
                    if next_request > now:
                        self.clock.sleep(min(1, next_request-now)); continue
                    request_id = uuid.uuid4().hex
                    with s.db:
                        s.db.execute("INSERT INTO attempts VALUES(?,?,?,'INFLIGHT',NULL)", (request_id, task["id"], now))
                        s.db.execute("UPDATE tasks SET status='FETCHING',attempts=attempts+1 WHERE id=?", (task["id"],))
                        s.set("next_request_at", now + self.config.request_interval)
                        s.event(now, "REQUEST_STARTED", request_id=request_id, task_id=task["id"])
                    used += 1
                    response = self.transport.fetch(task["krs"], task["kind"], task["registry"], self.guard)
                    raw_path, digest = (None, None)
                    if response.body is not None:
                        self.guard.check(reserve=len(response.body)*2)
                        raw_path, digest = s.archive(response.body)
                        self.guard.account(len(response.body))  # conservative if identical raw already exists
                    self.crash_hook("after_raw")
                    receipt = {"request_id": request_id, "krs": task["krs"], "kind": task["kind"], "registry": task["registry"],
                               "url": endpoint(task["krs"],task["kind"],task["registry"]), "started": now, "finished": self.clock.now(),
                               "http_status": response.status, "headers": response.headers, "error": response.error,
                               "raw_path": raw_path, "sha256": digest, "bytes": len(response.body) if response.body is not None else 0}
                    atomic_json(s.root / "receipts" / f"{request_id}.json", receipt)
                    self.guard.account(len(json_text(receipt).encode("utf-8"))+1)
                    self.crash_hook("before_transaction")
                    self.apply_receipt(receipt)
                    if s.get("status") == "NEEDS_INPUT": s.manifest(); return "NEEDS_INPUT"
                s.check_balance()
                s.status("READY", {"code": "READY_FOR_EXPORT"})
                return "READY"
            except ResourceUnavailable as e:
                s.status("NEEDS_INPUT", {"code": str(e)})
                return "NEEDS_INPUT"
            except ResourcePause as e:
                s.status("PAUSED", {"code": str(e)})
                return "PAUSED"
            except Exception as e:
                s.db.rollback()
                s.status("FAILED", {"code": type(e).__name__, "detail": str(e)})
                raise
            finally:
                if self.guard:
                    s.set("peak_rss_bytes", max(s.get("peak_rss_bytes", 0), self.guard.peak_rss))
                    s.db.commit()
                    self.guard.close()
                close = getattr(self.transport, "close", None)
                if close: close()
