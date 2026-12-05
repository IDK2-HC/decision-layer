"""Space-owned Markdown assets and review history in the application database."""
from __future__ import annotations

from ..i18n import _

import json
import sqlite3
import threading
from pathlib import Path

from ..core.errors import DecisionLayerError


class AssetConflict(DecisionLayerError):
    code = "TEAM_ASSET_CONFLICT"
    http_status = 409


class AssetStore:
    def __init__(self):
        self.rows: dict[str, dict] = {}
        self.events: list[dict] = []

    async def list(self) -> list[dict]:
        return [json.loads(json.dumps(value)) for value in self.rows.values()]

    async def save(self, doc: dict, expected: int, event: dict):
        await self.save_many([(doc, expected, event)])

    async def save_many(self, changes):
        # Verify every revision before mutating any asset or its audit history.
        for doc, expected, event in changes:
            old = self.rows.get(doc['id'])
            if (old['revision'] if old else 0) != expected:
                raise AssetConflict(_('This item changed. Reload before saving.'))
        for doc, expected, event in changes:
            self.rows[doc['id']] = json.loads(json.dumps(doc))
            self.events.append(json.loads(json.dumps(event)))

    async def audit(self, asset: str):
        return [e for e in reversed(self.events) if e['asset_id'] == asset][:100]


class SqliteAssetStore(AssetStore):
    def __init__(self, path):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.lock = threading.Lock()
        self.db.executescript('''CREATE TABLE IF NOT EXISTS team_assets (id TEXT PRIMARY KEY, revision INTEGER NOT NULL, doc TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS team_asset_audit (seq INTEGER PRIMARY KEY AUTOINCREMENT, asset_id TEXT NOT NULL, doc TEXT NOT NULL);
        CREATE INDEX IF NOT EXISTS team_asset_audit_item ON team_asset_audit(asset_id, seq);''')
        self.db.commit()

    async def list(self):
        with self.lock:
            rows = self.db.execute('SELECT doc FROM team_assets').fetchall()
        return [json.loads(row[0]) for row in rows]

    async def save_many(self, changes):
        with self.lock, self.db:
            for doc, expected, event in changes:
                if expected == 0:
                    cursor = self.db.execute('INSERT OR IGNORE INTO team_assets VALUES (?, ?, ?)', (doc['id'], doc['revision'], json.dumps(doc)))
                else:
                    cursor = self.db.execute('UPDATE team_assets SET revision=?, doc=? WHERE id=? AND revision=?',
                                             (doc['revision'], json.dumps(doc), doc['id'], expected))
                if cursor.rowcount != 1:
                    raise AssetConflict(_('This item changed. Reload before saving.'))
                self.db.execute('INSERT INTO team_asset_audit(asset_id, doc) VALUES (?, ?)', (doc['id'], json.dumps(event)))

    async def audit(self, asset):
        with self.lock:
            rows = self.db.execute('SELECT doc FROM team_asset_audit WHERE asset_id=? ORDER BY seq DESC LIMIT 100', (asset,)).fetchall()
        return [json.loads(r[0]) for r in rows]


class PostgresAssetStore(AssetStore):
    def __init__(self, url):
        self.url = url

    async def connect(self):
        import psycopg
        conn = await psycopg.AsyncConnection.connect(self.url, autocommit=True)
        await conn.execute('CREATE SCHEMA IF NOT EXISTS decision_layer')
        await conn.execute('CREATE TABLE IF NOT EXISTS decision_layer.team_assets (id TEXT PRIMARY KEY, revision INTEGER NOT NULL, doc JSONB NOT NULL)')
        await conn.execute('CREATE TABLE IF NOT EXISTS decision_layer.team_asset_audit (seq BIGSERIAL PRIMARY KEY, asset_id TEXT NOT NULL, doc JSONB NOT NULL)')
        await conn.execute('CREATE INDEX IF NOT EXISTS team_asset_audit_item ON decision_layer.team_asset_audit(asset_id, seq)')
        return conn

    async def list(self):
        async with await self.connect() as conn:
            rows = await (await conn.execute('SELECT doc FROM decision_layer.team_assets')).fetchall()
        return [r[0] for r in rows]

    async def save_many(self, changes):
        async with await self.connect() as conn, conn.transaction():
            for doc, expected, event in changes:
                if expected == 0:
                    cursor = await conn.execute('INSERT INTO decision_layer.team_assets VALUES (%s, %s, %s) ON CONFLICT DO NOTHING', (doc['id'], doc['revision'], json.dumps(doc)))
                else:
                    cursor = await conn.execute('UPDATE decision_layer.team_assets SET revision=%s, doc=%s WHERE id=%s AND revision=%s',
                                                (doc['revision'], json.dumps(doc), doc['id'], expected))
                if cursor.rowcount != 1:
                    raise AssetConflict(_('This item changed. Reload before saving.'))
                await conn.execute('INSERT INTO decision_layer.team_asset_audit(asset_id, doc) VALUES (%s, %s)', (doc['id'], json.dumps(event)))

    async def audit(self, asset):
        async with await self.connect() as conn:
            rows = await (await conn.execute('SELECT doc FROM decision_layer.team_asset_audit WHERE asset_id=%s ORDER BY seq DESC LIMIT 100', (asset,))).fetchall()
        return [r[0] for r in rows]


def open_asset_store(url):
    if not url or url == 'memory':
        return AssetStore()
    if url.startswith('sqlite:///'):
        return SqliteAssetStore(url.removeprefix('sqlite:///'))
    if url.startswith(('postgres://', 'postgresql://')):
        return PostgresAssetStore(url)
    raise ValueError('Unsupported team asset database URL')
