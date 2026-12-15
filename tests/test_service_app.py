"""Route envelopes and lifespan ownership without accessing USB."""

from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient
from tests.test_service_codec import REQUEST

from skreader.service.app import create_app, usb_location
from skreader.service.codec import RequestConfig, envelope
from skreader.service.manager import DeviceManager


@pytest.fixture
def client():
    manager = MagicMock()
    manager.submit.return_value = envelope(0, "ok", {"id": "accepted"})
    manager.result.return_value = envelope(1, "measurement pending")
    manager.button_result.return_value = envelope(
        1, "waiting for button measurement"
    )
    manager.status.return_value = {"state": "connected", "firmware": 13}
    with TestClient(create_app(manager)) as connection:
        manager.start.assert_called_once()
        yield connection, manager
    manager.stop.assert_called_once()


@pytest.mark.parametrize(
    "body",
    [
        "",
        "{",
        "null",
        "[]",
        "true",
        '{"measuringMode":true}',
        '{"measuringMode":NaN}',
        '{"measuringMode":Infinity}',
    ],
)
def test_bad_bodies_keep_proxy_envelope_and_http_200(client, body):
    connection, manager = client
    response = connection.post("/measure", content=body)
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/json"
    payload = response.json()
    assert payload["code"] == -1
    assert payload["message"].startswith("invalid request body: ")
    assert payload["data"] is None
    manager.submit.assert_not_called()


def test_routes_keep_exact_envelopes_and_ignored_fields(client):
    connection, manager = client
    response = connection.post(
        "/measure", json={**REQUEST, "measuringMethod": {"ignored": True}}
    )
    assert response.json() == envelope(0, "ok", {"id": "accepted"})
    manager.submit.assert_called_once_with(RequestConfig(0, 0, 0, 1))
    assert connection.get("/measure/accepted").json() == envelope(
        1, "measurement pending"
    )
    manager.result.assert_called_once_with("accepted")
    assert connection.get("/button-measure").json() == envelope(
        1, "waiting for button measurement"
    )
    assert connection.get("/status").json() == envelope(
        0, "ok", manager.status.return_value
    )


def test_unexpected_errors_use_generic_envelope():
    manager = MagicMock()
    manager.result.side_effect = RuntimeError("internal details")
    with TestClient(
        create_app(manager), raise_server_exceptions=False
    ) as client:
        response = client.get("/measure/accepted")
    assert response.status_code == 200
    assert response.json() == envelope(-2, "internal service error")


def test_failed_start_attempts_cleanup():
    manager = MagicMock()
    manager.start.side_effect = RuntimeError("thread start failed")
    with pytest.raises(RuntimeError, match="thread start failed"):
        with TestClient(create_app(manager)):
            pass
    manager.stop.assert_called_once()


def test_thread_start_failure_keeps_original_error_and_visible_state(
    monkeypatch,
):
    def fail_start(thread):
        raise RuntimeError("cannot start thread")

    monkeypatch.setattr("threading.Thread.start", fail_start)
    manager = DeviceManager()
    with pytest.raises(RuntimeError, match="cannot start thread"):
        manager.start()
    manager.stop()
    assert manager.status()["state"] == "failed"
    assert not manager.status()["workerAlive"]


def test_explicit_usb_location_requires_both_values(monkeypatch):
    monkeypatch.delenv("SKREADER_USB_BUS", raising=False)
    monkeypatch.delenv("SKREADER_USB_ADDRESS", raising=False)
    assert usb_location() is None
    monkeypatch.setenv("SKREADER_USB_BUS", "2")
    with pytest.raises(ValueError, match="both"):
        usb_location()
    monkeypatch.setenv("SKREADER_USB_ADDRESS", "46")
    assert usb_location() == (2, 46)
