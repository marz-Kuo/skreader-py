"""The entry point owns worker startup and cleanup on every exit path."""

from unittest.mock import MagicMock

import main as service
import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def entry_point(monkeypatch):
    manager = MagicMock()
    server = MagicMock()
    monkeypatch.setattr(service, "DeviceManager", lambda: manager)
    monkeypatch.setattr(service.uvicorn, "run", server)
    monkeypatch.setattr("sys.argv", ["main.py"])
    return manager, server


def test_normal_exit_stops_worker_and_uses_requested_address(
    entry_point, monkeypatch
):
    manager, server = entry_point
    monkeypatch.setattr(
        "sys.argv",
        ["main.py", "--host", "0.0.0.0", "--port", "8090"],
    )

    def serve(application, **options):
        manager.start.assert_called_once()
        assert application.state.manager is manager
        assert options == {
            "host": "0.0.0.0",
            "port": 8090,
            "workers": 1,
            "loop": "asyncio",
            "http": "h11",
            "ws": "none",
            "lifespan": "on",
        }

    server.side_effect = serve
    service.main()
    server.assert_called_once()
    manager.stop.assert_called_once()


def test_failed_start_attempts_cleanup(entry_point):
    manager, server = entry_point
    manager.start.side_effect = RuntimeError("thread start failed")
    with pytest.raises(RuntimeError, match="thread start failed"):
        service.main()
    server.assert_not_called()
    manager.stop.assert_called_once()


@pytest.mark.parametrize(
    "error", [RuntimeError("server failed"), SystemExit(1)]
)
def test_server_failure_stops_worker(entry_point, error):
    manager, server = entry_point
    server.side_effect = error
    with pytest.raises(type(error)):
        service.main()
    manager.stop.assert_called_once()


def test_reload_stops_worker_before_next_start(monkeypatch):
    manager = MagicMock()
    monkeypatch.setattr(service.app.state, "manager", manager)

    for start_count in (1, 2):
        with TestClient(service.app):
            assert manager.start.call_count == start_count
            assert manager.stop.call_count == start_count - 1
        assert manager.stop.call_count == start_count


def test_dev_failed_start_cleans_up_worker(monkeypatch):
    manager = MagicMock()
    manager.start.side_effect = RuntimeError("thread start failed")
    monkeypatch.setattr(service.app.state, "manager", manager)

    with pytest.raises(RuntimeError, match="thread start failed"):
        with TestClient(service.app):
            pytest.fail("Application startup should have failed")

    manager.stop.assert_called_once()
