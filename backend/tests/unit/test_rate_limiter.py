import time
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import MagicMock, patch

import pytest
from app.auth.rate_limiter import InMemoryRateLimitStorage, check_login_rate_limit, get_client_ip
from app.config import settings
from app.schemas.user import UserCreate
from fastapi import HTTPException, Request


def test_sliding_window_rate_limiting():
    storage = InMemoryRateLimitStorage()
    key = "email:test@example.com"
    limit = 3
    window = 10

    with patch("time.time") as mock_time:
        # Start at timestamp 100.0
        mock_time.return_value = 100.0
        
        # 1st attempt
        allowed, retry = storage.check_and_add(key, limit, window)
        assert allowed is True
        assert retry == 0

        # 2nd attempt at 102.0
        mock_time.return_value = 102.0
        allowed, retry = storage.check_and_add(key, limit, window)
        assert allowed is True
        assert retry == 0

        # 3rd attempt at 104.0
        mock_time.return_value = 104.0
        allowed, retry = storage.check_and_add(key, limit, window)
        assert allowed is True
        assert retry == 0

        # 4th attempt at 105.0 exceeds the limit of 3
        mock_time.return_value = 105.0
        allowed, retry = storage.check_and_add(key, limit, window)
        assert allowed is False
        # Oldest attempt (at 100.0) expires at 110.0. 
        # Time remaining: 110.0 - 105.0 = 5 seconds.
        assert retry == 5

        # 5th attempt at 106.0 still blocked
        mock_time.return_value = 106.0
        allowed, retry = storage.check_and_add(key, limit, window)
        assert allowed is False
        assert retry == 4

        # Fast forward time to 110.5 (past 1st attempt expiration)
        mock_time.return_value = 110.5
        allowed, retry = storage.check_and_add(key, limit, window)
        assert allowed is True
        assert retry == 0

def test_get_client_ip_headers():
    # Test X-Forwarded-For
    req_forwarded = MagicMock(spec=Request)
    req_forwarded.headers = {"X-Forwarded-For": "203.0.113.195, 70.41.3.18, 150.172.238.178"}
    assert get_client_ip(req_forwarded) == "203.0.113.195"

    # Test X-Real-IP
    req_real = MagicMock(spec=Request)
    req_real.headers = {"X-Real-IP": "198.51.100.1"}
    assert get_client_ip(req_real) == "198.51.100.1"

    # Test Fallback request client host
    req_client = MagicMock(spec=Request)
    req_client.headers = {}
    req_client.client = MagicMock()
    req_client.client.host = "192.0.2.1"
    assert get_client_ip(req_client) == "192.0.2.1"


def test_sliding_window_concurrent_load_enforcement():
    """
    Verify sliding window rate limiter enforces exact limit under concurrent threads.
    """
    storage = InMemoryRateLimitStorage()
    key = "ip:203.0.113.10"
    limit = 10
    window = 60

    def attempt(_):
        allowed, _ = storage.check_and_add(key, limit, window)
        return allowed

    with ThreadPoolExecutor(max_workers=20) as pool:
        results = list(pool.map(attempt, range(30)))

    assert results.count(True) == limit
    assert results.count(False) == 20


def test_rate_limiter_key_isolation():
    """
    Verify different keys maintain independent sliding windows.
    """
    storage = InMemoryRateLimitStorage()
    for _ in range(3):
        allowed, _ = storage.check_and_add("email:a@example.com", limit=3, window_seconds=60)
        assert allowed is True

    # Key A is now blocked
    allowed_a, _ = storage.check_and_add("email:a@example.com", limit=3, window_seconds=60)
    assert allowed_a is False

    # Key B should still be allowed
    allowed_b, retry_b = storage.check_and_add("email:b@example.com", limit=3, window_seconds=60)
    assert allowed_b is True
    assert retry_b == 0


def test_rate_limiter_clear_and_reset():
    """
    Verify clear(key) removes only that key and reset() clears all keys.
    """
    storage = InMemoryRateLimitStorage()
    storage.check_and_add("k1", limit=1, window_seconds=60)
    storage.check_and_add("k2", limit=1, window_seconds=60)

    assert storage.check_and_add("k1", limit=1, window_seconds=60)[0] is False
    storage.clear("k1")
    assert storage.check_and_add("k1", limit=1, window_seconds=60)[0] is True
    assert storage.check_and_add("k2", limit=1, window_seconds=60)[0] is False

    storage.reset()
    assert storage.check_and_add("k2", limit=1, window_seconds=60)[0] is True


@pytest.mark.asyncio
async def test_check_login_rate_limit_blocks_email_burst(monkeypatch):
    """
    Verify check_login_rate_limit dependency raises HTTP 429 with Retry-After when email limit is hit.
    """
    from app.auth import rate_limiter

    rate_limiter.limiter_storage.reset()
    monkeypatch.setattr(settings, "RATE_LIMIT_LOGIN_IP_LIMIT", 100)
    monkeypatch.setattr(settings, "RATE_LIMIT_LOGIN_EMAIL_LIMIT", 2)
    monkeypatch.setattr(settings, "RATE_LIMIT_LOGIN_EMAIL_WINDOW", 60)

    req = MagicMock(spec=Request)
    req.headers = {}
    req.client = MagicMock(host="10.0.0.1")
    user_in = UserCreate(email="burst@example.com", password="password123")

    await check_login_rate_limit(req, user_in)
    await check_login_rate_limit(req, user_in)

    with pytest.raises(HTTPException) as exc_info:
        await check_login_rate_limit(req, user_in)

    assert exc_info.value.status_code == 429
    assert "Retry-After" in exc_info.value.headers
    assert exc_info.value.detail["error"]["code"] == "RATE_LIMITED"


@pytest.mark.asyncio
async def test_check_login_rate_limit_blocks_ip_burst(monkeypatch):
    """
    Verify check_login_rate_limit dependency raises HTTP 429 when IP limit is exceeded across emails.
    """
    from app.auth import rate_limiter

    rate_limiter.limiter_storage.reset()
    monkeypatch.setattr(settings, "RATE_LIMIT_LOGIN_IP_LIMIT", 2)
    monkeypatch.setattr(settings, "RATE_LIMIT_LOGIN_IP_WINDOW", 60)
    monkeypatch.setattr(settings, "RATE_LIMIT_LOGIN_EMAIL_LIMIT", 100)

    req = MagicMock(spec=Request)
    req.headers = {"X-Forwarded-For": "198.51.100.42"}
    req.client = MagicMock(host="127.0.0.1")

    await check_login_rate_limit(req, UserCreate(email="u1@example.com", password="password123"))
    await check_login_rate_limit(req, UserCreate(email="u2@example.com", password="password123"))

    with pytest.raises(HTTPException) as exc_info:
        await check_login_rate_limit(req, UserCreate(email="u3@example.com", password="password123"))

    assert exc_info.value.status_code == 429
    assert exc_info.value.detail["error"]["code"] == "RATE_LIMITED"
