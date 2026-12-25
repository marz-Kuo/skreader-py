"""Deterministic queue, recovery, retention and worker ownership checks."""

import math
import threading
from collections import deque
from dataclasses import replace
from unittest.mock import MagicMock, patch

import pytest
from tests.device_testing import DEVICE_INFO, captured_result

from skreader import Device
from skreader.const import SKF_STATUS_BUTTON, SKF_STATUS_DEVICE, SKF_STATUS_RING
from skreader.device import (
    CommandError,
    DeviceNotFoundError,
    MeasConfig,
    TransportError,
)
from skreader.measurement import MeasurementResult
from skreader.service.manager import (
    DeviceManager,
    JobState,
    Outcome,
    QueueFullError,
)

CFG = MeasConfig()


@pytest.fixture
def worker(monkeypatch):
    clock = MagicMock(return_value=100.0)
    monkeypatch.setattr("skreader.service.manager.time.time", clock)
    instrument = MagicMock(spec=Device)
    instrument.model_name = "C-800"
    instrument.fw_version = 13
    instrument.cmd_get_device_info.return_value = DEVICE_INFO
    instrument.acquire.return_value = reading(2330.0)
    with patch("skreader.service.manager.Device", return_value=instrument):
        manager = DeviceManager()
        assert manager._connect()
        try:
            yield manager, instrument, clock
        finally:
            manager.stop()
            manager._disconnect()


def reading(lux):
    meas = captured_result()
    meas.Illuminance.Lux = lux
    return meas, DEVICE_INFO


def run_worker(manager, steps=()):
    pending = deque(steps)
    errors = []

    def advance(timeout):
        try:
            if pending:
                pending.popleft()()
        except Exception as exc:
            errors.append(exc)
        if errors or not pending:
            manager._stop.set()

    with patch.object(manager._stop, "wait", side_effect=advance):
        manager._run()
    if errors:
        raise errors[0]
    assert not pending


def test_status_tracks_device_polls(instrument):
    manager = DeviceManager()
    with patch("skreader.service.manager.Device", return_value=instrument):
        assert manager._connect()
    assert manager.status() == {
        "connected": True,
        "model": "C-7000",
        "firmware": 27,
        "ring": None,
        "measuring": False,
        "last_error": None,
    }

    def check_busy():
        assert manager.status()["ring"] == "LOW"
        assert manager.status()["measuring"]

    def check_idle():
        assert manager.status()["ring"] == "CAL"
        assert not manager.status()["measuring"]

    replies = [b"ST\x01\x08\x40", b"ST\0\0\x20", b"RT0"]
    with patch.object(
        instrument, "run_cmd_or_error", side_effect=replies
    ) as cmd:
        run_worker(manager, [check_busy, check_idle])
    assert [call.args[0] for call in cmd.call_args_list] == ["ST", "ST", "RT0"]
    assert instrument.ring is None
    assert not instrument.is_measuring


def test_pending_published_before_job_can_run(worker):
    manager, instrument, clock = worker
    job_id = manager.submit(CFG)
    assert manager.result(job_id) == Outcome(JobState.PENDING)

    def acquire(cfg, info):
        assert manager.result(job_id) == Outcome(JobState.RUNNING)
        return reading(2330.0)

    instrument.acquire.side_effect = acquire
    run_worker(manager)
    reply = manager.result(job_id)
    assert reply.state == JobState.SUCCEEDED
    assert reply.measurement.Illuminance.Lux == 2330.0
    instrument.acquire.assert_called_once_with(CFG, DEVICE_INFO)


def test_manager_retains_sdk_reading_with_final_status(worker):
    manager, instrument, clock = worker
    meas = captured_result()
    finished = replace(
        DEVICE_INFO,
        status=SKF_STATUS_DEVICE.IDLE_OUT_MEAS,
        ring=SKF_STATUS_RING.HIGH,
        button=SKF_STATUS_BUTTON.MEASURING,
    )
    instrument.acquire.return_value = meas, finished
    job_id = manager.submit(CFG)
    clock.return_value = 1234567890

    def check_connected():
        assert manager.status()["model"] == "C-800"
        assert manager.status()["firmware"] == 13

    run_worker(manager, [check_connected])
    outcome = manager.result(job_id)
    assert outcome.state == JobState.SUCCEEDED
    assert isinstance(outcome.measurement, MeasurementResult)
    assert outcome.measurement == meas
    assert outcome.info == finished
    assert outcome.model == "C-800"
    assert outcome.firmware == 13
    assert outcome.finished_at == 1234567890000


def test_manager_retains_raw_values_without_http_serialization(worker):
    manager, instrument, clock = worker
    instrument.acquire.return_value = reading(float("nan"))
    job_id = manager.submit(CFG)

    def check_connected():
        assert manager.status()["connected"]

    run_worker(manager, [check_connected])
    outcome = manager.result(job_id)
    assert outcome.state == JobState.SUCCEEDED
    assert math.isnan(outcome.measurement.Illuminance.Lux)


def test_capacity_counts_only_pending_jobs(worker):
    manager, instrument, clock = worker
    ids = [manager.submit(CFG) for _ in range(32)]
    assert len(set(ids)) == 32
    with pytest.raises(QueueFullError, match="measurement queue full"):
        manager.submit(CFG)

    def submit_after_completion():
        assert manager.result(ids[0]).state == JobState.SUCCEEDED
        assert manager.submit(CFG)

    run_worker(manager, [submit_after_completion])
    assert manager.result(ids[0]).state == JobState.SUCCEEDED


def test_retention_never_expires_pending_or_running(worker):
    manager, instrument, clock = worker
    first, second = manager.submit(CFG), manager.submit(CFG)
    clock.return_value = 1000
    assert manager.result(first) == Outcome(JobState.PENDING)

    def acquire(cfg, info):
        clock.return_value = 2000
        assert manager.result(first) == Outcome(JobState.RUNNING)
        return reading(1)

    instrument.acquire.side_effect = acquire

    def before_expiration():
        clock.return_value = 2179.9
        instrument.cmd_get_device_info.return_value = replace(
            DEVICE_INFO, status=SKF_STATUS_DEVICE.BUSY_MEASURING
        )

    def at_expiration():
        assert manager.result(first).state == JobState.SUCCEEDED
        assert manager.result(second) == Outcome(JobState.PENDING)
        clock.return_value = 2180

    run_worker(manager, [before_expiration, at_expiration, lambda: None])
    with pytest.raises(KeyError, match=first):
        manager.result(first)
    assert manager.result(second) == Outcome(JobState.PENDING)


def test_result_reads_cannot_mutate_cached_payload(worker):
    manager, instrument, clock = worker
    job_id = manager.submit(CFG)
    run_worker(manager)
    response = manager.result(job_id)
    response.measurement.Illuminance.Lux = 99
    assert manager.result(job_id).measurement.Illuminance.Lux == 2330


def test_configuration_error_does_not_replay_active_job(worker):
    manager, instrument, clock = worker
    first, second = manager.submit(CFG), manager.submit(CFG)
    instrument.acquire.side_effect = CommandError("Device is not ready")

    def clear_error():
        assert manager.result(first).state == JobState.FAILED
        assert manager.status()["connected"]
        instrument.acquire.side_effect = None

    run_worker(manager, [clear_error, lambda: None])
    assert manager.result(second).state == JobState.SUCCEEDED
    assert instrument.acquire.call_count == 2


@pytest.mark.parametrize("failure_stage", ["poll", "acquire"])
@pytest.mark.parametrize("failure", [TransportError, TimeoutError])
def test_run_reconnects_and_processes_pending_jobs(
    worker, failure_stage, failure
):
    manager, instrument, clock = worker
    first, second = manager.submit(CFG), manager.submit(CFG)
    if failure_stage == "poll":
        instrument.cmd_get_device_info.side_effect = failure("unplugged")
    else:
        instrument.acquire.side_effect = failure("unplugged")
    replacement = MagicMock(spec=Device)
    replacement.model_name = "C-7000"
    replacement.fw_version = 26
    replacement.ring = SKF_STATUS_RING.LOW
    replacement.cmd_get_device_info.return_value = DEVICE_INFO

    replacement.acquire.return_value = reading(10)

    def check_disconnected():
        assert manager.result(second) == Outcome(JobState.PENDING)
        with pytest.raises(DeviceNotFoundError, match="device not connected"):
            manager.submit(CFG)
        assert manager.status()["model"] is None
        assert manager.status()["firmware"] is None
        assert manager.status()["ring"] is None
        assert not manager.status()["measuring"]

    def check_reconnected():
        assert manager.status()["model"] == "C-7000"
        assert manager.status()["firmware"] == 26
        assert manager.status()["ring"] == "LOW"

    steps = [check_disconnected, check_reconnected]
    if failure_stage == "poll":
        steps.append(lambda: None)
    with patch(
        "skreader.service.manager.Device", return_value=replacement
    ) as open_device:
        run_worker(manager, steps)
    open_device.assert_called_once_with()
    assert manager.result(second).state == JobState.SUCCEEDED
    assert manager.result(second).measurement.Illuminance.Lux == 10
    if failure_stage == "poll":
        assert manager.result(first).state == JobState.SUCCEEDED
        assert replacement.acquire.call_count == 2
        instrument.acquire.assert_not_called()
    else:
        assert manager.result(first) == Outcome(
            JobState.FAILED, error="unplugged", finished_at=100_000
        )
        replacement.acquire.assert_called_once_with(CFG, DEVICE_INFO)
        instrument.acquire.assert_called_once_with(CFG, DEVICE_INFO)
    instrument.close.assert_called_once()
    replacement.close.assert_called_once()


def test_missing_instrument_before_poll_reconnects_with_pending_jobs(worker):
    manager, instrument, clock = worker
    job_id = manager.submit(CFG)
    manager._disconnect()
    connect = manager._connect

    def check_missing():
        assert manager.result(job_id) == Outcome(JobState.PENDING)
        assert not manager.status()["connected"]
        assert manager.status()["last_error"] == "device not connected"
        instrument.cmd_get_device_info.assert_not_called()
        open_device.side_effect = connect

    def check_reconnected():
        assert manager.status()["connected"]
        assert manager.result(job_id).state == JobState.SUCCEEDED

    with patch.object(manager, "_connect", return_value=True) as open_device:
        run_worker(manager, [check_missing, check_reconnected])
    assert open_device.call_count == 2
    instrument.acquire.assert_called_once_with(CFG, DEVICE_INFO)


@pytest.mark.parametrize("is_button", [False, True])
def test_missing_instrument_before_acquisition_reconnects(worker, is_button):
    manager, instrument, clock = worker
    first, second = manager.submit(CFG), manager.submit(CFG)
    info = DEVICE_INFO
    if is_button:
        info = replace(info, button=SKF_STATUS_BUTTON.MEASURING)

    def disconnect_during_poll():
        manager._disconnect()
        return info

    instrument.cmd_get_device_info.side_effect = disconnect_during_poll

    def check_disconnected():
        failed = Outcome(
            JobState.FAILED,
            error="device not connected",
            finished_at=100_000,
        )
        if is_button:
            assert manager.button_result() == failed
            assert manager.result(first) == Outcome(JobState.PENDING)
        else:
            assert manager.result(first) == failed
        assert manager.result(second) == Outcome(JobState.PENDING)
        assert not manager.status()["connected"]
        instrument.acquire.assert_not_called()
        instrument.cmd_get_device_info.side_effect = None

    def check_reconnected():
        assert manager.status()["connected"]
        assert manager.result(first).state != JobState.PENDING

    steps = [check_disconnected, check_reconnected]
    if is_button:
        steps.append(lambda: None)
    run_worker(manager, steps)
    assert manager.result(second).state == JobState.SUCCEEDED


def test_run_retries_connection_until_device_is_available():
    manager = DeviceManager()
    instrument = MagicMock(spec=Device)
    instrument.model_name = "C-800"
    instrument.fw_version = 13

    def poll():
        assert manager.status()["connected"]
        manager._stop.set()
        return DEVICE_INFO

    instrument.cmd_get_device_info.side_effect = poll
    attempts = [
        DeviceNotFoundError("not found"),
        TimeoutError("timeout"),
        instrument,
    ]
    with patch(
        "skreader.service.manager.Device", side_effect=attempts
    ) as open_device:
        with patch.object(
            manager._stop, "wait", side_effect=[False] * 3
        ) as wait:
            manager._run()
    assert open_device.call_count == 3
    assert [args.args for args in wait.call_args_list] == [(1,), (1,), (0.1,)]
    instrument.cmd_get_device_info.assert_called_once_with()
    instrument.close.assert_called_once()
    assert not manager.status()["connected"]


def press(instrument, is_pressed):
    button = SKF_STATUS_BUTTON.NONE
    if is_pressed:
        button = SKF_STATUS_BUTTON.MEASURING
    instrument.cmd_get_device_info.return_value = replace(
        DEVICE_INFO, button=button
    )


def test_button_priority_and_one_outcome_per_press(worker):
    manager, instrument, clock = worker
    job_id = manager.submit(CFG)
    press(instrument, True)

    def check_button_priority():
        assert instrument.acquire.call_args.args[0] is None
        assert manager.result(job_id) == Outcome(JobState.PENDING)

    def release_button():
        assert instrument.acquire.call_count == 1
        press(instrument, False)

    def press_again():
        assert manager.result(job_id).state == JobState.SUCCEEDED
        press(instrument, True)

    run_worker(
        manager,
        [check_button_priority, release_button, press_again, lambda: None],
    )
    assert instrument.acquire.call_count == 3
    assert manager.button_result().state == JobState.SUCCEEDED
    assert manager.button_result().state == JobState.SUCCEEDED
    assert manager.button_result() == Outcome(JobState.PENDING)


def test_button_fifo_returns_buffered_error_before_running_state(worker):
    manager, instrument, clock = worker
    press(instrument, True)
    instrument.acquire.side_effect = CommandError("flash rejected")

    def acquire(cfg, info):
        assert manager.button_result() == Outcome(
            JobState.FAILED, error="flash rejected", finished_at=100_000
        )
        assert manager.button_result() == Outcome(JobState.RUNNING)
        return reading(20)

    def press_again():
        press(instrument, True)
        instrument.acquire.side_effect = acquire

    run_worker(
        manager,
        [lambda: press(instrument, False), press_again, lambda: None],
    )
    reply = manager.button_result()
    assert reply.state == JobState.SUCCEEDED
    assert reply.measurement.Illuminance.Lux == 20
    assert manager.button_result() == Outcome(JobState.PENDING)


def test_expired_button_outcomes_do_not_drop_fresh_ones(worker):
    manager, instrument, clock = worker
    press(instrument, True)

    def press_again():
        clock.return_value = 279
        press(instrument, True)

    def expire_first():
        clock.return_value = 280

    run_worker(
        manager,
        [
            lambda: press(instrument, False),
            press_again,
            expire_first,
            lambda: None,
        ],
    )
    assert manager.button_result().state == JobState.SUCCEEDED
    assert manager.button_result() == Outcome(JobState.PENDING)


def test_stopped_worker_disconnects_without_polling(worker):
    manager, instrument, clock = worker
    manager.stop()
    manager.stop()
    manager._run()
    instrument.cmd_get_device_info.assert_not_called()
    instrument.close.assert_called_once()
    with pytest.raises(DeviceNotFoundError, match="device not connected"):
        manager.submit(CFG)


def test_shutdown_during_poll_finishes_acquisition_before_disconnect(worker):
    manager, instrument, clock = worker
    pressed = replace(DEVICE_INFO, button=SKF_STATUS_BUTTON.MEASURING)

    def poll():
        manager._stop.set()
        return pressed

    instrument.cmd_get_device_info.side_effect = poll
    manager._run()
    instrument.cmd_get_device_info.assert_called_once()
    instrument.acquire.assert_called_once_with(None, pressed)
    assert manager.button_result().state == JobState.SUCCEEDED
    instrument.close.assert_called_once()


def test_cleanup_failure_is_visible_without_replacing_acquisition_error(worker):
    manager, instrument, clock = worker
    job_id = manager.submit(CFG)
    instrument.acquire.side_effect = TransportError("unplugged")
    instrument.close.side_effect = RuntimeError("cleanup failure")
    run_worker(manager)
    assert manager.result(job_id) == Outcome(
        JobState.FAILED, error="unplugged", finished_at=100_000
    )
    assert (
        manager.status()["last_error"]
        == "Device cleanup failed: cleanup failure"
    )


def test_worker_owns_all_usb_operations_and_shutdown_joins():
    owner_ids = []
    has_connected = threading.Event()
    has_started = threading.Event()
    can_finish = threading.Event()
    instrument = MagicMock(spec=Device)
    instrument.model_name = "C-800"
    instrument.fw_version = 13

    def create_instrument():
        owner_ids.append(threading.get_ident())
        return instrument

    def poll():
        owner_ids.append(threading.get_ident())
        has_connected.set()
        return DEVICE_INFO

    def acquire(cfg, info):
        owner_ids.append(threading.get_ident())
        has_started.set()
        assert can_finish.wait(2)
        return reading(10)

    instrument.cmd_get_device_info.side_effect = poll
    instrument.acquire.side_effect = acquire
    instrument.close.side_effect = lambda: owner_ids.append(
        threading.get_ident()
    )
    with patch(
        "skreader.service.manager.Device", side_effect=create_instrument
    ) as open_device:
        manager = DeviceManager()
        open_device.assert_not_called()
        manager.start()
        manager.start()
        try:
            assert has_connected.wait(2)
            job_id = manager.submit(CFG)
            assert has_started.wait(2)
            manager.submit(CFG)
            assert manager.result(job_id) == Outcome(JobState.RUNNING)
        finally:
            can_finish.set()
            manager.stop()
    assert manager.result(job_id).state == JobState.SUCCEEDED
    assert len(set(owner_ids)) == 1
    assert owner_ids[0] != threading.get_ident()
    assert not manager.status()["connected"]
    open_device.assert_called_once_with()
    instrument.acquire.assert_called_once_with(CFG, DEVICE_INFO)
    instrument.close.assert_called_once()


def test_unexpected_worker_failure_publishes_active_and_pending_errors(worker):
    manager, instrument, clock = worker
    first, second = manager.submit(CFG), manager.submit(CFG)
    instrument.acquire.side_effect = RuntimeError("bug")
    manager._run()
    assert manager.status()["last_error"] == "device worker failed"
    assert not manager.status()["connected"]
    assert manager.result(first) == Outcome(
        JobState.FAILED, error="device worker failed", finished_at=100_000
    )
    assert manager.result(second) == Outcome(
        JobState.FAILED, error="device worker failed", finished_at=100_000
    )
    manager.stop()
    assert manager.status()["last_error"] == "device worker failed"


def test_failed_construction_leaves_manager_disconnected():
    with patch(
        "skreader.service.manager.Device",
        side_effect=CommandError("unqualified"),
    ) as open_device:
        manager = DeviceManager()
        assert not manager._connect()
    assert not manager.status()["connected"]
    with pytest.raises(DeviceNotFoundError, match="device not connected"):
        manager.submit(CFG)
    open_device.assert_called_once_with()


def test_thread_start_failure_keeps_original_error_and_reports_failure(
    monkeypatch,
):
    def fail_start(thread):
        raise RuntimeError("cannot start thread")

    monkeypatch.setattr("threading.Thread.start", fail_start)
    manager = DeviceManager()
    with pytest.raises(RuntimeError, match="cannot start thread"):
        manager.start()
    manager.stop()
    assert manager.status()["last_error"] == "device worker failed to start"
    assert not manager.status()["connected"]
