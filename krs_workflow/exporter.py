import csv
import hashlib
import json
import os
import re
from pathlib import Path
import shutil
import time
import uuid
from filelock import FileLock
from .models import RunConfig
from .resources import ResourceGuard, ResourcePause, ResourceUnavailable
from .storage import atomic_json, hash_file, json_text


def csv_value(value):
    if value is None: return ""
    if isinstance(value, (dict, list)): value = json_text(value)
    value = str(value)
    if value.lstrip().startswith(("=", "+", "-", "@")) or value.startswith(("\t", "\r", "\n")):
        return "'" + value
    return value


def verify_evidence(store, guard=None):
    if store.db.execute("PRAGMA quick_check").fetchone()[0] != "ok": raise ValueError("DATABASE_INTEGRITY_ERROR")
    if hash_file(store.root / store.get("input_path")) != store.get("input_sha256"):
        raise ValueError("INPUT_INTEGRITY_ERROR")
    seen = set()
    for row in store.db.execute("SELECT id,receipt,state FROM attempts"):
        if guard: guard.check()
        if row["state"] != "APPLIED": raise ValueError("UNRECOVERED_ATTEMPT")
        receipt = json.loads((store.root / row["receipt"]).read_text(encoding="utf-8"))
        if receipt["request_id"] != row["id"]: raise ValueError("RECEIPT_IDENTITY_ERROR")
        if receipt.get("raw_path") and receipt["raw_path"] not in seen:
            store.read_raw(receipt)
            if guard: guard.check()
            seen.add(receipt["raw_path"])
    return len(seen)


def _company(store, row):
    if row["assessment"]: return json.loads(row["assessment"])
    return {"krs": row["krs"], "company": {}, "status": "PENDING", "verdict": "UNDETERMINED",
            "completeness": "UNAVAILABLE", "issues": ["PLAN_PENDING"], "mentions": [], "sources": []}


def input_rows(store):
    for row in store.db.execute("SELECT * FROM inputs ORDER BY seq"):
        yield {"wiersz_id": row["seq"], "karta": row["sheet"], "numer_wiersza": row["row_number"],
               "krs_oryginalny": json.loads(row["original"]), "krs": row["krs"], "status": row["status"],
               "duplikat_wiersza": row["duplicate_of"], "kod_przyczyny": row["issue"], "emis_id": row["source_id"]}


def company_rows(store, year=None, positives=False):
    for row in store.db.execute("SELECT * FROM companies ORDER BY krs"):
        a = _company(store, row)
        selected = a["mentions"] if year is None else [m for m in a["mentions"] if m["period"]["year"] == year]
        if positives and not selected: continue
        company = a["company"]
        yield {"run_id": store.get("run_id"), "krs": row["krs"], "nazwa": company.get("nazwa"),
               "nip": company.get("nip"), "regon": company.get("regon"), "stan_techniczny": a["status"],
               "werdykt": a["verdict"], "kompletnosc": a["completeness"],
               "lata": sorted({m["period"]["year"] for m in a["mentions"] if m["period"]["year"] is not None}),
               "wybrany_rok": year, "wzmianka_w_wybranym_roku": bool(selected) if year else None,
               "kod_braku_danych_firmy": None if company.get("nazwa") else "NAME_NOT_AVAILABLE_IN_SUPPORTED_CURRENT_SOURCE",
               "liczba_wzmianek": len(a["mentions"]), "dowody": a["sources"], "wyjatki": a["issues"],
               "stan_zrodla": company.get("stan_zrodla")}


def mention_rows(store, year=None):
    for row in store.db.execute("SELECT * FROM companies ORDER BY krs"):
        a = _company(store, row)
        for m in a["mentions"]:
            p = m["period"]
            if year is not None and p["year"] != year: continue
            yield {"krs": row["krs"], "zakres_sf": m["scope"], "okres_oryginalny": p["raw"], "data_od": p["start"],
                   "data_do": p["end"], "rok": p["year"], "jakosc_okresu": p["status"], "stan_wpisu": m["entry_state"],
                   "dowody": m["sources"]}


def exception_rows(store):
    for row in store.db.execute("SELECT seq,krs,issue FROM inputs WHERE status='INVALID_INPUT' ORDER BY seq"):
        yield {"wiersz_id": row["seq"], "krs": row["krs"], "kod": row["issue"], "akcja": "Popraw wejście i utwórz nowy przebieg"}
    for row in store.db.execute("SELECT * FROM companies ORDER BY krs"):
        a = _company(store, row)
        for issue in a["issues"]:
            yield {"wiersz_id": None, "krs": row["krs"], "kod": issue, "akcja": "Sprawdź wskazane dowody; nie traktuj jako braku badania"}


TABLES = {
    "wejscie_statusy": (["wiersz_id", "karta", "numer_wiersza", "krs_oryginalny", "krs", "status", "duplikat_wiersza", "kod_przyczyny", "emis_id"], input_rows),
    "firmy_statusy": (["run_id","krs","nazwa","nip","regon","stan_techniczny","werdykt","kompletnosc","lata","wybrany_rok","wzmianka_w_wybranym_roku","kod_braku_danych_firmy","liczba_wzmianek","dowody","wyjatki","stan_zrodla"], company_rows),
    "firmy_z_opinia": (["run_id","krs","nazwa","nip","regon","stan_techniczny","werdykt","kompletnosc","lata","wybrany_rok","wzmianka_w_wybranym_roku","kod_braku_danych_firmy","liczba_wzmianek","dowody","wyjatki","stan_zrodla"], company_rows),
    "opinie_okresy": (["krs","zakres_sf","okres_oryginalny","data_od","data_do","rok","jakosc_okresu","stan_wpisu","dowody"], mention_rows),
    "wyjatki": (["wiersz_id","krs","kod","akcja"], exception_rows)
}


def export_run(store, year=None, guard=None, crash_hook=None):
    s = store
    config = RunConfig.model_validate(s.get("config"))
    crash_hook = crash_hook or (lambda stage: None)
    with FileLock(str(s.root / ".run.lock"), timeout=0):
        old_status = s.get("status")
        if not s.get('import_complete', False):
            if old_status != 'FAILED':
                s.status('NEEDS_INPUT', s.get('reason') or {'code': 'COMPLETE_IMPORT_FIRST'})
            if guard: guard.close()
            raise ValueError('COMPLETE_IMPORT_FIRST: ukończ import przed eksportem')
        resume = s.get('export_resume') if old_status == 'EXPORTING' else None
        resume = resume or {'status': old_status, 'reason': s.get('reason')}
        folder = None
        try:
            if old_status in {"IMPORTING", "CREATED", "FAILED"} or s.get("N_rows") is None:
                raise ValueError("Przebieg wymaga importu lub odzyskania przed eksportem")
            exports = s.root / 'exports'
            for partial in exports.glob('.partial-*'):
                if re.fullmatch(r'\.partial-[a-f0-9]{32}', partial.name) and partial.is_dir() and not partial.is_symlink():
                    shutil.rmtree(partial)
            guard = guard or ResourceGuard(s.root, config)
            counts = s.check_balance()
            raw_count = verify_evidence(s)
            final_status = 'NEEDS_INPUT' if resume['status'] == 'NEEDS_INPUT' else 'PAUSED'
            if not counts["pending_tasks"]:
                exceptions = bool(counts["input_statuses"].get("INVALID_INPUT"))
                for row in s.db.execute("SELECT * FROM companies"):
                    a = _company(s, row)
                    exceptions |= a["status"] != "RESOLVED" or bool(a["issues"])
                final_status = "COMPLETED_WITH_EXCEPTIONS" if exceptions else "COMPLETED"
                if counts["N_rows"] == 0: final_status = "NEEDS_INPUT"
            digest = hashlib.sha256(json_text({"run":s.get("run_id"),"year":year,"counts":counts,
                       "parser":s.get("parser_version"),"interpretation":s.get("interpretation_id",0),
                       "export_version":"1.1.1","status":final_status}).encode()).hexdigest()[:20]
            final_reason = None if final_status.startswith('COMPLETED') else resume['reason'] or {'code':'PARTIAL_EXPORT'}
            exports = s.root / "exports"
            exports.mkdir(exist_ok=True)
            target = exports / digest
            if target.exists():
                manifest = json.loads((target / "wydanie.json").read_text(encoding="utf-8"))
                for name, sha in manifest["sha256"].items():
                    if hash_file(target/name) != sha: raise ValueError("EXPORT_INTEGRITY_ERROR")
                s.set('latest_export', str(target.relative_to(s.root)))
                s.set('export_resume', None)
                s.status(final_status, final_reason)
                return target
            s.set('export_resume', {'status': final_status, 'reason': final_reason})
            s.status("EXPORTING")
            folder = exports / (".partial-" + uuid.uuid4().hex)
            folder.mkdir()
            table_counts = {}
            for name, (fields, getter) in TABLES.items():
                args = {"year":year} if name in {"firmy_statusy","firmy_z_opinia","opinie_okresy"} else {}
                if name == "firmy_z_opinia": args["positives"] = True
                count = 0
                with (folder/(name+".csv")).open("w",encoding="utf-8-sig",newline="") as cf, (folder/(name+".json")).open("w",encoding="utf-8") as jf:
                    writer=csv.DictWriter(cf,fieldnames=fields,delimiter=";",lineterminator="\n")
                    writer.writeheader(); jf.write("[")
                    for data in getter(s, **args):
                        if count: jf.write(",\n")
                        text=json_text(data); jf.write(text)
                        writer.writerow({k:csv_value(data.get(k)) for k in fields})
                        guard.account(len(text.encode("utf-8"))*3 + 256)
                        if count % 100 == 0: guard.check(reserve=65536)
                        count += 1
                    jf.write("]\n")
                table_counts[name]=count
                crash_hook("during_export")
            summary={**counts,"status":final_status,"run_id":s.get("run_id"),"history":"CURRENT_AND_FULL","year_filter":year,
                     "table_counts":table_counts,"raw_files_verified":raw_count,"peak_rss_bytes":s.get("peak_rss_bytes",0),
                     "config":s.get("config"),"parser_version":s.get("parser_version"),"interpretation_id":s.get("interpretation_id",0),
                     "note":"Wzmianka w KRS; brak wzmianki nie dowodzi braku badania. Kompletność dotyczy wybranego planu źródeł."}
            if table_counts["wejscie_statusy"] != counts["N_rows"] or table_counts["firmy_statusy"] != counts["N_valid_unique"]:
                raise ValueError("EXPORT_BALANCE_ERROR")
            atomic_json(folder/"podsumowanie.json",summary)
            (folder/"podsumowanie.md").write_text(
                f"# Wynik przebiegu {s.get('run_id')}\n\nStan: **{final_status}**.\n\n"
                f"Wiersze wejściowe: {counts['N_rows']}; unikalne KRS: {counts['N_valid_unique']}; "
                f"oczekujące zadania: {counts['pending_tasks']}; wyjątki: {table_counts['wyjatki']}.\n\n"
                +summary["note"]+"\n\nCSV: UTF-8 z BOM i średnik. W Excelu importuj kolumny identyfikatorów jako tekst; JSON zachowuje typy i zera wiodące. "
                "Znaki formuł w CSV są neutralizowane apostrofem. JSON zachowuje oryginalne wartości. "
                "Filtr roku dotyczy tabeli okresów i dodatniego podzbioru firm; pełne statusy nadal rozliczają całą listę. "
                "Daty pobrania są w referencjach receipts w katalogu przebiegu.\n",encoding="utf-8")
            hashes={p.name:hash_file(p) for p in folder.iterdir() if p.is_file()}
            atomic_json(folder/"wydanie.json",{"sha256":hashes,"summary":summary})
            os.replace(folder,target)
            s.set("latest_export",str(target.relative_to(s.root)))
            s.set('export_resume', None)
            s.status(final_status, final_reason)
            return target
        except ResourceUnavailable as e:
            if folder and folder.exists(): shutil.rmtree(folder)
            s.status("NEEDS_INPUT", {"code": str(e)})
            raise
        except ResourcePause as e:
            if folder and folder.exists(): shutil.rmtree(folder)
            s.status("PAUSED",{"code":str(e)})
            raise
        except Exception as e:
            if folder and folder.exists(): shutil.rmtree(folder)
            s.db.rollback()
            s.status("FAILED",{"code":"EXPORT_FAILED","detail":str(e)})
            raise
        finally:
            if guard: guard.close()
