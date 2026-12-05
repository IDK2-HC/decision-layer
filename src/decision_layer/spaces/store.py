"""Additive space configuration and audit tables in the DL database."""
from __future__ import annotations

from ..i18n import _

import json
import sqlite3
import threading
from pathlib import Path
from .models import Space, SpaceConflict


class SpaceStore:
    def __init__(self) -> None:
        self.rows: dict[str, Space] = {}
        self.events: list[dict] = []

    async def list(self) -> list[Space]:
        return sorted(self.rows.values(), key=lambda s: s.name)

    async def save(self, space: Space, expected: int, event: dict) -> None:
        old = self.rows.get(space.id)
        if (old.revision if old else 0) != expected:
            raise SpaceConflict(_("Space settings changed. Reload before saving."))
        self.rows[space.id] = space
        self.events.append(event)

    async def audit(self, space: str, limit: int = 50) -> list[dict]:
        return [e for e in reversed(self.events) if e["space_id"] == space][:limit]


class SqliteSpaceStore(SpaceStore):
    def __init__(self, path: str) -> None:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.lock = threading.Lock()
        self.db.executescript("""CREATE TABLE IF NOT EXISTS dl_spaces (id TEXT PRIMARY KEY, revision INTEGER NOT NULL, doc TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS dl_space_audit (seq INTEGER PRIMARY KEY AUTOINCREMENT, space_id TEXT NOT NULL, doc TEXT NOT NULL);
        CREATE INDEX IF NOT EXISTS dl_space_audit_scope ON dl_space_audit(space_id, seq);""")
        self.db.commit()

    async def list(self):
        with self.lock:
            rows = self.db.execute("SELECT doc FROM dl_spaces").fetchall()
        return sorted([Space.model_validate_json(r[0]) for r in rows], key=lambda s: s.name)

    async def save(self, space, expected, event):
        with self.lock, self.db:
            if expected == 0:
                cursor = self.db.execute("INSERT OR IGNORE INTO dl_spaces VALUES (?, ?, ?)", (space.id, space.revision, space.model_dump_json()))
            else:
                cursor = self.db.execute("UPDATE dl_spaces SET revision=?, doc=? WHERE id=? AND revision=?",
                                         (space.revision, space.model_dump_json(), space.id, expected))
            if cursor.rowcount != 1:
                raise SpaceConflict(_("Space settings changed. Reload before saving."))
            self.db.execute("INSERT INTO dl_space_audit(space_id, doc) VALUES (?, ?)", (space.id, json.dumps(event)))

    async def audit(self, space, limit=50):
        with self.lock:
            rows = self.db.execute("SELECT doc FROM dl_space_audit WHERE space_id=? ORDER BY seq DESC LIMIT ?", (space, limit)).fetchall()
        return [json.loads(r[0]) for r in rows]


class PostgresSpaceStore(SpaceStore):
    def __init__(self, url):
        self.url = url

    async def _connect(self):
        import psycopg
        conn = await psycopg.AsyncConnection.connect(self.url, autocommit=True)
        await conn.execute("CREATE SCHEMA IF NOT EXISTS decision_layer")
        await conn.execute("CREATE TABLE IF NOT EXISTS decision_layer.spaces (id TEXT PRIMARY KEY, revision INTEGER NOT NULL, doc JSONB NOT NULL)")
        await conn.execute("CREATE TABLE IF NOT EXISTS decision_layer.space_audit (seq BIGSERIAL PRIMARY KEY, space_id TEXT NOT NULL, doc JSONB NOT NULL)")
        await conn.execute("CREATE INDEX IF NOT EXISTS space_audit_scope ON decision_layer.space_audit(space_id, seq)")
        return conn

    async def list(self):
        async with await self._connect() as conn:
            rows = await (await conn.execute("SELECT doc FROM decision_layer.spaces")).fetchall()
        return sorted([Space.model_validate(r[0]) for r in rows], key=lambda s: s.name)

    async def save(self, space, expected, event):
        async with await self._connect() as conn, conn.transaction():
            if expected == 0:
                cursor = await conn.execute("INSERT INTO decision_layer.spaces VALUES (%s, %s, %s) ON CONFLICT DO NOTHING",
                                            (space.id, space.revision, space.model_dump_json()))
            else:
                cursor = await conn.execute("UPDATE decision_layer.spaces SET revision=%s, doc=%s WHERE id=%s AND revision=%s",
                                            (space.revision, space.model_dump_json(), space.id, expected))
            if cursor.rowcount != 1:
                raise SpaceConflict(_("Space settings changed. Reload before saving."))
            await conn.execute("INSERT INTO decision_layer.space_audit(space_id, doc) VALUES (%s, %s)", (space.id, json.dumps(event)))

    async def audit(self, space, limit=50):
        async with await self._connect() as conn:
            rows = await (await conn.execute("SELECT doc FROM decision_layer.space_audit WHERE space_id=%s ORDER BY seq DESC LIMIT %s", (space, limit))).fetchall()
        return [r[0] for r in rows]


def open_space_store(url: str | None) -> SpaceStore:
    if not url or url == "memory":
        return SpaceStore()
    if url.startswith("sqlite:///"):
        return SqliteSpaceStore(url.removeprefix("sqlite:///"))
    if url.startswith(("postgresql://", "postgres://")):
        return PostgresSpaceStore(url)
    raise ValueError("Unsupported space database URL")
