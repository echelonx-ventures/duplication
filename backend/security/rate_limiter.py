"""Simple in-memory rate limiter (sliding window per client IP).

Configured via settings: RATE_LIMIT_ENABLED, RATE_LIMIT_MAX_REQUESTS,
RATE_LIMIT_WINDOW_SECONDS.
"""

import time
from collections import defaultdict
from typing import Optional

from backend.settings import cfg


class RateLimiter:
    """Track request timestamps per client IP. Thread-unsafe (single-threaded uvicorn)."""

    def __init__(self) -> None:
        # ip -> list of timestamps
        self._requests: dict[str, list[float]] = defaultdict(list)

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _purge_old(self, ip: str, now: float) -> None:
        """Remove timestamps outside the current window."""
        cutoff = now - cfg.rate_limit_window_seconds
        self._requests[ip] = [
            ts for ts in self._requests[ip] if ts > cutoff
        ]

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def is_allowed(self, client_ip: str) -> bool:
        """Return True if the client may make another request.

        Always returns True when RATE_LIMIT_ENABLED is False.
        """
        if not cfg.rate_limit_enabled:
            return True

        now = time.time()
        self._purge_old(client_ip, now)

        if len(self._requests[client_ip]) >= cfg.rate_limit_max_requests:
            return False

        self._requests[client_ip].append(now)
        return True

    def get_remaining(self, client_ip: str) -> int:
        """Return how many more requests the client can make in this window."""
        if not cfg.rate_limit_enabled:
            return cfg.rate_limit_max_requests

        now = time.time()
        self._purge_old(client_ip, now)
        return max(0, cfg.rate_limit_max_requests - len(self._requests[client_ip]))

    def reset(self, client_ip: Optional[str] = None) -> None:
        """Clear rate-limit data. If *client_ip* is None, reset all."""
        if client_ip:
            self._requests.pop(client_ip, None)
        else:
            self._requests.clear()


# Singleton instance
_limiter: RateLimiter = RateLimiter()


def rate_limiter() -> RateLimiter:
    """Return the global rate-limiter instance."""
    return _limiter
