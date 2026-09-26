import json
import os
from pathlib import Path
import shutil
import sqlite3
import time
import uuid
from filelock import FileLock
from .assessment import assess
from .engine import Engine
from .exporter import verify_evidence
from .parser import parse_source, PARSER_VERSION
from .resources import NoResourceGuard, ResourceGuard
from .models import RunConfig
from . import __version__
from .storage import Store, json_text


def reparse(source_dir, target_dir, guard_factory=None):
    source_dir, target_dir = Path(source_dir).resolve(), Path(target_dir).resolve()
    if target_dir.is_relative_to(source_dir): raise ValueError("Reparse wymaga osobnego katalogu poza źródłem")
    if target_dir.exists(): raise FileExistsError(target_dir)
    staging = target_dir.parent / ('.reparse-' + uuid.uuid4().hex)
    guard, s = None, None
    try:
        with FileLock(str(source_dir / '.run.lock'), timeout=0):
            original = Store(source_dir)
            try:
                config = RunConfig.model_validate(original.get('config'))
                guard = (guard_factory or ResourceGuard)(target_dir, config)
                excluded = {'.run.lock', 'exports', 'state.sqlite', 'state.sqlite-wal', 'state.sqlite-shm'}
                copy_bytes = sum(p.stat().st_size for p in source_dir.rglob('*')
                                 if p.is_file() and not excluded.intersection(p.relative_to(source_dir).parts))
                db_bytes = original.db.execute('PRAGMA page_count').fetchone()[0] * original.db.execute('PRAGMA page_size').fetchone()[0]
                guard.check(reserve=copy_bytes + db_bytes + 2 * config.max_response_bytes)
                verify_evidence(original, guard)
                target_dir.parent.mkdir(parents=True, exist_ok=True)
                guard.root = staging

                def copy_checked(src, dst):
                    with open(src, 'rb') as incoming, open(dst, 'xb') as outgoing:
                        if os.name != 'nt': os.chmod(dst, 0o600)
                        while chunk := incoming.read(1024 * 1024):
                            guard.check(reserve=len(chunk))
                            outgoing.write(chunk)
                            guard.account(len(chunk))
                        outgoing.flush()
                        os.fsync(outgoing.fileno())
                    guard.check()
                    return dst

                shutil.copytree(source_dir, staging, ignore=shutil.ignore_patterns(*excluded), copy_function=copy_checked)
                # SQLite backup includes committed WAL data without modifying the original run.
                dest = sqlite3.connect(staging / 'state.sqlite')
                try:
                    original.db.backup(dest, pages=256, progress=lambda *args: guard.check(reserve=1024*1024))
                finally: dest.close()
            finally: original.close()
        s = Store(staging)
        verify_evidence(s, guard)
        s.set("parent_run_id",s.get("run_id")); s.set("run_id",uuid.uuid4().hex)
        s.set("interpretation_id",uuid.uuid4().hex); s.set("parser_version",PARSER_VERSION)
        s.set('version', __version__); s.set('environment', guard.environment)
        s.set('export_resume', None)
        s.set("created_at",time.time()); s.set("latest_export",None)
        with s.db:
            for task in s.db.execute("SELECT * FROM tasks WHERE status='DONE'"):
                guard.check()
                result=json.loads(task["result"])
                receipt=json.loads((s.root/result["observation"]).read_text(encoding="utf-8"))
                if receipt["http_status"]==200 and not receipt["error"]:
                    result["parsed"]=parse_source(s.read_raw(receipt),task["krs"],task["kind"],task["registry"]).model_dump(mode="json")
                    guard.check()
                    s.db.execute("UPDATE tasks SET result=? WHERE id=?",(json_text(result),task["id"]))
            engine=Engine(s,guard=guard)
            try:
                for row in s.db.execute("SELECT krs FROM companies"):
                    guard.check()
                    engine.finalize_company(row[0])
                    guard.check()
            finally: engine.transport.close()
        guard.check(reserve=65536)
        s.set('peak_rss_bytes', guard.peak_rss)
        s.status("READY" if not s.pending() else "PAUSED",{"code":"OFFLINE_REPARSE"})
        s.close(); s = None
        guard.close()
        if target_dir.exists(): raise FileExistsError(target_dir)
        os.rename(staging, target_dir)
        return Store(target_dir)
    except BaseException:
        if s: s.close()
        if staging.exists(): shutil.rmtree(staging)
        raise
    finally:
        if guard: guard.close()


def recover_failed(s):
    with FileLock(str(s.root/".run.lock"),timeout=0):
        s.check_balance()
        engine=Engine(s,guard=NoResourceGuard())
        engine.recover()
        verify_evidence(s)
        s.status("PAUSED" if s.pending() else "READY",{"code":"RECOVERED_AND_VERIFIED"})


def plan(s, safety_factor=2.0):
    counts=s.counts()
    count=s.get("sample_response_count",0)
    total=s.get("total_response_bytes",0)
    maximum=s.get("max_response_bytes_seen",0)
    remaining=counts["pending_tasks"]
    average=total/count if count else None
    # Evidence-based conservative maximum from this sample, explicitly not a worst-case bound.
    maximum=maximum or None
    db_bytes=sum(p.stat().st_size for p in s.root.glob("state.sqlite*") if p.is_file())
    db_growth=max(0,db_bytes-s.get("import_database_bytes",db_bytes))
    measured_rows,assessment_bytes=s.db.execute("SELECT COUNT(assessment),COALESCE(SUM(length(CAST(assessment AS BLOB))),0) FROM companies").fetchone()
    input_bytes=s.db.execute("SELECT COALESCE(SUM(length(CAST(data AS BLOB))),0) FROM inputs").fetchone()[0]
    raw_projection=int(remaining*maximum*safety_factor) if maximum else None
    db_projection=int(remaining*db_growth/max(counts['attempts'],1)*safety_factor) if count else None
    export_projection=int((assessment_bytes/max(measured_rows,1)*counts['N_valid_unique']+input_bytes)*4*safety_factor) if measured_rows else None
    # Current disk use is measured only once per plan, not for every queue iteration.
    current_bytes=sum(p.stat().st_size for p in s.root.rglob('*') if p.is_file())
    projected=current_bytes+raw_projection+db_projection+export_projection if None not in (raw_projection,db_projection,export_projection) else None
    return {**counts,"history":"CURRENT_AND_FULL","base_requests":counts["tasks"],
            "max_total_attempts":counts["tasks"]*s.get("config")["max_attempts"],
            "remaining_raw_projection_bytes":raw_projection,"remaining_database_projection_bytes":db_projection,
            "export_projection_bytes":export_projection,"current_run_bytes":current_bytes,"projected_total_bytes":projected,
            "fits_configured_budget":projected<=s.get('config')['max_run_disk_mib']*1024*1024 if projected is not None else None,
            "sample_responses":count,"sample_mean_bytes":average,"sample_max_bytes":maximum,
            "safety_factor":safety_factor,"projection_note":"RAW: maksimum próbki; baza: przyrost na próbę; eksport: rozmiar ocen i wejścia razy 4. Współczynnik zapasu stosowany do wszystkich trzech. To prognoza, nie gwarancja; kontrola miejsca działa podczas pracy."}
