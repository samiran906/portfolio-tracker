"""Atomic filesystem state for dashboard quote-refresh jobs."""

from datetime import datetime, timedelta, timezone
import fcntl
import json
import os
import tempfile


ACTIVE_STATUSES = {"queued", "running"}
TERMINAL_STATUSES = {
    "completed",
    "failed",
    "cooldown",
    "already_running",
}


def _utc_now():
    return datetime.now(timezone.utc)


def _timestamp(value):
    if not value:
        return None

    try:
        parsed = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return None

    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)

    return parsed.astimezone(timezone.utc)


class QuoteRefreshState:
    """Serialize job-state access across Flask workers and subprocesses."""

    def __init__(self, state_dir=None, stale_after_seconds=1800):
        self.state_dir = state_dir or os.path.join(
            os.path.expanduser("~"),
            ".local",
            "state",
            "portfolio-tracker",
        )
        self.state_path = os.path.join(
            self.state_dir,
            "quote-refresh.json",
        )
        self.lock_path = os.path.join(
            self.state_dir,
            "quote-refresh-state.lock",
        )
        self.stale_after_seconds = stale_after_seconds

        os.makedirs(self.state_dir, mode=0o700, exist_ok=True)
        try:
            os.chmod(self.state_dir, 0o700)
        except OSError:
            pass

    def _locked(self):
        """Return an exclusive inter-process lock handle."""
        handle = open(self.lock_path, "a+", encoding="utf-8")
        try:
            os.chmod(self.lock_path, 0o600)
        except OSError:
            pass
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        return handle

    def _read_unlocked(self):
        try:
            with open(self.state_path, "r", encoding="utf-8") as handle:
                value = json.load(handle)
        except FileNotFoundError:
            return None

        if not isinstance(value, dict):
            raise ValueError("Quote-refresh state file is not a JSON object")

        return value

    def _write_unlocked(self, value):
        """Write JSON atomically so readers never observe partial state."""
        fd, temporary_path = tempfile.mkstemp(
            prefix=".quote-refresh-",
            suffix=".tmp",
            dir=self.state_dir,
        )

        try:
            os.fchmod(fd, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(value, handle, separators=(",", ":"))
                handle.flush()
                os.fsync(handle.fileno())

            os.replace(temporary_path, self.state_path)

            # Persist the directory entry where supported.
            directory_fd = os.open(self.state_dir, os.O_RDONLY)
            try:
                os.fsync(directory_fd)
            finally:
                os.close(directory_fd)
        except Exception:
            try:
                os.unlink(temporary_path)
            except FileNotFoundError:
                pass
            raise

    def _is_stale(self, job):
        if job.get("status") not in ACTIVE_STATUSES:
            return False

        updated_at = _timestamp(job.get("updated_at"))
        if updated_at is None:
            return True

        age = _utc_now() - updated_at
        return age > timedelta(seconds=self.stale_after_seconds)

    def _recover_stale_unlocked(self, job):
        if not self._is_stale(job):
            return False

        job["status"] = "failed"
        job["error"] = (
            "Quote-refresh worker state became stale. "
            "The worker may have stopped before recording completion."
        )
        job["completed_at"] = _utc_now().isoformat()
        job["updated_at"] = job["completed_at"]
        return True

    def create_job(self, job_id):
        """Create a queued job, or return an existing active job."""
        now = _utc_now().isoformat()

        with self._locked():
            current = self._read_unlocked()

            if current and self._recover_stale_unlocked(current):
                self._write_unlocked(current)

            if current and current.get("status") in ACTIVE_STATUSES:
                return current, False

            job = {
                "job_id": str(job_id),
                "status": "queued",
                "created_at": now,
                "updated_at": now,
                "started_at": None,
                "completed_at": None,
            }
            self._write_unlocked(job)
            return job, True

    def get_job(self, job_id=None):
        """Read the current job, optionally requiring an exact job ID."""
        with self._locked():
            current = self._read_unlocked()
            if current is None:
                return None

            if self._recover_stale_unlocked(current):
                self._write_unlocked(current)

            if job_id is not None and current.get("job_id") != str(job_id):
                return None

            return dict(current)

    def update_job(self, job_id, status, **fields):
        """Update only the matching job, preventing stale workers overwriting it."""
        if status not in ACTIVE_STATUSES | TERMINAL_STATUSES:
            raise ValueError(f"Unsupported quote-refresh status: {status}")

        with self._locked():
            current = self._read_unlocked()

            if not current or current.get("job_id") != str(job_id):
                return False

            current.update(fields)
            current["status"] = status
            current["updated_at"] = _utc_now().isoformat()

            if status == "running" and not current.get("started_at"):
                current["started_at"] = current["updated_at"]

            if status in TERMINAL_STATUSES:
                current["completed_at"] = current["updated_at"]

            self._write_unlocked(current)
            return True
