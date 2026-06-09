"""
src/core/history_sync.py
──────────────────────────────────────────────────────────────
Syncs local optimization history (SQLite) to the OzoneMaster backend.

Called after each optimization completes in Update mode, or when
the app enters Update mode and detects unsynced records.

Uses a local "last_synced_at" watermark in ~/.ozonemaster/sync_state.json
to avoid re-sending already-synced records.
──────────────────────────────────────────────────────────────
"""

from __future__ import annotations

import json
import sqlite3
import time
import urllib.request
import urllib.error
from datetime import datetime, timezone
from pathlib import Path

from src.core.logger import OzoneLogger
from src.security.device_auth import get_device_id
from src.version import APP_VERSION


_BASE_DIR        = Path.home() / ".ozonemaster"
_SYNC_STATE_FILE = _BASE_DIR / "sync_state.json"


def _load_sync_state() -> dict:
    try:
        return json.loads(_SYNC_STATE_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _save_sync_state(state: dict):
    _BASE_DIR.mkdir(parents=True, exist_ok=True)
    _SYNC_STATE_FILE.write_text(json.dumps(state, indent=2), encoding="utf-8")


def _get_unsynced_operations(last_synced_at: str | None) -> list[dict]:
    """Return operations from local SQLite that haven't been synced yet."""
    from src.core.history import DB_PATH
    if not DB_PATH.exists():
        return []

    try:
        conn = sqlite3.connect(str(DB_PATH))
        conn.row_factory = sqlite3.Row
        if last_synced_at:
            rows = conn.execute(
                """SELECT disk_path, disk_name,
                          size_before_gb, size_after_gb, saved_gb,
                          backend, ok, message, operated_at
                   FROM operations
                   WHERE operated_at > ?
                   ORDER BY operated_at ASC
                   LIMIT 200""",
                (last_synced_at,),
            ).fetchall()
        else:
            rows = conn.execute(
                """SELECT disk_path, disk_name,
                          size_before_gb, size_after_gb, saved_gb,
                          backend, ok, message, operated_at
                   FROM operations
                   ORDER BY operated_at ASC
                   LIMIT 200"""
            ).fetchall()
        conn.close()
        result = []
        for r in rows:
            d = dict(r)
            # derive disk_ext from disk_path since column doesn't exist in older DBs
            path = d.get("disk_path", "")
            d["disk_ext"] = path.rsplit(".", 1)[-1].lower() if "." in path else ""
            result.append(d)
        return result
    except Exception as e:
        OzoneLogger.get().warn(f"History sync read error: {e}")
        return []


def sync_history(access_token: str, backend_url: str) -> bool:
    """
    Sync unsynced local operations to the backend.
    Returns True if sync succeeded (or there was nothing to sync).
    """
    log = OzoneLogger.get()

    state          = _load_sync_state()
    last_synced_at = state.get("last_synced_at")
    device_id      = get_device_id()

    records = _get_unsynced_operations(last_synced_at)
    if not records:
        log.info("History sync: nothing new to sync")
        return True

    log.info(f"Syncing {len(records)} history records…")

    body = json.dumps({
        "device_id":   device_id,
        "app_version": APP_VERSION,
        "records":     records,
    })

    headers = {
        "Content-Type":  "application/json",
        "Authorization": f"Bearer {access_token}",
        "User-Agent":    "OzoneMaster/1",
    }

    url = f"{backend_url.rstrip('/')}/api/history"

    try:
        req = urllib.request.Request(
            url, data=body.encode(), headers=headers, method="POST"
        )
        with urllib.request.urlopen(req, timeout=30) as r:
            result = json.loads(r.read().decode())

        synced = result.get("synced", 0)
        log.ok(f"History sync complete: {synced} records uploaded")

        # Update watermark to the latest operated_at
        if records:
            latest = max(r["operated_at"] for r in records)
            state["last_synced_at"] = latest
            _save_sync_state(state)

        return True

    except urllib.error.HTTPError as e:
        log.warn(f"History sync HTTP {e.code}: {e.reason}")
        return False
    except Exception as e:
        log.warn(f"History sync error: {e}")
        return False