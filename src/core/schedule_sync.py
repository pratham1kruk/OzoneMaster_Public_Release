"""
src/core/schedule_sync.py
──────────────────────────────────────────────────────────────
Syncs local schedule config to the backend on Update mode entry.
This makes schedules visible on the web dashboard per device.
──────────────────────────────────────────────────────────────
"""

from __future__ import annotations

import json
import urllib.request
import urllib.error

from src.core.logger import OzoneLogger
from src.security.device_auth import get_device_id
from src.ui.dialogs import load_settings
from src.version import APP_VERSION


def sync_schedule(access_token: str, backend_url: str) -> bool:
    """
    POST the current schedule config to /api/schedules.
    Returns True on success.
    """
    log   = OzoneLogger.get()
    cfg   = load_settings()
    sched = cfg.get("schedule", {})

    freq = sched.get("frequency", "Disabled")
    if freq == "Disabled":
        log.info("Schedule sync: no active schedule")
        return True

    device_id    = get_device_id()
    task_type    = "scan+optimize" if sched.get("auto_optimize") else "scan"
    label        = f"Auto {freq.lower()} {task_type}"

    body = json.dumps({
        "device_id":     device_id,
        "label":         label,
        "schedule_type": "optimize" if sched.get("auto_optimize") else "scan",
        "disk_paths":    sched.get("disk_paths", []),
        "cron_expr":     None,
        "next_run_at":   sched.get("next_run_at"),
        "enabled":       freq != "Disabled",
        "reminder":      sched.get("reminder", True),
    })

    headers = {
        "Content-Type":  "application/json",
        "Authorization": f"Bearer {access_token}",
        "User-Agent":    "OzoneMaster/1",
    }

    url = f"{backend_url.rstrip('/')}/api/schedules"

    try:
        req = urllib.request.Request(
            url, data=body.encode(), headers=headers, method="POST"
        )
        with urllib.request.urlopen(req, timeout=10) as r:
            result = json.loads(r.read().decode())
        log.ok(f"Schedule synced: {label}")
        return True
    except Exception as e:
        log.warn(f"Schedule sync failed: {e}")
        return False