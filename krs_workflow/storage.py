import hashlib
import json
import os
from pathlib import Path
import sqlite3
import uuid
from contextlib import contextmanager
from .models import RunStatus


def json_text(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"), default=str)


def atomic_bytes(path: Path, body: bytes):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + "." + uuid.uuid4().hex + ".tmp")
    try:
        with temp.open("xb") as f:
            if os.name != "nt": os.chmod(temp, 0o600)
            f.write(body)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def atomic_json(path: Path, data):
    atomic_bytes(path, (json_text(data) + "\n").encode("utf-8"))


def hash_file(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""): h.update(chunk)
    return h.hexdigest()


class Store:
    def __init__(self, root: Path, create=False):
        self.root = Path(root).resolve()
        if create:
            self.root.mkdir(parents=True, exist_ok=False)
        if not (self.root / "state.sqlite").exists() and not create:
            raise ValueError("Nie znaleziono bazy przebiegu")
        self.db = sqlite3.connect(self.root / "state.sqlite", timeout=5)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys=ON")
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=FULL")
        if create:
            self.db.executescript('''
CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE inputs(seq INTEGER PRIMARY KEY, sheet TEXT, row_number INTEGER, original TEXT,
 krs TEXT, status TEXT NOT NULL, duplicate_of INTEGER, issue TEXT, source_id TEXT, data TEXT NOT NULL);
CREATE INDEX input_krs ON inputs(krs);
CREATE TABLE companies(krs TEXT PRIMARY KEY, first_seq INTEGER NOT NULL, assessment TEXT);
CREATE TABLE tasks(id INTEGER PRIMARY KEY, krs TEXT NOT NULL REFERENCES companies(krs),
 kind TEXT NOT NULL, registry TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'PENDING',
 attempts INTEGER NOT NULL DEFAULT 0, due REAL NOT NULL DEFAULT 0, result TEXT,
 UNIQUE(krs,kind,registry));
CREATE INDEX due_tasks ON tasks(status,due,id);
CREATE INDEX new_tasks ON tasks(status,id);
CREATE TABLE attempts(id TEXT PRIMARY KEY, task_id INTEGER NOT NULL REFERENCES tasks(id),
 started REAL NOT NULL, state TEXT NOT NULL, receipt TEXT);
CREATE TABLE events(seq INTEGER PRIMARY KEY, at REAL NOT NULL, kind TEXT NOT NULL, data TEXT NOT NULL);
''')
            self.db.commit()

    def close(self):
        self.db.close()

    def get(self, key, default=None):
        row = self.db.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        return json.loads(row[0]) if row else default

    def set(self, key, value):
        self.db.execute("INSERT INTO meta VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, json_text(value)))

    def status(self, status, reason=None):
        self.set("status", RunStatus(status).value)
        self.set("reason", reason)
        self.db.commit()
        self.manifest()

    def event(self, at, kind, **data):
        self.db.execute("INSERT INTO events(at,kind,data) VALUES(?,?,?)", (at, kind, json_text(data)))

    def manifest(self):
        data = {r[0]: json.loads(r[1]) for r in self.db.execute("SELECT key,value FROM meta")}
        atomic_json(self.root / "manifest.json", data)

    def archive(self, raw):
        digest = hashlib.sha256(raw).hexdigest()
        relative = f"raw/{digest[:2]}/{digest}.bin"
        target = self.root / relative
        if target.exists():
            if hash_file(target) != digest: raise ValueError("RAW_INTEGRITY_ERROR")
        else:
            atomic_bytes(target, raw)
        return relative, digest

    def read_raw(self, receipt):
        relative = receipt.get("raw_path")
        if relative is None: return None
        path = (self.root / relative).resolve()
        if not path.is_relative_to(self.root / "raw"): raise ValueError("UNSAFE_RAW_PATH")
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != receipt["sha256"]: raise ValueError("RAW_INTEGRITY_ERROR")
        return raw

    def pending(self):
        saved = self.get("remaining_tasks")
        return saved if saved is not None else self.db.execute("SELECT COUNT(*) FROM tasks WHERE status!='DONE'").fetchone()[0]

    def counts(self):
        return {"N_rows": self.db.execute("SELECT COUNT(*) FROM inputs").fetchone()[0],
                "N_valid_unique": self.db.execute("SELECT COUNT(*) FROM companies").fetchone()[0],
                "input_statuses": {r[0]: r[1] for r in self.db.execute("SELECT status,COUNT(*) FROM inputs GROUP BY status")},
                "tasks": self.db.execute("SELECT COUNT(*) FROM tasks").fetchone()[0],
                "pending_tasks": self.pending(),
                "attempts": self.db.execute("SELECT COUNT(*) FROM attempts").fetchone()[0]}

    def check_balance(self):
        counts = self.counts()
        if counts["N_rows"] != self.get("N_rows") or counts["N_valid_unique"] != self.get("N_valid_unique"):
            raise ValueError("INPUT_BALANCE_ERROR")
        linked = self.db.execute("SELECT COUNT(*) FROM inputs i LEFT JOIN companies c ON c.krs=i.krs WHERE i.status!='INVALID_INPUT' AND c.krs IS NULL").fetchone()[0]
        if linked: raise ValueError("INPUT_MAPPING_ERROR")
        expected = 2 * len(self.get("config")["registries"]) * counts["N_valid_unique"]
        if expected != counts["tasks"]: raise ValueError("TASK_BALANCE_ERROR")
        actual_pending = self.db.execute("SELECT COUNT(*) FROM tasks WHERE status!='DONE'").fetchone()[0]
        if counts["pending_tasks"] != actual_pending: raise ValueError("PENDING_BALANCE_ERROR")
        return counts
