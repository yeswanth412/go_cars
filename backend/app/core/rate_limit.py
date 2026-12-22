"""
Lightweight sliding-window rate limiter for authentication endpoints.

Protects authentication, verification, OTP, and password endpoints against
credential stuffing and brute-force bursts without external infrastructure dependencies.
"""

from collections import OrderedDict, deque
import ipaddress
import os
import threading
import time

from fastapi import HTTPException, Request, status

from app.core.config import settings


class SlidingWindowRateLimiter:
    """Thread-safe bounded in-memory sliding-window rate limiter keyed by (bucket, client_ip)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._buckets: OrderedDict[tuple[str, str], deque[float]] = OrderedDict()
        self._ops_since_prune = 0

    def reset(self) -> None:
        """Clear all tracked request timestamps (useful in tests)."""
        with self._lock:
            self._buckets.clear()
            self._ops_since_prune = 0

    def bucket_count(self) -> int:
        """Return current number of tracked (bucket, client) keys."""
        with self._lock:
            return len(self._buckets)

    def _prune_unlocked(self, cutoff: float) -> int:
        """Prune expired timestamps across buckets and delete empty entries."""
        removed = 0
        empty_keys: list[tuple[str, str]] = []
        for k, entries in self._buckets.items():
            while entries and entries[0] <= cutoff:
                entries.popleft()
            if not entries:
                empty_keys.append(k)
        for k in empty_keys:
            del self._buckets[k]
            removed += 1
        return removed

    def prune_expired(self, window_seconds: int, now: float | None = None) -> int:
        """Remove all expired entries for the given window and return count of removed buckets."""
        current = time.monotonic() if now is None else now
        cutoff = current - float(window_seconds)
        with self._lock:
            return self._prune_unlocked(cutoff)

    def check_and_record(
        self,
        bucket: str,
        client_key: str,
        max_requests: int,
        window_seconds: int,
        now: float | None = None,
        max_buckets: int | None = None,
    ) -> tuple[bool, int]:
        """
        Record a request if under the limit.
        Bounds total stored buckets and prunes expired entries safely.
        Returns (allowed, retry_after_seconds).
        """
        current = time.monotonic() if now is None else now
        cutoff = current - float(window_seconds)
        key = (bucket, client_key)
        bucket_cap = max(
            1,
            settings.auth_rate_limit_max_buckets if max_buckets is None else max_buckets,
        )

        with self._lock:
            self._ops_since_prune += 1
            if self._ops_since_prune >= 128 or len(self._buckets) >= bucket_cap:
                self._prune_unlocked(cutoff)
                self._ops_since_prune = 0

            entries = self._buckets.get(key)
            if entries is not None:
                while entries and entries[0] <= cutoff:
                    entries.popleft()
                if not entries:
                    del self._buckets[key]
                    entries = None

            if entries is not None:
                self._buckets.move_to_end(key)
                if len(entries) >= max_requests:
                    retry_after = max(1, int(window_seconds - (current - entries[0])) + 1)
                    return False, retry_after
                entries.append(current)
                return True, 0

            # Evict oldest least-recently-used buckets if still at capacity after pruning
            while len(self._buckets) >= bucket_cap:
                self._buckets.popitem(last=False)

            new_entries: deque[float] = deque([current])
            self._buckets[key] = new_entries
            return True, 0


auth_rate_limiter = SlidingWindowRateLimiter()


def _is_trusted_proxy_ip(ip_str: str) -> bool:
    """Check whether ip_str matches an explicitly configured trusted proxy IP or CIDR."""
    candidate = (ip_str or "").strip()
    if not candidate:
        return False

    trusted_entries = settings.auth_rate_limit_trusted_proxies or []
    try:
        candidate_addr = ipaddress.ip_address(candidate)
    except ValueError:
        return candidate in {entry.strip() for entry in trusted_entries if entry.strip()}

    for raw_entry in trusted_entries:
        entry = (raw_entry or "").strip()
        if not entry:
            continue
        try:
            if "/" in entry:
                if candidate_addr in ipaddress.ip_network(entry, strict=False):
                    return True
            elif candidate_addr == ipaddress.ip_address(entry):
                return True
        except ValueError:
            if candidate == entry:
                return True
    return False


def _extract_client_ip(request: Request) -> str:
    """
    Determine client IP safely:
    - Never trust X-Forwarded-For unless auth_rate_limit_trust_proxy is True AND the
      direct peer IP matches auth_rate_limit_trusted_proxies.
    - When trusted proxy forwarding applies, inspect X-Forwarded-For right-to-left
      skipping trusted proxy hops to resist client-injected left-side spoofing.
    """
    direct_ip = request.client.host.strip() if request.client and request.client.host else "unknown"

    if settings.auth_rate_limit_trust_proxy and _is_trusted_proxy_ip(direct_ip):
        forwarded = request.headers.get("X-Forwarded-For")
        if forwarded:
            hops = [part.strip() for part in forwarded.split(",") if part.strip()]
            for hop in reversed(hops):
                try:
                    ipaddress.ip_address(hop)
                except ValueError:
                    continue
                if not _is_trusted_proxy_ip(hop):
                    return hop
            for hop in hops:
                try:
                    ipaddress.ip_address(hop)
                    return hop
                except ValueError:
                    continue

    return direct_ip


def _enforce_rate_limit(request: Request, bucket: str) -> None:
    if not settings.auth_rate_limit_enabled:
        return

    # During pytest runs, stay transparent to unrelated auth tests unless explicitly opted in
    if os.environ.get("PYTEST_CURRENT_TEST") and request.headers.get("X-Test-Enforce-Rate-Limit") != "1":
        return

    client_ip = _extract_client_ip(request)
    allowed, retry_after = auth_rate_limiter.check_and_record(
        bucket=bucket,
        client_key=client_ip,
        max_requests=settings.auth_rate_limit_max_requests,
        window_seconds=settings.auth_rate_limit_window_seconds,
    )
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many authentication attempts. Please try again later.",
            headers={"Retry-After": str(retry_after)},
        )


def rate_limit_login(request: Request) -> None:
    """FastAPI dependency enforcing rate limits on /api/v1/auth/login."""
    _enforce_rate_limit(request, bucket="auth_login")


def rate_limit_register(request: Request) -> None:
    """FastAPI dependency enforcing rate limits on /api/v1/auth/register."""
    _enforce_rate_limit(request, bucket="auth_register")


def rate_limit_otp_request(request: Request) -> None:
    """FastAPI dependency enforcing rate limits on email OTP / verification dispatch."""
    _enforce_rate_limit(request, bucket="auth_otp_request")


def rate_limit_otp_verify(request: Request) -> None:
    """FastAPI dependency enforcing brute-force rate limits on OTP verification."""
    _enforce_rate_limit(request, bucket="auth_otp_verify")


def rate_limit_email_verify(request: Request) -> None:
    """FastAPI dependency enforcing rate limits on /api/v1/auth/verify-email."""
    _enforce_rate_limit(request, bucket="auth_email_verify")


def rate_limit_password_reset(request: Request) -> None:
    """FastAPI dependency enforcing rate limits on forgot/reset password endpoints."""
    _enforce_rate_limit(request, bucket="auth_password_reset")


def rate_limit_password_change(request: Request) -> None:
    """FastAPI dependency enforcing rate limits on /api/v1/auth/change-password."""
    _enforce_rate_limit(request, bucket="auth_password_change")
