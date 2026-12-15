"""Opt-in Uvicorn/HTTP acquisition using one explicitly selected instrument."""

import os
import socket
import threading
import time

import httpx
import pytest
import uvicorn

from skreader.const import SKF_REMOTE, SKF_STATUS_RING
from skreader.controller import READY_STATUSES
from skreader.device import Device, capabilities_for
from skreader.service.app import create_app
from skreader.service.instrument import Instrument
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


def current_settings(location):
    with Device(time.monotonic() + 30, location) as device:
        identity = device.model_name, device.fw_version
        caps = capabilities_for(*identity)
        assert caps.has_ambient, f"Unqualified instrument: {identity}"
        device.cmd_set_remote_mode_on()
        assert device.cmd_read_setting("MM") == 0
        info = device.cmd_get_device_info()
        assert info.ring == SKF_STATUS_RING.LOW
        assert info.status in READY_STATUSES
        cfg = {
            "measuringMode": 0,
            "fieldOfView": 0,
            "exposureTime": 0,
            "shutterSpeed": 1,
        }
        if caps.has_config_readback:
            cfg["fieldOfView"] = device.cmd_read_setting("AG")
            cfg["exposureTime"] = device.cmd_read_setting("AM")
        return identity, cfg


def check_http_measurement(client, cfg, identity):
    status = wait_response(
        client, "/status", lambda reply: reply["data"]["connected"]
    )
    assert status["data"]["model"] == identity[0]
    assert status["data"]["firmware"] == identity[1]
    submitted = client.post(
        "/measure", json={**cfg, "measuringMethod": {"ignored": True}}
    ).json()
    assert submitted["code"] == 0
    job_id = submitted["data"]["id"]
    result = wait_response(
        client, f"/measure/{job_id}", lambda reply: reply["code"] not in (1, 2)
    )
    assert result["code"] == 0, result
    payload = result["data"]
    assert payload["resultValid"] is True
    assert payload["firmware"] == str(identity[1])
    assert len(payload["ri"]) == 15
    assert len(payload["spec1nm"]) == 401
    assert len(payload["spec5nm"]) == 81
    assert len(payload["hueBins"]) == 16
    assert client.get(f"/measure/{job_id}").json() == result
    rejected = client.post("/measure", json={**cfg, "measuringMode": 1}).json()
    error = wait_response(
        client,
        f'/measure/{rejected["data"]["id"]}',
        lambda reply: reply["code"] not in (1, 2),
    )
    assert error["code"] == -2
    assert "ambient" in error["message"]


@pytest.mark.skipif(
    os.environ.get("SKREADER_SERVICE_TEST") != "1",
    reason="Set SKREADER_SERVICE_TEST=1 and USB bus/address for live HTTP checks",
)
def test_live_http_acquisition_and_release():
    location = int(os.environ["SKREADER_USB_BUS"]), int(
        os.environ["SKREADER_USB_ADDRESS"]
    )
    identity, cfg = current_settings(location)
    manager = DeviceManager(lambda: Instrument(location))
    server = uvicorn.Server(
        uvicorn.Config(create_app(manager), log_level="warning")
    )
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
        thread = threading.Thread(
            target=server.run, kwargs={"sockets": [listener]}
        )
        thread.start()
        try:
            with httpx.Client(
                base_url=f"http://127.0.0.1:{port}", timeout=5
            ) as client:
                check_http_measurement(client, cfg, identity)
        finally:
            server.should_exit = True
            thread.join(timeout=37)
            assert not thread.is_alive()
    assert not manager.status()["workerAlive"]
    assert not manager.status()["connected"]
    with Device(time.monotonic() + 5, location) as device:
        assert device.cmd_get_device_info().remote == SKF_REMOTE.REMOTE_OFF
    assert current_settings(location) == (identity, cfg)
