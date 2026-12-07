import asyncio
import time

import pytest
from app.core.circuit_breaker import CircuitBreaker, CircuitBreakerOpenException


@pytest.mark.asyncio
async def test_circuit_breaker_trips_to_open():
    """
    Verify that 5 consecutive failures cause the circuit breaker to transition to OPEN state.
    """
    breaker = CircuitBreaker(
        name="test_service",
        failure_threshold=5,
        recovery_timeout=30.0,
        rolling_window=60.0,
        call_timeout=1.0,
        max_concurrent=5
    )

    async def failing_func():
        raise ValueError("Simulated network failure")

    # Record 5 failures
    for _ in range(5):
        with pytest.raises(ValueError):
            await breaker.call(failing_func)

    assert breaker.state == "OPEN"
    assert breaker.trips_total == 1

    # Next call should fast-fail with CircuitBreakerOpenException without invoking func
    with pytest.raises(CircuitBreakerOpenException) as exc_info:
        await breaker.call(failing_func)
    
    assert "Circuit breaker is OPEN" in str(exc_info.value)


@pytest.mark.asyncio
async def test_circuit_breaker_half_open_recovery():
    """
    Verify transition from OPEN to HALF-OPEN after cool-down, and to CLOSED upon success.
    """
    breaker = CircuitBreaker(
        name="recovery_service",
        failure_threshold=2,
        recovery_timeout=0.2,  # Short recovery for testing
        rolling_window=60.0,
        call_timeout=1.0,
        max_concurrent=5
    )

    async def failing_func():
        raise ValueError("Fail")

    async def succeeding_func():
        return "Success"

    # Trip breaker
    for _ in range(2):
        with pytest.raises(ValueError):
            await breaker.call(failing_func)

    assert breaker.state == "OPEN"

    # Wait for cool-down
    await asyncio.sleep(0.25)

    # Next call should attempt HALF-OPEN probe
    res = await breaker.call(succeeding_func)
    assert res == "Success"
    assert breaker.state == "CLOSED"


@pytest.mark.asyncio
async def test_circuit_breaker_call_timeout():
    """
    Verify that calls exceeding call_timeout raise TimeoutError and count as failures.
    """
    breaker = CircuitBreaker(
        name="timeout_service",
        failure_threshold=2,
        recovery_timeout=30.0,
        rolling_window=60.0,
        call_timeout=0.1,
        max_concurrent=5
    )

    async def slow_func():
        await asyncio.sleep(0.5)

    with pytest.raises(asyncio.TimeoutError):
        await breaker.call(slow_func)

    assert len(breaker.failures) == 1


@pytest.mark.asyncio
async def test_circuit_breaker_half_open_probe_failure_reopens():
    """
    Verify that a failure during HALF-OPEN probe immediately transitions back to OPEN
    and increments trips_total.
    """
    breaker = CircuitBreaker(
        name="reopen_service",
        failure_threshold=2,
        recovery_timeout=0.1,
        rolling_window=60.0,
        call_timeout=1.0,
        max_concurrent=5,
    )

    async def failing_func():
        raise RuntimeError("Down again")

    for _ in range(2):
        with pytest.raises(RuntimeError):
            await breaker.call(failing_func)

    assert breaker.state == "OPEN"
    assert breaker.trips_total == 1

    await asyncio.sleep(0.15)

    # Probe fails -> should immediately re-open
    with pytest.raises(RuntimeError):
        await breaker.call(failing_func)

    assert breaker.state == "OPEN"
    assert breaker.trips_total == 2


@pytest.mark.asyncio
async def test_circuit_breaker_rolling_window_expires_old_failures():
    """
    Verify that failures older than rolling_window are evicted and do not trip the breaker.
    """
    breaker = CircuitBreaker(
        name="window_service",
        failure_threshold=3,
        recovery_timeout=30.0,
        rolling_window=0.15,
        call_timeout=1.0,
        max_concurrent=5,
    )

    async def failing_func():
        raise ValueError("Transient error")

    # 2 failures at t=0
    for _ in range(2):
        with pytest.raises(ValueError):
            await breaker.call(failing_func)
    assert breaker.state == "CLOSED"

    # Wait past rolling_window so the first 2 failures expire
    await asyncio.sleep(0.2)

    # 1 more failure should NOT trip threshold of 3
    with pytest.raises(ValueError):
        await breaker.call(failing_func)
    assert breaker.state == "CLOSED"
    assert len(breaker.failures) == 1


@pytest.mark.asyncio
async def test_circuit_breaker_sync_callable_support():
    """
    Verify CircuitBreaker.call supports synchronous functions via run_in_executor.
    """
    breaker = CircuitBreaker(name="sync_service", failure_threshold=2, call_timeout=1.0)

    def sync_add(a, b):
        return a + b

    result = await breaker.call(sync_add, 3, 4)
    assert result == 7
    assert breaker.state == "CLOSED"


@pytest.mark.asyncio
async def test_circuit_breaker_concurrency_semaphore():
    """
    Verify max_concurrent bounds the number of simultaneous in-flight calls.
    """
    breaker = CircuitBreaker(name="conc_service", max_concurrent=2, call_timeout=2.0)
    active = 0
    peak = 0

    async def tracked_call():
        nonlocal active, peak
        active += 1
        peak = max(peak, active)
        await asyncio.sleep(0.05)
        active -= 1
        return True

    results = await asyncio.gather(*[breaker.call(tracked_call) for _ in range(6)])
    assert all(results)
    assert peak <= 2


@pytest.mark.asyncio
async def test_circuit_breaker_get_status_telemetry():
    """
    Verify get_status reports accurate state, failure_count, trips_total, and config.
    """
    breaker = CircuitBreaker(
        name="telemetry_service",
        failure_threshold=2,
        recovery_timeout=10.0,
        rolling_window=60.0,
        call_timeout=2.5,
        max_concurrent=4,
    )

    status = breaker.get_status()
    assert status == {
        "name": "telemetry_service",
        "state": "CLOSED",
        "failure_count": 0,
        "trips_total": 0,
        "max_concurrent": 4,
        "call_timeout": 2.5,
    }
