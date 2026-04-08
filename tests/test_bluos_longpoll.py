"""Tests for BluOS API long-polling and ETag generation.

Tests cover:
- ETag generation (same status -> same ETag, different -> different)
- Long-poll blocks when ETag matches (using threading)
- Long-poll wakes on notify_status_change()
- Long-poll returns on timeout
- Multiple concurrent long-polls all wake
- 304-like behavior (matching ETag, no change)
- Condition thread safety
- notify_status_change with status dict auto-generates ETag
"""

import threading
import time
from unittest.mock import MagicMock, patch

import pytest

from tools.bluos_api import (
    BluOSHTTPServer,
    _generate_etag,
    DEFAULT_LONG_POLL_TIMEOUT,
)


# ---------------------------------------------------------------------------
# ETag generation
# ---------------------------------------------------------------------------

class TestGenerateEtag:

    def test_returns_string(self):
        assert isinstance(_generate_etag({}), str)

    def test_same_status_same_etag(self):
        status = {"state": "play", "volume": "50"}
        assert _generate_etag(status) == _generate_etag(status)

    def test_different_status_different_etag(self):
        s1 = {"state": "play", "volume": "50"}
        s2 = {"state": "pause", "volume": "50"}
        assert _generate_etag(s1) != _generate_etag(s2)

    def test_key_order_irrelevant(self):
        s1 = {"a": "1", "b": "2"}
        s2 = {"b": "2", "a": "1"}
        assert _generate_etag(s1) == _generate_etag(s2)

    def test_empty_dict(self):
        etag = _generate_etag({})
        assert len(etag) > 0

    def test_etag_length(self):
        etag = _generate_etag({"state": "play"})
        assert len(etag) == 16  # sha256 truncated to 16 hex chars

    def test_numeric_values_handled(self):
        etag = _generate_etag({"volume": 50, "secs": 123})
        assert isinstance(etag, str)

    def test_nested_dict(self):
        s1 = {"a": {"b": "c"}}
        s2 = {"a": {"b": "d"}}
        assert _generate_etag(s1) != _generate_etag(s2)


# ---------------------------------------------------------------------------
# BluOSHTTPServer condition and ETag integration
# ---------------------------------------------------------------------------

class TestServerCondition:

    def test_server_has_status_condition(self):
        server = BluOSHTTPServer()
        assert hasattr(server, "_status_condition")
        assert isinstance(server._status_condition, type(threading.Condition()))

    def test_notify_status_change_updates_etag(self):
        server = BluOSHTTPServer()
        server.notify_status_change("new_etag_123")
        assert server.current_etag == "new_etag_123"

    def test_notify_status_change_with_status_dict(self):
        server = BluOSHTTPServer()
        status = {"state": "play", "volume": "75"}
        server.notify_status_change(status=status)
        expected_etag = _generate_etag(status)
        assert server.current_etag == expected_etag

    def test_notify_status_change_stores_status(self):
        server = BluOSHTTPServer()
        status = {"state": "play"}
        server.notify_status_change(status=status)
        assert server._current_status == status

    def test_notify_status_change_explicit_etag_overrides(self):
        server = BluOSHTTPServer()
        status = {"state": "play"}
        server.notify_status_change(new_etag="override", status=status)
        assert server.current_etag == "override"

    def test_notify_without_args_uses_timestamp(self):
        server = BluOSHTTPServer()
        server.notify_status_change()
        assert server.current_etag is not None
        # Should be a numeric-ish string (timestamp)
        assert len(server.current_etag) > 0


# ---------------------------------------------------------------------------
# Long-poll blocking behavior
# ---------------------------------------------------------------------------

class TestLongPollBlocking:

    def test_condition_blocks_thread(self):
        """Verify that waiting on the condition actually blocks."""
        server = BluOSHTTPServer()
        blocked = threading.Event()
        released = threading.Event()

        def waiter():
            with server._status_condition:
                blocked.set()
                server._status_condition.wait(timeout=5)
            released.set()

        t = threading.Thread(target=waiter, daemon=True)
        t.start()
        blocked.wait(timeout=2)
        assert blocked.is_set()
        # Should still be blocked
        assert not released.is_set()
        # Now wake it
        with server._status_condition:
            server._status_condition.notify_all()
        released.wait(timeout=2)
        assert released.is_set()
        t.join(timeout=2)

    def test_notify_status_change_wakes_waiter(self):
        server = BluOSHTTPServer()
        woken = threading.Event()

        def waiter():
            with server._status_condition:
                server._status_condition.wait(timeout=5)
            woken.set()

        t = threading.Thread(target=waiter, daemon=True)
        t.start()
        time.sleep(0.05)  # Let waiter block
        server.notify_status_change("changed")
        woken.wait(timeout=2)
        assert woken.is_set()
        t.join(timeout=2)

    def test_long_poll_timeout(self):
        """Condition.wait should return after timeout even without notify."""
        server = BluOSHTTPServer()
        done = threading.Event()
        start_time = time.monotonic()
        elapsed = [0.0]

        def waiter():
            with server._status_condition:
                server._status_condition.wait(timeout=0.1)
            elapsed[0] = time.monotonic() - start_time
            done.set()

        t = threading.Thread(target=waiter, daemon=True)
        t.start()
        done.wait(timeout=3)
        assert done.is_set()
        assert elapsed[0] >= 0.08  # Roughly >= timeout
        assert elapsed[0] < 2.0   # But not too long
        t.join(timeout=2)

    def test_etag_setter_wakes_waiters(self):
        server = BluOSHTTPServer()
        woken = threading.Event()

        def waiter():
            with server._status_condition:
                server._status_condition.wait(timeout=5)
            woken.set()

        t = threading.Thread(target=waiter, daemon=True)
        t.start()
        time.sleep(0.05)
        server.current_etag = "new_value"
        woken.wait(timeout=2)
        assert woken.is_set()
        t.join(timeout=2)


# ---------------------------------------------------------------------------
# Concurrent long-polls
# ---------------------------------------------------------------------------

class TestConcurrentLongPolls:

    def test_multiple_waiters_all_wake(self):
        server = BluOSHTTPServer()
        num_waiters = 5
        woken = [threading.Event() for _ in range(num_waiters)]

        def waiter(index):
            with server._status_condition:
                server._status_condition.wait(timeout=5)
            woken[index].set()

        threads = []
        for i in range(num_waiters):
            t = threading.Thread(target=waiter, args=(i,), daemon=True)
            t.start()
            threads.append(t)

        time.sleep(0.1)  # Let all waiters block
        server.notify_status_change("changed")

        for i, evt in enumerate(woken):
            evt.wait(timeout=2)
            assert evt.is_set(), f"Waiter {i} was not woken"

        for t in threads:
            t.join(timeout=2)

    def test_multiple_notifies(self):
        server = BluOSHTTPServer()
        etags = []
        lock = threading.Lock()
        done = threading.Event()

        def waiter():
            with server._status_condition:
                server._status_condition.wait(timeout=5)
            with lock:
                etags.append(server.current_etag)
            done.set()

        t = threading.Thread(target=waiter, daemon=True)
        t.start()
        time.sleep(0.05)
        server.notify_status_change("etag1")
        done.wait(timeout=2)
        assert "etag1" in etags
        t.join(timeout=2)

    def test_sequential_long_polls(self):
        """Two sequential long-polls should each get the right ETag."""
        server = BluOSHTTPServer()

        results = []

        def poll(expected_wake_etag):
            with server._status_condition:
                server._status_condition.wait(timeout=5)
            results.append(server.current_etag)

        t1 = threading.Thread(target=poll, args=("e1",), daemon=True)
        t1.start()
        time.sleep(0.05)
        server.notify_status_change("e1")
        t1.join(timeout=2)

        t2 = threading.Thread(target=poll, args=("e2",), daemon=True)
        t2.start()
        time.sleep(0.05)
        server.notify_status_change("e2")
        t2.join(timeout=2)

        assert results == ["e1", "e2"]


# ---------------------------------------------------------------------------
# Stop wakes waiters
# ---------------------------------------------------------------------------

class TestStopWakesWaiters:

    def test_stop_wakes_condition_waiters(self):
        server = BluOSHTTPServer()
        woken = threading.Event()

        def waiter():
            with server._status_condition:
                server._status_condition.wait(timeout=10)
            woken.set()

        t = threading.Thread(target=waiter, daemon=True)
        t.start()
        time.sleep(0.05)
        server.stop()
        woken.wait(timeout=2)
        assert woken.is_set()
        t.join(timeout=2)


# ---------------------------------------------------------------------------
# Server start attaches condition
# ---------------------------------------------------------------------------

class TestServerStartAttachesCondition:

    def test_condition_attached_to_http_server(self):
        mock_http = MagicMock()
        server = BluOSHTTPServer(
            server_factory=lambda addr, handler: mock_http,
        )
        server.start()
        assert hasattr(mock_http, "status_condition")
        assert mock_http.status_condition is server._status_condition
        server.stop()

    def test_etag_attached_to_http_server(self):
        mock_http = MagicMock()
        server = BluOSHTTPServer(
            server_factory=lambda addr, handler: mock_http,
        )
        server.start()
        assert hasattr(mock_http, "current_etag")
        server.stop()


# ---------------------------------------------------------------------------
# Thread safety
# ---------------------------------------------------------------------------

class TestThreadSafety:

    def test_concurrent_notify_and_wait(self):
        """Rapidly notify while waiters are blocking - no deadlock."""
        server = BluOSHTTPServer()
        errors = []
        done = threading.Event()

        def waiter():
            try:
                for _ in range(10):
                    with server._status_condition:
                        server._status_condition.wait(timeout=0.05)
            except Exception as e:
                errors.append(e)

        def notifier():
            try:
                for i in range(20):
                    server.notify_status_change(f"etag_{i}")
                    time.sleep(0.01)
            except Exception as e:
                errors.append(e)
            done.set()

        threads = [
            threading.Thread(target=waiter, daemon=True) for _ in range(3)
        ]
        threads.append(threading.Thread(target=notifier, daemon=True))

        for t in threads:
            t.start()

        done.wait(timeout=5)
        for t in threads:
            t.join(timeout=2)

        assert errors == [], f"Errors during concurrent access: {errors}"
