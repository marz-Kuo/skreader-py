"""Opt-in Uvicorn/HTTP acquisition using one connected instrument."""

import os
import socket
import threading
import time
from unittest.mock import patch

import httpx
import pytest
import uvicorn

from skreader.const import SKF_REMOTE, SKF_STATUS_RING
from skreader.device import READY_STATUSES, Device
from skreader.service.app import create_app
from skreader.service.manager import DeviceManager


def wait_response(client, path, is_ready):
    deadline = time.monotonic() + 35
    while time.monotonic() < deadline:
        try:
            response = client.get(path)
        except httpx.ConnectError:
            time.sleep(0.05)
            continue
        assert response.status_code == 200
        payload = response.json()
        if is_ready(payload):
            return payload
        time.sleep(0.05)
    pytest.fail(f"Timed out waiting for {path}")


def current_settings():
    with Device() as device:
        identity = device.model_name, device.fw_version
        assert device.model_name in ("C-7000", "C-800")
        info = device.cmd_get_device_info()
        assert info.ring == SKF_STATUS_RING.LOW
        assert info.status in READY_STATUSES
        cfg = {
            "measuring_mode": 0,
            "field_of_view": 0,
            "exposure_time": 0,
            "shutter_speed": 1,
        }
        if device.model_name == "C-7000":
            assert device.cmd_read_setting("MM") == 0
            cfg["field_of_view"] = device.cmd_read_setting("AG")
            cfg["exposure_time"] = device.cmd_read_setting("AM")
        return identity, cfg


def check_http_measurement(client, cfg, identity):
    status = wait_response(
        client, "/status", lambda reply: reply["data"]["connected"]
    )
    assert status["data"]["model"] == identity[0]
    assert status["data"]["firmware"] == identity[1]
    submitted = client.post(
        "/measure", json={**cfg, "measuring_method": {"ignored": True}}
    ).json()
    assert submitted["code"] == 0
    job_id = submitted["data"]["id"]
    result = wait_response(
        client, f"/measure/{job_id}", lambda reply: reply["code"] not in (1, 2)
    )
    assert result["code"] == 0, result
    payload = result["data"]
    assert payload["result_valid"] is True
    assert payload["firmware"] == str(identity[1])
    assert len(payload["ri"]) == 15
    assert len(payload["spec1nm"]) == 401
    assert len(payload["spec5nm"]) == 81
    assert len(payload["hue_bins"]) == 16
    assert client.get(f"/measure/{job_id}").json() == result
    submitted = client.post(
        "/measure",
        json={
            **cfg,
            "measuring_mode": 1,
            "field_of_view": 1,
            "exposure_time": 2,
        },
    ).json()
    outcome = wait_response(
        client,
        f'/measure/{submitted["data"]["id"]}',
        lambda reply: reply["code"] not in (1, 2),
    )
    if identity[0] == "C-800":
        assert outcome["code"] == 0, outcome
    else:
        assert outcome["code"] == -2
        assert "ambient" in outcome["message"]


@pytest.mark.skipif(
    os.environ.get("SKREADER_SERVICE_TEST") != "1",
    reason="Set SKREADER_SERVICE_TEST=1 with one meter connected",
)
def test_live_http_acquisition_and_release():
    identity, cfg = current_settings()
    manager = DeviceManager()
    server = uvicorn.Server(
        uvicorn.Config(create_app(manager), log_level="warning")
    )
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
        thread = threading.Thread(
            target=server.run, kwargs={"sockets": [listener]}
        )
        try:
            manager.start()
            thread.start()
            with httpx.Client(
                base_url=f"http://127.0.0.1:{port}", timeout=5
            ) as client:
                check_http_measurement(client, cfg, identity)
        finally:
            server.should_exit = True
            if thread.ident is not None:
                thread.join(timeout=37)
            manager.stop()
            assert not thread.is_alive()
    assert manager.status()["ring"] is None
    assert not manager.status()["connected"]
    # Inspect shutdown state before a new session enables remote mode.
    with patch.object(Device, "cmd_set_remote_mode_on"):
        with Device() as device:
            assert device.cmd_get_device_info().remote == SKF_REMOTE.REMOTE_OFF
    assert current_settings() == (identity, cfg)
