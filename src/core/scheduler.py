"""
src/core/scheduler.py
──────────────────────────────────────────────────────────────
Schedule engine for OzoneMaster.

Responsibilities:
  1. Tick every 60 seconds checking if a run is due
  2. Detect missed runs on startup
  3. Show warning dialog N minutes before execution
  4. Execute scan → optimize pipeline in Main mode
  5. Return to Update mode and sync history after run

Schedule stored in settings.json:
  {
    "schedule": {
      "frequency":     "Daily" | "Weekly" | "Monthly" | "Custom date" | "Disabled",
      "time":          "02:00",
      "custom_date":   "dd/MM/yyyy",
      "auto_optimize": false,
      "auto_scan":     true,
      "reminder":      true,
      "warn_minutes":  5,
      "disk_paths":    ["/path/to/disk.vhd"],
      "next_run_at":   "2026-06-10T02:00:00",   ← ISO, updated after each run
      "last_run_at":   "2026-06-09T02:00:00",
      "last_run_ok":   true,
    }
  }
──────────────────────────────────────────────────────────────
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Callable, Optional

from PySide6.QtCore import QObject, QTimer, Signal

from src.core.logger import OzoneLogger
from src.ui.dialogs import load_settings, save_settings


_TICK_MS     = 60_000   # 1 minute
_WARN_DEFAULT = 5       # warn N minutes before run


# ── Helpers ───────────────────────────────────────────────────

def _now() -> datetime:
    return datetime.now(timezone.utc)


def _parse_dt(s: str | None) -> datetime | None:
    if not s:
        return None
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00"))
    except Exception:
        return None


def _compute_next_run(sched: dict, after: datetime | None = None) -> datetime | None:
    """
    Compute the next run datetime from a schedule config.
    `after` defaults to now.
    """
    freq = sched.get("frequency", "Disabled")
    if freq == "Disabled":
        return None

    base = after or _now()
    time_str = sched.get("time", "02:00")
    try:
        h, m = map(int, time_str.split(":"))
    except Exception:
        h, m = 2, 0

    # Build a candidate datetime at the scheduled time today
    candidate = base.replace(hour=h, minute=m, second=0, microsecond=0)
    if candidate <= base:
        candidate += timedelta(days=1)

    if freq == "Daily":
        return candidate

    if freq == "Weekly":
        # Next occurrence 7 days from now at the given time
        candidate = base.replace(hour=h, minute=m, second=0, microsecond=0) + timedelta(days=7)
        return candidate

    if freq == "Monthly":
        import calendar
        month = base.month + 1 if base.month < 12 else 1
        year  = base.year if base.month < 12 else base.year + 1
        day   = min(base.day, calendar.monthrange(year, month)[1])
        return base.replace(year=year, month=month, day=day,
                            hour=h, minute=m, second=0, microsecond=0)

    if freq == "Custom date":
        date_str = sched.get("custom_date", "")
        try:
            from PySide6.QtCore import QDate
            d = QDate.fromString(date_str, "dd/MM/yyyy")
            return datetime(d.year(), d.month(), d.day(), h, m, 0,
                           tzinfo=timezone.utc)
        except Exception:
            return None

    return None


def _update_next_run(sched: dict) -> dict:
    """Compute and save the next_run_at after a run completes."""
    next_dt = _compute_next_run(sched, after=_now())
    sched["next_run_at"] = next_dt.isoformat() if next_dt else None
    return sched


# ── Scheduler QObject ─────────────────────────────────────────

class SchedulerSignals(QObject):
    warn_firing  = Signal(int, str)   # (seconds_remaining, label)
    run_starting = Signal(str)        # label e.g. "Scan + Optimize"
    run_finished = Signal(bool, str)  # (ok, message)
    missed_run   = Signal(str)        # ISO datetime of missed run


class Scheduler(QObject):
    """
    Runs a QTimer every 60s checking if a scheduled run is due.
    Emits signals that main_window connects to for UI actions.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self._log     = OzoneLogger.get()
        self._signals = SchedulerSignals()
        self._timer   = QTimer(self)
        self._timer.setInterval(_TICK_MS)
        self._timer.timeout.connect(self._tick)
        self._warn_timer: QTimer | None = None
        self._warned    = False
        self._skipped_today = False

    @property
    def signals(self) -> SchedulerSignals:
        return self._signals

    def start(self):
        self._timer.start()
        self._log.info("Scheduler started")

    def stop(self):
        self._timer.stop()
        if self._warn_timer:
            self._warn_timer.stop()
        self._log.info("Scheduler stopped")

    def check_missed_on_startup(self):
        """
        Called once on startup / Update mode entry.
        Detects any missed runs and emits missed_run signal.
        """
        cfg   = load_settings()
        sched = cfg.get("schedule", {})
        if sched.get("frequency", "Disabled") == "Disabled":
            return

        next_run  = _parse_dt(sched.get("next_run_at"))
        last_run  = _parse_dt(sched.get("last_run_at"))

        if not next_run:
            return

        # Missed if next_run_at is in the past and we haven't run since then
        if next_run < _now():
            if last_run is None or last_run < next_run:
                self._log.warn(f"Missed scheduled run at {next_run.isoformat()}")
                self._signals.missed_run.emit(next_run.isoformat())

    def skip_today(self):
        """User clicked 'Skip today' in warning dialog."""
        self._skipped_today = True
        self._warned        = True
        if self._warn_timer:
            self._warn_timer.stop()
        self._log.info("Scheduled run skipped for today")

        # Advance next_run_at to tomorrow/next period
        cfg   = load_settings()
        sched = cfg.get("schedule", {})
        sched = _update_next_run(sched)
        sched["last_run_at"] = _now().isoformat()
        sched["last_run_ok"] = None  # skipped
        cfg["schedule"] = sched
        save_settings(cfg)

    def snooze(self, minutes: int = 30):
        """User clicked 'Snooze' — delay run by N minutes."""
        if self._warn_timer:
            self._warn_timer.stop()
        self._warned = False

        cfg   = load_settings()
        sched = cfg.get("schedule", {})
        snooze_dt = _now() + timedelta(minutes=minutes)
        sched["next_run_at"] = snooze_dt.isoformat()
        cfg["schedule"] = sched
        save_settings(cfg)
        self._log.info(f"Schedule snoozed by {minutes} minutes")

    def run_now(self):
        """User clicked 'Run now' or auto-fire after warning countdown."""
        if self._warn_timer:
            self._warn_timer.stop()
        self._execute_pipeline()

    # ── Internal ──────────────────────────────────────────────

    def _tick(self):
        cfg   = load_settings()
        sched = cfg.get("schedule", {})
        if sched.get("frequency", "Disabled") == "Disabled":
            return

        next_run = _parse_dt(sched.get("next_run_at"))
        if not next_run:
            # Compute and save next run if missing
            next_run = _compute_next_run(sched)
            if next_run:
                sched["next_run_at"] = next_run.isoformat()
                cfg["schedule"] = sched
                save_settings(cfg)
            return

        now          = _now()
        warn_minutes = int(sched.get("warn_minutes", _WARN_DEFAULT))
        warn_at      = next_run - timedelta(minutes=warn_minutes)
        reminder     = sched.get("reminder", True)

        # Time to warn?
        if reminder and now >= warn_at and not self._warned and not self._skipped_today:
            self._warned = True
            seconds_remaining = max(0, int((next_run - now).total_seconds()))
            label = self._build_label(sched)
            self._log.info(f"Schedule warning: {label} in {seconds_remaining}s")
            self._signals.warn_firing.emit(seconds_remaining, label)

            # Auto-fire countdown
            self._warn_timer = QTimer(self)
            self._warn_timer.setSingleShot(True)
            self._warn_timer.setInterval(seconds_remaining * 1000)
            self._warn_timer.timeout.connect(self.run_now)
            self._warn_timer.start()

        # If warning disabled, fire directly when time comes
        elif not reminder and now >= next_run and not self._skipped_today:
            self._execute_pipeline()

    def _build_label(self, sched: dict) -> str:
        parts = []
        if sched.get("auto_scan",     True):  parts.append("Scan")
        if sched.get("auto_optimize", False): parts.append("Optimize")
        return " + ".join(parts) if parts else "Scan"

    def _execute_pipeline(self):
        """
        Full automated pipeline:
          1. Switch to Main mode
          2. Run scan on configured disk_paths
          3. If auto_optimize: run optimize
          4. Switch back to Update mode
          5. Sync history
        """
        cfg   = load_settings()
        sched = cfg.get("schedule", {})
        label = self._build_label(sched)

        self._log.warn(f"Scheduled {label} starting…")
        self._signals.run_starting.emit(label)

        disk_paths   = sched.get("disk_paths", [])
        auto_scan    = sched.get("auto_scan",     True)
        auto_optimize = sched.get("auto_optimize", False)

        if not disk_paths:
            self._log.warn("Scheduled run: no disk paths configured — skipping")
            self._record_run(False, "No disk paths configured")
            return

        # Import here to avoid circular imports
        from src.security.admin import apply_mode, PrivilegeState
        from src.ui.dialogs import _disable_internet_os

        try:
            # ── Step 1: Switch to Main mode ──────────────────
            apply_mode("main")

            # ── Step 2: Run scan ─────────────────────────────
            scan_results = []
            if auto_scan:
                from src.core.scanner import ScannerWorker
                import time

                class _SyncScanner:
                    """Runs scanner synchronously (blocking) for scheduled use."""
                    def __init__(self, paths):
                        self.results = []
                        self._worker = ScannerWorker(paths)
                        self._done   = False
                        self._worker.signals.result.connect(self.results.append)
                        self._worker.signals.finished.connect(self._finish)

                    def _finish(self):
                        self._done = True

                    def run(self):
                        self._worker.start()
                        deadline = time.time() + 300  # 5 min timeout
                        while not self._done and time.time() < deadline:
                            from PySide6.QtCore import QCoreApplication
                            QCoreApplication.processEvents()
                            time.sleep(0.1)

                scanner = _SyncScanner(disk_paths)
                scanner.run()
                scan_results = scanner.results
                self._log.ok(f"Scheduled scan complete: {len(scan_results)} results")

            # ── Step 3: Run optimize ──────────────────────────
            if auto_optimize and disk_paths:
                from src.core.optimizer import OptimizerWorker
                from src.core.history import record_operation_from_result
                import time

                class _SyncOptimizer:
                    def __init__(self, paths):
                        self.results = []
                        self._worker = OptimizerWorker(paths, make_backup=False)
                        self._done   = False
                        self._worker.signals.result.connect(self._on_result)
                        self._worker.signals.finished.connect(self._finish)

                    def _on_result(self, r):
                        self.results.append(r)
                        try:
                            record_operation_from_result(r)
                        except Exception as e:
                            OzoneLogger.get().warn(f"History record failed: {e}")

                    def _finish(self):
                        self._done = True

                    def run(self):
                        self._worker.start()
                        deadline = time.time() + 1800  # 30 min timeout
                        while not self._done and time.time() < deadline:
                            from PySide6.QtCore import QCoreApplication
                            QCoreApplication.processEvents()
                            time.sleep(0.1)

                optimizer = _SyncOptimizer(disk_paths)
                optimizer.run()
                self._log.ok(f"Scheduled optimize complete: {len(optimizer.results)} results")

            # ── Step 4: Switch back to Update mode ────────────
            apply_mode("update")

            # ── Step 5: Sync history ──────────────────────────
            try:
                from src.core.history_sync import sync_history
                from src.security.pro_auth import _load_session, _backend_base
                session = _load_session()
                if session and session.get("access_token"):
                    sync_history(session["access_token"], _backend_base())
            except Exception as e:
                self._log.warn(f"Post-schedule history sync failed: {e}")

            self._record_run(True, f"{label} completed successfully")
            self._signals.run_finished.emit(True, f"Scheduled {label} completed")

        except Exception as e:
            self._log.warn(f"Scheduled run error: {e}")
            self._record_run(False, str(e))
            self._signals.run_finished.emit(False, str(e))
            # Try to restore Update mode
            try:
                apply_mode("update")
            except Exception:
                pass

        finally:
            self._warned        = False
            self._skipped_today = False

    def _record_run(self, ok: bool, message: str):
        """Update last_run_at and compute next_run_at."""
        cfg   = load_settings()
        sched = cfg.get("schedule", {})
        sched["last_run_at"] = _now().isoformat()
        sched["last_run_ok"] = ok
        sched = _update_next_run(sched)
        cfg["schedule"] = sched
        save_settings(cfg)
        self._log.info(f"Schedule recorded: ok={ok} next={sched.get('next_run_at')}")
