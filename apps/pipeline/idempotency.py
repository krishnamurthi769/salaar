"""Distributed Idempotency Engine for SALAAR (Phase 06.3.7.5).

Guarantees:
1. Cross-process and cross-host atomic request deduplication.
2. Prevents double-billing and duplicate LLM token charges.
3. Distinguishes between concurrent in-flight retries, payload mismatches, and completed requests.
4. Primary backend: Redis (atomic SET NX EX).
5. Resilient fallback backend: Atomic OS-level filesystem locks (O_CREAT | O_EXCL) for multi-process environments without Redis.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import tempfile
import time
from dataclasses import dataclass
from typing import Any, Optional

from django.conf import settings

logger = logging.getLogger("salaar.idempotency")

#: IDEM-FS-01: how long a finished request is replayed instead of run again (the default of `complete`).
COMPLETED_TTL_SECONDS = 86400


def in_flight_ttl() -> int:
    """IDEM-FS-01 Part B (SIGN-18): how long a running request holds its key. It must outlive the longest run
    (gunicorn allows 180 s), or a same-key retry starts a second, concurrent run."""
    return int(getattr(settings, "IDEMPOTENCY_IN_FLIGHT_TTL_SECONDS", 300))


@dataclass
class IdempotencyDecision:
    allowed: bool
    status: str  # "acquired", "in_flight", "completed", "payload_mismatch"
    message: str
    execution_id: Optional[str] = None
    #: DEF-CC-021: what the completed run did (status, verdict, the message it wrote, the notices it showed), so a
    #: replay can say exactly that. None for a record written before the outcome was stored.
    outcome: Optional[dict] = None


def hash_payload(data: Any) -> str:
    """Generate deterministic SHA256 hash for incoming request payload."""
    if isinstance(data, (dict, list)):
        serialized = json.dumps(data, sort_keys=True, separators=(",", ":"), default=str)
    elif isinstance(data, str):
        serialized = data.strip()
    else:
        serialized = str(data)
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


class DistributedIdempotencyGuard:
    """Enterprise-grade distributed idempotency coordinator."""

    #: IDEM-FS-01 Part C (SIGN-18/19): without Redis, try again at most this often (None: never).
    redis_retry_seconds: Optional[float] = 30

    def __init__(self, storage_dir: Optional[str] = None):
        self._redis_checked_at = time.time()
        self.redis_client = self._init_redis()
        self.lock_dir = storage_dir or os.path.join(tempfile.gettempdir(), "salaar_idempotency_locks")
        os.makedirs(self.lock_dir, exist_ok=True)

    def _redis(self):
        """The Redis client, or None for the filesystem backend.

        IDEM-FS-01 Part C: the decision is no longer made once at import and kept for the life of the process.
        Without Redis it is retried at most every `redis_retry_seconds`. The backend in use is logged on every change,
        and running on the fallback with DEBUG off is logged as an error once per process, so it is never silent.
        """
        retry = getattr(self, "redis_retry_seconds", None)
        if self.redis_client is None and retry is not None:
            now = time.time()
            if now - getattr(self, "_redis_checked_at", now) >= retry:
                self._redis_checked_at = now
                self.redis_client = self._init_redis()
        self._log_backend()
        return self.redis_client

    def backend(self) -> str:
        """`redis` or `filesystem`: what `/v1/ready` reports, and the staging checklist's proof."""
        return "redis" if self._redis() else "filesystem"

    def _log_backend(self) -> None:
        backend = "redis" if self.redis_client else "filesystem"
        if getattr(self, "_logged_backend", None) != backend:
            self._logged_backend = backend
            logger.info("idempotency backend: %s", backend,
                        extra={"event": "idempotency_backend", "backend": backend})
        if backend == "filesystem" and not getattr(self, "_fallback_logged", False):
            try:
                debug = bool(settings.DEBUG)
            except Exception:  # noqa: BLE001 - settings not configured outside Django
                debug = True
            if not debug:
                self._fallback_logged = True
                logger.error("idempotency is on the filesystem fallback: Redis is unreachable",
                             extra={"event": "idempotency_backend_fallback", "backend": backend})

    def _init_redis(self):
        try:
            import redis
            redis_url = "redis://127.0.0.1:6379/0"
            try:
                from django.conf import settings
                if settings.configured:
                    redis_url = getattr(settings, "REDIS_URL", redis_url)
            except Exception:
                pass
            redis_url = os.environ.get("REDIS_URL", redis_url)
            client = redis.from_url(redis_url, socket_timeout=0.5, socket_connect_timeout=0.5)
            client.ping()
            return client
        except Exception:
            return None

    def acquire(
        self,
        key: str,
        payload: Any,
        ttl_seconds: Optional[int] = None,
    ) -> IdempotencyDecision:
        """Atomically acquire idempotency key.
        
        Returns:
            IdempotencyDecision indicating if the request is permitted to proceed.
        """
        if not key:
            return IdempotencyDecision(allowed=True, status="acquired", message="No key provided")

        payload_h = hash_payload(payload)
        ttl_seconds = int(ttl_seconds or in_flight_ttl())

        if self._redis():
            return self._acquire_redis(key, payload_h, ttl_seconds)
        return self._acquire_fs(key, payload_h, ttl_seconds)

    def complete(
        self,
        key: str,
        execution_id: str,
        payload: Any,
        ttl_seconds: int = COMPLETED_TTL_SECONDS,
        outcome: Optional[dict] = None,
    ) -> None:
        """Mark execution as completed with durable execution metadata.

        `outcome` (DEF-CC-021) records what the run did, for an exact replay. Omitted, the record carries none and a
        replay says the result was not recorded rather than guessing.
        """
        if not key:
            return
        payload_h = hash_payload(payload)
        if self._redis():
            self._complete_redis(key, execution_id, payload_h, ttl_seconds, outcome)
        else:
            self._complete_fs(key, execution_id, payload_h, ttl_seconds, outcome)

    def release(self, key: str) -> None:
        """Release lock upon failure to allow immediate safe client retry."""
        if not key:
            return
        if self._redis():
            try:
                self.redis_client.delete(f"idemp:{key}")
            except Exception:
                pass
        else:
            lock_path = os.path.join(self.lock_dir, f"{key}.lock")
            try:
                if os.path.exists(lock_path):
                    os.remove(lock_path)
            except OSError:
                pass

    # --- Redis Implementation ---
    def _acquire_redis(self, key: str, payload_h: str, ttl: int) -> IdempotencyDecision:
        redis_key = f"idemp:{key}"
        data = json.dumps({"state": "IN_FLIGHT", "hash": payload_h, "created_at": time.time()})
        try:
            acquired = self.redis_client.set(redis_key, data, nx=True, ex=ttl)
            if acquired:
                return IdempotencyDecision(allowed=True, status="acquired", message="Key acquired")
            
            # Key already exists: inspect state
            raw = self.redis_client.get(redis_key)
            if not raw:
                # Expired between set and get; retry once
                acquired_retry = self.redis_client.set(redis_key, data, nx=True, ex=ttl)
                if acquired_retry:
                    return IdempotencyDecision(allowed=True, status="acquired", message="Key acquired after expiry")
                return IdempotencyDecision(allowed=False, status="in_flight", message="Concurrent request in flight")

            record = json.loads(raw.decode("utf-8"))
            if record.get("hash") != payload_h:
                return IdempotencyDecision(
                    allowed=False,
                    status="payload_mismatch",
                    message="Idempotency-Key collision with different payload parameters",
                )
            if record.get("state") == "COMPLETED":
                return IdempotencyDecision(
                    allowed=False,
                    status="completed",
                    message="Request already completed",
                    execution_id=record.get("execution_id"),
                    outcome=record.get("outcome"),
                )
            return IdempotencyDecision(allowed=False, status="in_flight", message="Concurrent request in flight")
        except Exception as exc:
            logger.warning("Redis idempotency error; falling back to OS lock: %s", exc)
            return self._acquire_fs(key, payload_h, ttl)

    def _complete_redis(self, key: str, exec_id: str, payload_h: str, ttl: int,
                        outcome: Optional[dict] = None) -> None:
        redis_key = f"idemp:{key}"
        record = {
            "state": "COMPLETED",
            "execution_id": exec_id,
            "hash": payload_h,
            "completed_at": time.time(),
        }
        if outcome is not None:
            record["outcome"] = outcome
        data = json.dumps(record)
        try:
            self.redis_client.set(redis_key, data, ex=ttl)
        except Exception as exc:
            logger.warning("Redis complete error: %s", exc)

    # --- Atomic OS Filesystem Lock Implementation ---
    def _acquire_fs(self, key: str, payload_h: str, ttl: int) -> IdempotencyDecision:
        safe_key = "".join(c for c in key if c.isalnum() or c in "-_")
        lock_path = os.path.join(self.lock_dir, f"{safe_key}.lock")
        now = time.time()

        # Check existing lock file
        if os.path.exists(lock_path):
            try:
                with open(lock_path, "r", encoding="utf-8") as f:
                    record = json.load(f)
                # IDEM-FS-01 Part A (SIGN-18): a record keeps its OWN lifetime. A finished request used to go stale
                # after the 60 s in-flight TTL, so a retry a minute later ran (and paid for) the request again.
                # Records written before the fix carry no `expires_at` and are judged by their state.
                expires_at = record.get("expires_at")
                if expires_at is None:
                    lifetime = COMPLETED_TTL_SECONDS if record.get("state") == "COMPLETED" else ttl
                    expires_at = record.get("created_at", 0) + lifetime
                if now >= expires_at:
                    # Stale lock; remove and re-acquire
                    try:
                        os.remove(lock_path)
                    except OSError:
                        pass
                else:
                    if record.get("hash") != payload_h:
                        return IdempotencyDecision(
                            allowed=False,
                            status="payload_mismatch",
                            message="Idempotency-Key collision with different payload parameters",
                        )
                    if record.get("state") == "COMPLETED":
                        return IdempotencyDecision(
                            allowed=False,
                            status="completed",
                            message="Request already completed",
                            execution_id=record.get("execution_id"),
                            outcome=record.get("outcome"),
                        )
                    return IdempotencyDecision(allowed=False, status="in_flight", message="Concurrent request in flight")
            except (json.JSONDecodeError, OSError):
                try:
                    os.remove(lock_path)
                except OSError:
                    pass

        # Atomic file creation using OS-level flags (O_CREAT | O_EXCL)
        flags = os.O_CREAT | os.O_EXCL | os.O_RDWR
        try:
            fd = os.open(lock_path, flags)
            payload_data = json.dumps({"state": "IN_FLIGHT", "hash": payload_h, "created_at": now,
                                       "expires_at": now + ttl})
            os.write(fd, payload_data.encode("utf-8"))
            os.close(fd)
            return IdempotencyDecision(allowed=True, status="acquired", message="Key acquired")
        except FileExistsError:
            # Concurrent race won by another worker process
            return IdempotencyDecision(allowed=False, status="in_flight", message="Concurrent request in flight")
        except Exception as exc:
            logger.error("OS lock open failure: %s", exc)
            return IdempotencyDecision(allowed=True, status="acquired", message="Fallback unconstrained")

    def _complete_fs(self, key: str, exec_id: str, payload_h: str, ttl: int,
                     outcome: Optional[dict] = None) -> None:
        safe_key = "".join(c for c in key if c.isalnum() or c in "-_")
        lock_path = os.path.join(self.lock_dir, f"{safe_key}.lock")
        try:
            now = time.time()
            record = {
                "state": "COMPLETED",
                "execution_id": exec_id,
                "hash": payload_h,
                "created_at": now,
                "expires_at": now + ttl,
            }
            if outcome is not None:
                record["outcome"] = outcome
            data = json.dumps(record)
            with open(lock_path, "w", encoding="utf-8") as f:
                f.write(data)
        except Exception as exc:
            logger.warning("FS complete error: %s", exc)


# Global instance
idempotency_guard = DistributedIdempotencyGuard()
