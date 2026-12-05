"""Base SQLite d'un projet (une par projet, fichier project.db)."""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any, Iterable

SCHEMA_VERSION = 1

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (
  key TEXT PRIMARY KEY,
  value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS media (
  id TEXT PRIMARY KEY,
  path TEXT NOT NULL,
  filename TEXT NOT NULL,
  kind TEXT NOT NULL,
  fingerprint TEXT NOT NULL,
  size_bytes INTEGER NOT NULL,
  mtime REAL NOT NULL,
  info_json TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'ok',          -- ok | missing | changed
  proxy_state TEXT NOT NULL DEFAULT 'pending', -- pending | running | done | error | n/a
  poster_state TEXT NOT NULL DEFAULT 'pending',
  strip_state TEXT NOT NULL DEFAULT 'pending',
  waveform_state TEXT NOT NULL DEFAULT 'pending',
  imported_at REAL NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS media_fingerprint ON media(fingerprint);
CREATE TABLE IF NOT EXISTS jobs (
  id TEXT PRIMARY KEY,
  type TEXT NOT NULL,
  media_id TEXT,
  payload_json TEXT NOT NULL DEFAULT '{}',
  status TEXT NOT NULL,                        -- pending | running | done | error | cancelled
  priority INTEGER NOT NULL DEFAULT 5,
  progress REAL NOT NULL DEFAULT 0,
  message TEXT,
  error TEXT,
  attempts INTEGER NOT NULL DEFAULT 0,
  created_at REAL NOT NULL,
  started_at REAL,
  finished_at REAL
);
CREATE INDEX IF NOT EXISTS jobs_status ON jobs(status, priority, created_at);
CREATE TABLE IF NOT EXISTS shots (
  id TEXT PRIMARY KEY,
  media_id TEXT NOT NULL,
  idx INTEGER NOT NULL,
  start REAL NOT NULL,
  end REAL NOT NULL,
  metrics_json TEXT NOT NULL DEFAULT '{}',
  flags_json TEXT NOT NULL DEFAULT '[]',
  keyframes_json TEXT NOT NULL DEFAULT '[]',
  dhash TEXT,
  dup_group TEXT
);
CREATE INDEX IF NOT EXISTS shots_media ON shots(media_id, idx);
CREATE TABLE IF NOT EXISTS audio_analysis (
  media_id TEXT PRIMARY KEY,
  silences_json TEXT NOT NULL DEFAULT '[]',
  loudness_json TEXT NOT NULL DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS transcripts (
  media_id TEXT PRIMARY KEY,
  language TEXT,
  model TEXT,
  text TEXT NOT NULL DEFAULT '',
  segments_json TEXT NOT NULL DEFAULT '[]',
  created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS timelines (
    id TEXT PRIMARY KEY, name TEXT NOT NULL, created_at REAL NOT NULL, updated_at REAL NOT NULL,
    head INTEGER NOT NULL DEFAULT 0, parent_id TEXT, variant TEXT
);
CREATE TABLE IF NOT EXISTS timeline_versions (
    timeline_id TEXT NOT NULL, n INTEGER NOT NULL, json TEXT NOT NULL, ops_json TEXT NOT NULL DEFAULT '[]',
    message TEXT, author TEXT, label TEXT, created_at REAL NOT NULL, PRIMARY KEY (timeline_id, n)
);
CREATE TABLE IF NOT EXISTS exports (
    id TEXT PRIMARY KEY, timeline_id TEXT NOT NULL, version INTEGER NOT NULL, preset TEXT NOT NULL,
    with_music INTEGER NOT NULL DEFAULT 1, path TEXT, status TEXT NOT NULL, qc_json TEXT NOT NULL DEFAULT '{}',
    created_at REAL NOT NULL, job_id TEXT
);
CREATE TABLE IF NOT EXISTS oplog (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts REAL NOT NULL,
  level TEXT NOT NULL,
  action TEXT NOT NULL,
  message TEXT NOT NULL,
  data_json TEXT NOT NULL DEFAULT '{}'
);
"""


class Database:
    """Connexion SQLite partagée entre threads, protégée par un verrou."""

    def __init__(self, path: Path):
        self.path = path
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA synchronous=NORMAL")
        self._conn.execute("PRAGMA foreign_keys=ON")
        with self._lock:
            self._conn.executescript(SCHEMA)
            self._migrate()
            self._conn.execute(
                "INSERT OR IGNORE INTO meta(key, value) VALUES ('schema_version', ?)",
                (str(SCHEMA_VERSION),),
            )

    def _migrate(self) -> None:
        """Ajouts de colonnes rétrocompatibles (les anciens projets restent lisibles)."""
        cols = {r[1] for r in self._conn.execute("PRAGMA table_info(media)")}
        if "marks_json" not in cols:
            self._conn.execute("ALTER TABLE media ADD COLUMN marks_json TEXT NOT NULL DEFAULT '{}'")
        if "analysis_state" not in cols:
            self._conn.execute("ALTER TABLE media ADD COLUMN analysis_state TEXT NOT NULL DEFAULT 'pending'")
        if "transcript_state" not in cols:
            self._conn.execute("ALTER TABLE media ADD COLUMN transcript_state TEXT NOT NULL DEFAULT 'pending'")
        if "vision_state" not in cols:
            self._conn.execute("ALTER TABLE media ADD COLUMN vision_state TEXT NOT NULL DEFAULT 'pending'")
        scols = {r[1] for r in self._conn.execute("PRAGMA table_info(shots)")}
        for name, ddl in (("faces_json", "TEXT NOT NULL DEFAULT '[]'"), ("description", "TEXT"),
                          ("tags_json", "TEXT NOT NULL DEFAULT '[]'"), ("category", "TEXT"),
                          ("category_source", "TEXT"), ("score", "REAL")):
            if name not in scols:
                self._conn.execute(f"ALTER TABLE shots ADD COLUMN {name} {ddl}")

    def execute(self, sql: str, params: Iterable[Any] = ()) -> sqlite3.Cursor:
        with self._lock:
            return self._conn.execute(sql, tuple(params))

    def query(self, sql: str, params: Iterable[Any] = ()) -> list[dict]:
        with self._lock:
            return [dict(r) for r in self._conn.execute(sql, tuple(params)).fetchall()]

    def query_one(self, sql: str, params: Iterable[Any] = ()) -> dict | None:
        rows = self.query(sql, params)
        return rows[0] if rows else None

    def transaction(self):
        return _Tx(self)

    def log(self, action: str, message: str, level: str = "info", **data: Any) -> None:
        self.execute(
            "INSERT INTO oplog(ts, level, action, message, data_json) VALUES (?,?,?,?,?)",
            (time.time(), level, action, message, json.dumps(data, ensure_ascii=False, default=str)),
        )

    def close(self) -> None:
        with self._lock:
            self._conn.close()


class _Tx:
    def __init__(self, db: Database):
        self.db = db

    def __enter__(self) -> Database:
        self.db._lock.acquire()
        self.db._conn.execute("BEGIN IMMEDIATE")
        return self.db

    def __exit__(self, exc_type, exc, tb) -> None:
        try:
            if exc_type is None:
                self.db._conn.execute("COMMIT")
            else:
                self.db._conn.execute("ROLLBACK")
        finally:
            self.db._lock.release()
