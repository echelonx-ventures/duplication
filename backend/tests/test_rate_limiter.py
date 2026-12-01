"""Tests for security/rate_limiter module."""
import sys
import os
import time
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from backend.security.rate_limiter import RateLimiter, rate_limiter
from backend.settings import AppSettings


# ---------------------------------------------------------------------------
# Helpers — swap in a test config so we control limits and window size.
# ---------------------------------------------------------------------------

def _make_cfg(max_requests: int = 10, window_seconds: int = 60, enabled: bool = True):
    """Build a fresh AppSettings snapshot for testing."""
    return AppSettings(
        app_name="Test",
        app_version="0.1.0",
        secret_key="test_secret_key",
        admin_username="admin",
        admin_password="admin123",
        rate_limit_max_requests=max_requests,
        rate_limit_window_seconds=window_seconds,
        rate_limit_enabled=enabled,
    )


def _apply_cfg(monkeypatch, cfg_obj):
    """Patch cfg in BOTH settings and rate_limiter modules.

    The rate_limiter module imports `cfg` directly, so patching only
    backend.settings.cfg is not enough — we must also patch the name
    as seen inside backend.security.rate_limiter.
    """
    monkeypatch.setattr("backend.settings.cfg", cfg_obj)
    monkeypatch.setattr("backend.security.rate_limiter.cfg", cfg_obj)


# ---------------------------------------------------------------------------
# Construction & defaults
# ---------------------------------------------------------------------------

def test_create_rate_limiter(monkeypatch):
    """A RateLimiter can be instantiated (no constructor args)."""
    cfg_obj = _make_cfg()
    _apply_cfg(monkeypatch, cfg_obj)
    limiter = RateLimiter()
    assert limiter is not None
    assert limiter._requests == {}


def test_default_cfg_values(monkeypatch):
    """Default rate-limit config is enabled, 10 reqs / 60s window."""
    cfg_obj = _make_cfg()  # uses AppSettings defaults for rate limit
    _apply_cfg(monkeypatch, cfg_obj)
    assert cfg_obj.rate_limit_enabled is True
    assert cfg_obj.rate_limit_max_requests == 10
    assert cfg_obj.rate_limit_window_seconds == 60


# ---------------------------------------------------------------------------
# is_allowed — basic allow / deny
# ---------------------------------------------------------------------------

def test_allow_up_to_limit(monkeypatch):
    """Requests are allowed up to max_requests."""
    cfg_obj = _make_cfg(max_requests=3, window_seconds=10)
    _apply_cfg(monkeypatch, cfg_obj)
    limiter = RateLimiter()

    assert limiter.is_allowed("1.2.3.4") is True
    assert limiter.is_allowed("1.2.3.4") is True
    assert limiter.is_allowed("1.2.3.4") is True  # last allowed


def test_block_over_limit(monkeypatch):
    """Requests over the limit return False."""
    cfg_obj = _make_cfg(max_requests=2, window_seconds=10)
    _apply_cfg(monkeypatch, cfg_obj)
    limiter = RateLimiter()

    limiter.is_allowed("10.0.0.1")
    limiter.is_allowed("10.0.0.1")
    # Third request should be blocked
    assert limiter.is_allowed("10.0.0.1") is False


# ---------------------------------------------------------------------------
# Window expiry — after window_seconds, the client is allowed again
# ---------------------------------------------------------------------------

def test_allow_after_window_expires(monkeypatch):
    """Requests become allowed again once the time window passes."""
    cfg_obj = _make_cfg(max_requests=2, window_seconds=1)
    _apply_cfg(monkeypatch, cfg_obj)
    limiter = RateLimiter()

    limiter.is_allowed("5.6.7.8")
    limiter.is_allowed("5.6.7.8")
    assert limiter.is_allowed("5.6.7.8") is False  # blocked

    # Wait past the 1-second window
    time.sleep(1.1)

    assert limiter.is_allowed("5.6.7.8") is True  # allowed again


# ---------------------------------------------------------------------------
# Multiple IPs tracked independently
# ---------------------------------------------------------------------------

def test_multiple_ips_independent(monkeypatch):
    """Each IP has its own counter and window."""
    cfg_obj = _make_cfg(max_requests=2, window_seconds=10)
    _apply_cfg(monkeypatch, cfg_obj)
    limiter = RateLimiter()

    # IP A uses up its quota
    limiter.is_allowed("192.168.0.1")
    limiter.is_allowed("192.168.0.1")
    assert limiter.is_allowed("192.168.0.1") is False

    # IP B still has full quota
    assert limiter.is_allowed("192.168.0.2") is True
    assert limiter.is_allowed("192.168.0.2") is True
    assert limiter.is_allowed("192.168.0.2") is False


# ---------------------------------------------------------------------------
# _purge_old — internal timestamp cleanup
# ---------------------------------------------------------------------------

def test_purge_old_removes_expired(monkeypatch):
    """_purge_old removes timestamps outside the current window."""
    cfg_obj = _make_cfg(max_requests=5, window_seconds=1)
    _apply_cfg(monkeypatch, cfg_obj)
    limiter = RateLimiter()

    ip = "10.0.0.5"
    limiter.is_allowed(ip)
    limiter.is_allowed(ip)
    limiter.is_allowed(ip)

    # Artificially add an old timestamp (10 seconds ago)
    limiter._requests[ip].append(time.time() - 10)

    assert len(limiter._requests[ip]) == 4

    # Purge with current time — old entry should vanish
    limiter._purge_old(ip, time.time())
    assert len(limiter._requests[ip]) == 3


def test_purge_old_keeps_recent(monkeypatch):
    """_purge_old keeps timestamps still inside the window."""
    cfg_obj = _make_cfg(max_requests=5, window_seconds=60)
    _apply_cfg(monkeypatch, cfg_obj)
    limiter = RateLimiter()

    ip = "10.0.0.6"
    limiter.is_allowed(ip)
    limiter.is_allowed(ip)

    # Add a timestamp 10 seconds ago (well within 60s window)
    limiter._requests[ip].append(time.time() - 10)
    assert len(limiter._requests[ip]) == 3

    limiter._purge_old(ip, time.time())
    assert len(limiter._requests[ip]) == 3  # nothing removed


# ---------------------------------------------------------------------------
# get_remaining
# ---------------------------------------------------------------------------

def test_get_remaining_counts_down(monkeypatch):
    """get_remaining decreases as requests are made."""
    cfg_obj = _make_cfg(max_requests=5, window_seconds=10)
    _apply_cfg(monkeypatch, cfg_obj)
    limiter = RateLimiter()

    assert limiter.get_remaining("1.1.1.1") == 5
    limiter.is_allowed("1.1.1.1")
    assert limiter.get_remaining("1.1.1.1") == 4
    limiter.is_allowed("1.1.1.1")
    limiter.is_allowed("1.1.1.1")
    assert limiter.get_remaining("1.1.1.1") == 2


# ---------------------------------------------------------------------------
# reset
# ---------------------------------------------------------------------------

def test_reset_single_ip(monkeypatch):
    """reset(ip) clears only that IP's data."""
    cfg_obj = _make_cfg(max_requests=2, window_seconds=10)
    _apply_cfg(monkeypatch, cfg_obj)
    limiter = RateLimiter()

    limiter.is_allowed("a")
    limiter.is_allowed("b")

    limiter.reset("a")
    assert "a" not in limiter._requests
    assert "b" in limiter._requests


def test_reset_all(monkeypatch):
    """reset() with no argument clears all tracked IPs."""
    cfg_obj = _make_cfg(max_requests=2, window_seconds=10)
    _apply_cfg(monkeypatch, cfg_obj)
    limiter = RateLimiter()

    limiter.is_allowed("x")
    limiter.is_allowed("y")
    limiter.reset()
    assert len(limiter._requests) == 0


# ---------------------------------------------------------------------------
# rate_limit_enabled = False bypass
# ---------------------------------------------------------------------------

def test_disabled_rate_limit_always_allowed(monkeypatch):
    """When rate limiting is disabled, every request is allowed."""
    cfg_obj = _make_cfg(max_requests=1, window_seconds=1, enabled=False)
    _apply_cfg(monkeypatch, cfg_obj)
    limiter = RateLimiter()

    for _ in range(5):
        assert limiter.is_allowed("any.ip") is True


def test_disabled_get_remaining(monkeypatch):
    """get_remaining returns max_requests when disabled."""
    cfg_obj = _make_cfg(max_requests=20, window_seconds=60, enabled=False)
    _apply_cfg(monkeypatch, cfg_obj)
    limiter = RateLimiter()
    assert limiter.get_remaining("any.ip") == 20


# ---------------------------------------------------------------------------
# rate_limiter() singleton
# ---------------------------------------------------------------------------

def test_rate_limiter_returns_same_instance():
    """rate_limiter() always returns the same global object."""
    l1 = rate_limiter()
    l2 = rate_limiter()
    assert l1 is l2


def test_rate_limiter_is_a_rate_limiter_instance():
    """The singleton is an instance of RateLimiter."""
    assert isinstance(rate_limiter(), RateLimiter)
