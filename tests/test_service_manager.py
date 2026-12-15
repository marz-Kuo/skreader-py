"""Deterministic queue, recovery, retention and worker ownership checks."""

import threading
from dataclasses import replace
from unittest.mock import MagicMock

import pytest
from tests.test_service_codec import CONTEXT

from skreader.const import SKF_STATUS_BUTTON
from skreader.device import CommandError, TransportError
from skreader.service.codec import RequestConfig, envelope
from skreader.service.manager import DeviceManager

CFG = RequestConfig(0, 0, 0, 1)
RESPONSES = {
    "pending": {"code": 1, "message": "measurement pending", "data": None},
    "running": {"code": 2, "message": "measurement running", "data": None},
    "unknown": {"code": 3, "message": "unknown measure id", "data": None},
    "full": {"code": 4, "message": "measurement queue full", "data": None},
    "disconnected": {
        "code": 539033602,
        "message": "device not connected",
        "data": None,
    },
    "buttonPending": {
        "code": 1,
        "message": "waiting for button measurement",
        "data": None,
    },
    "buttonRunning": {
        "code": 2,
        "message": "button measurement running",
        "data": None,
    },
}


@pytest.fixture
def worker():
    clock = MagicMock(return_value=100.0)
    instrument = MagicMock()
    instrument.connect.return_value = {
        "model": "C-800",
        "firmware": 13,
        "capabilities": {"has_ambient": True, "has_extended": True},
    }
    instrument.poll.return_value = CONTEXT.info
    instrument.acquire.return_value = {"lux": 2330.0}
    manager = DeviceManager(lambda: instrument, clock)
    assert manager._connect()
    yield manager, instrument, clock
    manager.stop()
    manager._disconnect()


def submit_id(manager):
    return manager.submit(CFG)["data"]["id"]


def test_pending_published_before_job_can_run(worker):
    manager, instrument, clock = worker
    job_id = submit_id(manager)
    assert manager.result(job_id) == RESPONSES["pending"]

    def acquire(cfg, info):
        assert manager.result(job_id) == RESPONSES["running"]
        return {"lux": 2330.0}

    instrument.acquire.side_effect = acquire
    manager._tick()
    assert manager.result(job_id) == envelope(0, "ok", {"lux": 2330.0})


def test_capacity_counts_only_pending_jobs(worker):
    manager, instrument, clock = worker
    ids = [submit_id(manager) for _ in range(32)]
    assert len(set(ids)) == 32
    assert manager.submit(CFG) == RESPONSES["full"]
    manager._tick()
    assert manager.result(ids[0])["code"] == 0
    assert manager.submit(CFG)["code"] == 0


def test_retention_never_expires_pending_or_running(worker):
    manager, instrument, clock = worker
    first, second = submit_id(manager), submit_id(manager)
    clock.return_value = 1000
    assert manager.result(first) == RESPONSES["pending"]

    def acquire(cfg, info):
        clock.return_value = 2000
        assert manager.result(first) == RESPONSES["running"]
        return {"lux": 1}

    instrument.acquire.side_effect = acquire
    manager._tick()
    clock.return_value = 2179.9
    assert manager.result(first)["code"] == 0
    clock.return_value = 2180
    assert manager.result(first) == RESPONSES["unknown"]
    assert manager.result(second) == RESPONSES["pending"]


def test_result_reads_cannot_mutate_cached_payload(worker):
    manager, instrument, clock = worker
    job_id = submit_id(manager)
    manager._tick()
    response = manager.result(job_id)
    response["data"]["lux"] = 99
    assert manager.result(job_id)["data"]["lux"] == 2330


def test_disconnect_fails_active_once_and_retains_pending(worker):
    manager, instrument, clock = worker
    first, second = submit_id(manager), submit_id(manager)
    instrument.acquire.side_effect = TransportError("unplugged")
    manager._tick()
    assert manager.result(first) == envelope(-2, "unplugged")
    assert manager.result(second) == RESPONSES["pending"]
    assert manager.submit(CFG) == RESPONSES["disconnected"]
    assert manager.status()["capabilities"] == {}
    assert manager._connect()
    instrument.acquire.side_effect = None
    manager._tick()
    assert manager.result(second)["code"] == 0
    assert manager.result(first) == envelope(-2, "unplugged")
    assert instrument.acquire.call_count == 2
    assert instrument.connect.call_count == 2


def test_configuration_error_does_not_replay_active_job(worker):
    manager, instrument, clock = worker
    first, second = submit_id(manager), submit_id(manager)
    instrument.acquire.side_effect = CommandError(
        "fieldOfView is unverified on C-800"
    )
    manager._tick()
    assert manager.result(first)["code"] == -2
    assert manager.status()["connected"]
    instrument.acquire.side_effect = None
    manager._tick()
    assert manager.result(second)["code"] == 0


def press(instrument, is_pressed):
    button = SKF_STATUS_BUTTON.NONE
    if is_pressed:
        button = SKF_STATUS_BUTTON.MEASURING
    instrument.poll.return_value = replace(CONTEXT.info, button=button)


def test_button_priority_and_one_outcome_per_press(worker):
    manager, instrument, clock = worker
    job_id = submit_id(manager)
    press(instrument, True)
    manager._tick()
    assert instrument.acquire.call_args.args[0] is None
    assert manager.result(job_id) == RESPONSES["pending"]
    manager._tick()
    assert instrument.acquire.call_count == 1
    press(instrument, False)
    manager._tick()
    assert manager.result(job_id)["code"] == 0
    press(instrument, True)
    manager._tick()
    assert instrument.acquire.call_count == 3
    assert manager.button_result()["code"] == 0
    assert manager.button_result()["code"] == 0
    assert manager.button_result() == RESPONSES["buttonPending"]


def test_button_fifo_returns_buffered_error_before_running_state(worker):
    manager, instrument, clock = worker
    press(instrument, True)
    instrument.acquire.side_effect = CommandError("flash rejected")
    manager._tick()
    press(instrument, False)
    manager._tick()
    press(instrument, True)

    def acquire(cfg, info):
        assert manager.button_result() == envelope(-2, "flash rejected")
        assert manager.button_result() == RESPONSES["buttonRunning"]
        return {"lux": 20}

    instrument.acquire.side_effect = acquire
    manager._tick()
    assert manager.button_result() == envelope(0, "ok", {"lux": 20})
    assert manager.button_result() == RESPONSES["buttonPending"]


def test_expired_button_outcomes_do_not_drop_fresh_ones(worker):
    manager, instrument, clock = worker
    press(instrument, True)
    manager._tick()
    press(instrument, False)
    manager._tick()
    clock.return_value = 279
    press(instrument, True)
    manager._tick()
    clock.return_value = 280
    assert manager.button_result()["code"] == 0
    assert manager.button_result() == RESPONSES["buttonPending"]


def test_shutdown_fails_pending_and_rejects_submissions(worker):
    manager, instrument, clock = worker
    job_id = submit_id(manager)
    manager.stop()
    manager.stop()
    assert manager.result(job_id) == envelope(-2, "service shutting down")
    assert manager.submit(CFG) == RESPONSES["disconnected"]


def test_shutdown_during_poll_does_not_start_a_button_acquisition(worker):
    manager, instrument, clock = worker
    pressed = replace(CONTEXT.info, button=SKF_STATUS_BUTTON.MEASURING)

    def poll():
        manager.stop()
        return pressed

    instrument.poll.side_effect = poll
    manager._tick()
    instrument.acquire.assert_not_called()
    assert manager.button_result() == RESPONSES["buttonPending"]


def test_cleanup_failure_is_visible_without_replacing_acquisition_error(worker):
    manager, instrument, clock = worker
    job_id = submit_id(manager)
    instrument.acquire.side_effect = TransportError("unplugged")
    instrument.close.side_effect = RuntimeError("cleanup failure")
    manager._tick()
    assert manager.result(job_id) == envelope(-2, "unplugged")
    assert (
        manager.status()["lastError"]
        == "Device cleanup failed: cleanup failure"
    )


def test_worker_owns_all_usb_operations_and_shutdown_joins():
    owner_ids = []
    has_connected = threading.Event()
    has_started = threading.Event()
    can_finish = threading.Event()
    instrument = MagicMock()

    def connect():
        owner_ids.append(threading.get_ident())
        return {"model": "C-800", "firmware": 13, "capabilities": {}}

    def poll():
        owner_ids.append(threading.get_ident())
        has_connected.set()
        return CONTEXT.info

    def acquire(cfg, info):
        owner_ids.append(threading.get_ident())
        has_started.set()
        assert can_finish.wait(2)
        return {"lux": 10}

    instrument.connect.side_effect = connect
    instrument.poll.side_effect = poll
    instrument.acquire.side_effect = acquire
    instrument.close.side_effect = lambda: owner_ids.append(
        threading.get_ident()
    )
    manager = DeviceManager(lambda: instrument)
    manager.start()
    manager.start()
    try:
        assert has_connected.wait(2)
        job_id = submit_id(manager)
        assert has_started.wait(2)
        pending_id = submit_id(manager)
        assert manager.result(job_id) == RESPONSES["running"]
    finally:
        can_finish.set()
        manager.stop()
    assert manager.result(job_id)["code"] == 0
    assert manager.result(pending_id)["code"] == -2
    assert len(set(owner_ids)) == 1
    assert owner_ids[0] != threading.get_ident()
    assert not manager.status()["workerAlive"]
    instrument.connect.assert_called_once()
    instrument.close.assert_called_once()


def test_unexpected_worker_failure_publishes_active_and_pending_errors():
    instrument = MagicMock()
    instrument.connect.return_value = {}
    instrument.poll.return_value = CONTEXT.info
    manager = DeviceManager(lambda: instrument)
    assert manager._connect()
    first, second = submit_id(manager), submit_id(manager)
    instrument.acquire.side_effect = RuntimeError("bug")
    manager._run()
    assert manager.status()["state"] == "failed"
    assert not manager.status()["connected"]
    assert manager.result(first) == envelope(-2, "device worker failed")
    assert manager.result(second) == envelope(-2, "device worker failed")
    manager.stop()
    assert manager.status()["state"] == "failed"


def test_failed_connect_releases_partial_session():
    instrument = MagicMock()
    instrument.connect.side_effect = CommandError("unqualified")
    manager = DeviceManager(lambda: instrument)
    assert not manager._connect()
    assert not manager.status()["connected"]
    assert manager.submit(CFG) == RESPONSES["disconnected"]
    instrument.close.assert_called_once()
