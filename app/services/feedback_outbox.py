"""Durable local feedback outbox (ADR-147).

Feedback is first persisted locally. Delivery state lives beside the payload so a
GitHub/network failure survives process restarts without adding another database.
"""
from __future__ import annotations

import json
import shutil
import threading
import time
import uuid
from pathlib import Path
from typing import Callable, Optional


class FeedbackOutbox:
    _BACKOFF = (60, 300, 1800, 7200, 21600, 86400)

    def __init__(self, directory: Path, clock: Callable[[], float] = time.time):
        self.directory = Path(directory)
        self._clock = clock
        self._lock = threading.RLock()

    def _write(self, path: Path, doc: dict) -> None:
        self.directory.mkdir(parents=True, exist_ok=True)
        try:
            self.directory.chmod(0o700)
        except OSError:
            pass
        tmp = path.with_name(path.name + "." + uuid.uuid4().hex[:8] + ".tmp")
        try:
            tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
            try:
                tmp.chmod(0o600)
            except OSError:
                pass
            tmp.replace(path)
            try:
                path.chmod(0o600)
            except OSError:
                pass
        finally:
            if tmp.exists():
                tmp.unlink()

    def save(self, bundle: dict) -> Path:
        path = self.directory / (str(bundle["id"]) + ".json")
        doc = dict(bundle)
        doc["_delivery"] = {"status": "pending", "attempts": 0, "next_retry_at": 0}
        self._write(path, doc)
        return path

    def adopt_legacy(self, legacy_directory: Path) -> int:
        """Copy legacy feedback into this outbox without deleting or overwriting source data."""
        legacy = Path(legacy_directory)
        try:
            if legacy.resolve() == self.directory.resolve() or not legacy.exists():
                return 0
        except OSError:
            return 0
        adopted = 0
        self.directory.mkdir(parents=True, exist_ok=True)
        try:
            self.directory.chmod(0o700)
        except OSError:
            pass
        for source in sorted(legacy.glob("fb_*.json")):
            target = self.directory / source.name
            if target.exists():
                continue
            try:
                json.loads(source.read_text(encoding="utf-8"))
                shutil.copy2(source, target)
                try:
                    target.chmod(0o600)
                except OSError:
                    pass
                adopted += 1
            except (OSError, json.JSONDecodeError):
                continue
        return adopted

    @staticmethod
    def _payload(doc: dict) -> dict:
        return {key: value for key, value in doc.items() if key != "_delivery"}

    def deliver(self, path: Path, sender: Callable[[dict], bool]) -> bool:
        """Attempt once and atomically record delivered/pending state."""
        with self._lock:
            try:
                doc = json.loads(Path(path).read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                return False
            meta = dict(doc.get("_delivery") or {})
            if meta.get("status") == "delivered":
                return True
            now = int(self._clock())
            attempts = int(meta.get("attempts") or 0) + 1
            try:
                delivered = bool(sender(self._payload(doc)))
            except Exception:  # sender owns detailed, scrubbed logging
                delivered = False
            meta.update({"attempts": attempts, "last_attempt_at": now})
            if delivered:
                meta.update({"status": "delivered", "delivered_at": now, "next_retry_at": 0})
            else:
                delay = self._BACKOFF[min(attempts - 1, len(self._BACKOFF) - 1)]
                meta.update({"status": "pending", "next_retry_at": now + delay})
            doc["_delivery"] = meta
            self._write(Path(path), doc)
            return delivered

    def retry_due(self, sender: Callable[[dict], bool], limit: int = 20) -> dict:
        """Retry at most ``limit`` due items; corrupt files are ignored, not deleted."""
        now = int(self._clock())
        attempted = delivered = 0
        for path in sorted(self.directory.glob("fb_*.json")) if self.directory.exists() else []:
            if attempted >= limit:
                break
            # 与首次投递共用锁：避免 retry loop 在首次失败状态落盘前重复发送同一条。
            with self._lock:
                try:
                    doc = json.loads(path.read_text(encoding="utf-8"))
                    meta = doc.get("_delivery") or {}
                except (OSError, json.JSONDecodeError):
                    continue
                if meta.get("status") == "delivered" or int(meta.get("next_retry_at") or 0) > now:
                    continue
                attempted += 1
                delivered += int(self.deliver(path, sender))
        return {"attempted": attempted, "delivered": delivered}

    def purge_delivered(self, retention_days: int = 30) -> int:
        """Delete only successfully delivered local copies older than the retention window.

        Pending, corrupt, unknown-state and clock-skewed files are retained. A non-positive
        value disables automatic deletion for managed/offline environments.
        """
        if retention_days <= 0 or not self.directory.exists():
            return 0
        cutoff = int(self._clock()) - int(retention_days * 86400)
        removed = 0
        with self._lock:
            for path in sorted(self.directory.glob("fb_*.json")):
                try:
                    doc = json.loads(path.read_text(encoding="utf-8"))
                    meta = doc.get("_delivery") or {}
                    delivered_at = int(meta.get("delivered_at") or 0)
                    if meta.get("status") != "delivered" or delivered_at <= 0 or delivered_at > cutoff:
                        continue
                    path.unlink()
                    removed += 1
                except (OSError, ValueError, TypeError, json.JSONDecodeError):
                    continue
        return removed

    def state(self, path: Path) -> Optional[dict]:
        try:
            return json.loads(Path(path).read_text(encoding="utf-8")).get("_delivery")
        except (OSError, json.JSONDecodeError):
            return None
