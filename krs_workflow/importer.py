import csv
import hashlib
import json
import math
from pathlib import Path
import re
import shutil
import time
import uuid
from openpyxl import load_workbook
from . import __version__
from .models import RunConfig
from .storage import Store, hash_file, json_text
from .resources import ResourceGuard, ResourcePause, ResourceUnavailable


class NeedsInput(ValueError):
    def __init__(self, reason, candidates=None):
        super().__init__(reason)
        self.reason, self.candidates = reason, candidates or []


def normalize_krs(value):
    if isinstance(value, bool): raise ValueError("INVALID_KRS")
    if isinstance(value, (int, float)):
        if not math.isfinite(value) or value != int(value): raise ValueError("INVALID_KRS")
        value = str(int(value))
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{1,10}", value.strip()):
        raise ValueError("INVALID_KRS")
    value = value.strip()
    if int(value) == 0: raise ValueError("ZERO_KRS")
    return value.zfill(10)


def header_key(value):
    return re.sub(r"[^a-z0-9]", "", str(value or "").lower())


def choose_column(header, column):
    names = [str(v or "") for v in header]
    if column is not None:
        if isinstance(column, int):
            if 1 <= column <= len(names): return column - 1
        else:
            hits = [i for i, name in enumerate(names) if name == column]
            if len(hits) == 1: return hits[0]
        raise NeedsInput("COLUMN_NOT_UNIQUE_OR_MISSING", names)
    hits = [i for i, v in enumerate(names) if header_key(v) in {"krs", "numerkrs", "nrkrs", "krsnumber"}]
    if len(hits) != 1:
        raise NeedsInput("KRS_COLUMN_SELECTION_REQUIRED", [{"index": i + 1, "name": names[i]} for i in hits] or names)
    return hits[0]


def rows_from_file(path, sheet=None, header_row=1, column=None, delimiter=None):
    """Yield (sheet, physical row, header, values, column index, formula flag)."""
    path = Path(path)
    if header_row < 1: raise NeedsInput("INVALID_HEADER_ROW")
    if path.suffix.lower() == ".txt":
        with path.open(encoding="utf-8-sig") as f:
            for n, line in enumerate(f, 1):
                yield None, n, ["krs"], [line.rstrip("\r\n")], 0, False
    elif path.suffix.lower() == ".csv":
        with path.open(encoding="utf-8-sig", newline="") as f:
            sample = f.read(65536); f.seek(0)
            if not sample: return
            if delimiter is None:
                try: delimiter = csv.Sniffer().sniff(sample, delimiters=";,\t|").delimiter
                except csv.Error:
                    if all(not any(c in line for c in ";,\t|") for line in sample.splitlines()): delimiter = ";"
                    else: raise NeedsInput("CSV_DELIMITER_REQUIRED", [";", ",", "tab", "|"])
            reader = csv.reader(f, delimiter=delimiter)
            for _ in range(header_row): header = next(reader, None)
            if header is None: return
            index = choose_column(header, column)
            for n, row in enumerate(reader, header_row + 1):
                if len(row) > len(header): raise NeedsInput("CSV_ROW_WIDER_THAN_HEADER", [n])
                yield None, n, header, row, index, False
    elif path.suffix.lower() == ".xlsx":
        workbook = load_workbook(path, read_only=True, data_only=False, keep_links=False)
        try:
            candidates = []
            for ws in workbook.worksheets:
                if sheet is not None and ws.title != sheet: continue
                header = [c.value for c in next(ws.iter_rows(min_row=header_row, max_row=header_row), ())]
                try: index = choose_column(header, column)
                except NeedsInput:
                    if sheet == ws.title or len(workbook.worksheets) == 1: raise
                    # Multiple KRS candidates on any worksheet must not be silently skipped.
                    if any(header_key(v) in {"krs", "numerkrs", "nrkrs", "krsnumber"} for v in header):
                        raise NeedsInput("SHEET_OR_COLUMN_SELECTION_REQUIRED", workbook.sheetnames)
                    continue
                candidates.append((ws.title, header, index))
            if len(candidates) != 1: raise NeedsInput("SHEET_SELECTION_REQUIRED", [c[0] for c in candidates] or workbook.sheetnames)
            title, header, index = candidates[0]
            for n, cells in enumerate(workbook[title].iter_rows(min_row=header_row + 1), header_row + 1):
                yield title, n, header, [c.value for c in cells], index, index < len(cells) and cells[index].data_type == "f"
        finally:
            workbook.close()
    else:
        raise NeedsInput("UNSUPPORTED_INPUT_FORMAT", ["CSV", "XLSX", "TXT"])


def create_run(input_path, run_dir, config: RunConfig, **selection):
    source = Path(input_path).resolve()
    if not source.is_file(): raise ValueError("Nie znaleziono pliku wejściowego")
    store = Store(Path(run_dir), create=True)
    guard = None
    try:
        store.set("run_id", uuid.uuid4().hex)
        store.set("version", __version__)
        store.set("created_at", time.time())
        store.set("config", config.model_dump())
        store.set("source_name", source.name)
        store.set("selection", selection)
        store.status("CREATED")
        guard = ResourceGuard(store.root, config)
        guard.check(reserve=source.stat().st_size * 2)
        snapshot = store.root / ("input" + source.suffix.lower())
        shutil.copyfile(source, snapshot)
        guard.account(snapshot.stat().st_size)
        if source.stat().st_size != snapshot.stat().st_size or hash_file(source) != hash_file(snapshot):
            raise ValueError("INPUT_CHANGED_DURING_COPY")
        store.set("input_path", snapshot.name)
        store.set("input_sha256", hash_file(snapshot))
        store.status("CREATED")
        import_into(store, guard=guard, **selection)
        return store
    except (ResourcePause, ResourceUnavailable) as e:
        store.status("NEEDS_INPUT" if isinstance(e, ResourceUnavailable) else "PAUSED", {"code": str(e), "action": "RETRY_IMPORT_OR_CREATE_NEW_RUN_IF_SNAPSHOT_MISSING"})
        return store
    except Exception as e:
        try: store.status("FAILED", {"code": "INPUT_SNAPSHOT_FAILED", "detail": str(e)})
        except Exception: pass  # The original error remains visible if the disk/database cannot accept status.
        store.close()
        raise
    finally:
        if guard: guard.close()


def import_into(store: Store, guard=None, **selection):
    if store.db.execute("SELECT COUNT(*) FROM attempts").fetchone()[0]:
        raise ValueError("Nie można zmienić importu po rozpoczęciu pobierania; utwórz nowy przebieg")
    source = store.root / store.get("input_path")
    if hash_file(source) != store.get("input_sha256"): raise ValueError("INPUT_INTEGRITY_ERROR")
    store.set("import_complete", False)
    store.status("IMPORTING")
    seq = 0
    # Save only a count/range for blank stretches; no unbounded in-memory list.
    blank_start, blank_count, blank_context = None, 0, None
    try:
        guard = guard or ResourceGuard(store.root, RunConfig.model_validate(store.get("config")))
        with store.db:
            store.db.execute("DELETE FROM tasks")
            store.db.execute("DELETE FROM inputs")
            store.db.execute("DELETE FROM companies")
            def insert(sheet, row_number, header, values, index, formula):
                nonlocal seq
                seq += 1
                if seq % 250 == 0: guard.check(reserve=1024*1024)
                original = values[index] if index < len(values) else None
                issue, duplicate, krs = None, None, None
                try:
                    if formula: raise ValueError("FORMULA_KRS")
                    krs = normalize_krs(original)
                    found = store.db.execute("SELECT first_seq FROM companies WHERE krs=?", (krs,)).fetchone()
                    duplicate = found[0] if found else None
                    status = "VALID_DUPLICATE" if found else "VALID_UNIQUE"
                    if not found: store.db.execute("INSERT INTO companies(krs,first_seq) VALUES(?,?)", (krs, seq))
                except ValueError as e:
                    status, issue = "INVALID_INPUT", str(e)
                data = {str(i+1) + ":" + str(h): values[i] if i < len(values) else None for i, h in enumerate(header)}
                source_id = next((str(values[i]) for i,h in enumerate(header) if header_key(h) in {"emisid", "id"} and i < len(values) and values[i] is not None), None)
                store.db.execute("INSERT INTO inputs VALUES(?,?,?,?,?,?,?,?,?,?)",
                                 (seq, sheet, row_number, json_text(original), krs, status, duplicate, issue, source_id, json_text(data)))
            for sheet, number, header, values, index, formula in rows_from_file(source, **selection):
                if not any(v is not None and str(v).strip() for v in values):
                    if blank_count == 0: blank_start, blank_context = number, (sheet, header, index)
                    blank_count += 1
                    continue
                if blank_count:
                    sh, hd, ix = blank_context
                    for n in range(blank_start, blank_start + blank_count): insert(sh, n, hd, [], ix, False)
                    blank_count = 0
                insert(sheet, number, header, values, index, formula)
            config = RunConfig.model_validate(store.get("config"))
            for registry in config.registries:
                for kind in ["current", "full"]:
                    store.db.execute("INSERT INTO tasks(krs,kind,registry) SELECT krs,?,? FROM companies", (kind, registry))
            store.set("selection", selection)
            store.set("trailing_blank_rows", blank_count)
            store.set("N_rows", seq)
            store.set("N_valid_unique", store.db.execute("SELECT COUNT(*) FROM companies").fetchone()[0])
            store.set("import_complete", bool(seq))
            store.set("remaining_tasks", store.db.execute("SELECT COUNT(*) FROM tasks").fetchone()[0])
        store.set("import_database_bytes", sum(p.stat().st_size for p in store.root.glob("state.sqlite*") if p.is_file()))
        store.status("READY" if seq else "NEEDS_INPUT", None if seq else {"code": "EMPTY_INPUT"})
    except (ResourcePause, ResourceUnavailable) as e:
        store.status("NEEDS_INPUT" if isinstance(e, ResourceUnavailable) else "PAUSED", {"code": str(e), "action": "RETRY_IMPORT"})
    except NeedsInput as e:
        store.status("NEEDS_INPUT", {"code": e.reason, "candidates": e.candidates})
    except Exception:
        store.db.rollback()
        store.status("FAILED", {"code": "IMPORT_FAILED"})
        raise
    finally:
        if guard:
            store.set("peak_rss_bytes", max(store.get("peak_rss_bytes", 0), guard.peak_rss))
            store.db.commit()
            guard.close()
