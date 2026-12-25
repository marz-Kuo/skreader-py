"""Persistent SDK sessions follow model-specific configuration rules."""

from dataclasses import replace
from unittest.mock import MagicMock, patch

import pytest
from tests.device_testing import DEVICE_INFO

from skreader.const import (
    SKF_MEASURING_MODE,
    SKF_STATUS_DEVICE,
    SKF_STATUS_RING,
)
from skreader.device import CommandError, MeasConfig, TransportError
from skreader.measurement import MeasurementResult
from skreader.testdata import ret_ok


@pytest.fixture
def session(mock_device):
    mock_device.model_name = "C-800"
    mock_device.fw_version = 13
    mock_device.cmd_read_setting.return_value = 0
    mock_device.cmd_get_device_info.return_value = DEVICE_INFO
    mock_device.cmd_get_measuring_result.return_value = MeasurementResult(
        ret_ok
    )
    return mock_device


@pytest.mark.parametrize("cfg", [None, MeasConfig()])
def test_acquisition_status(instrument, cfg):
    instrument.model_name = "C-800"

    replies = [b"RM0", b"ST\x01\x08\x40", b"ST\x08\0\x60"]
    states = []

    def record_state(delay):
        states.append(instrument.is_measuring)

    with (
        patch.object(instrument, "run_cmd_or_error", side_effect=replies),
        patch.object(instrument, "cmd_get_measuring_result"),
        patch("skreader.device.time.sleep", side_effect=record_state),
    ):
        instrument.acquire(cfg, DEVICE_INFO)
    assert states == [False, True]
    assert instrument.ring == SKF_STATUS_RING.HIGH
    assert not instrument.is_measuring


@pytest.mark.parametrize("model", ["C-7000", "C-800"])
def test_configured_acquisition_starts_and_reads(session, model):
    session.model_name = model
    commands = MagicMock()
    commands.attach_mock(
        session.cmd_set_measurement_configuration,
        "cmd_set_measurement_configuration",
    )
    commands.attach_mock(session.cmd_start_measuring, "cmd_start_measuring")
    commands.attach_mock(session.cmd_get_device_info, "cmd_get_device_info")
    commands.attach_mock(
        session.cmd_get_measuring_result, "cmd_get_measuring_result"
    )
    cfg = MeasConfig()
    with patch("skreader.device.time.sleep"):
        meas, finished = session.acquire(cfg, DEVICE_INFO)
    assert meas is session.cmd_get_measuring_result.return_value
    assert finished is DEVICE_INFO
    calls = [call[0] for call in commands.mock_calls]
    expected = [
        "cmd_start_measuring",
        "cmd_get_device_info",
        "cmd_get_measuring_result",
    ]
    if model == "C-7000":
        session.cmd_set_measurement_configuration.assert_called_once_with(cfg)
        expected.insert(0, "cmd_set_measurement_configuration")
    else:
        session.cmd_set_measurement_configuration.assert_not_called()
    assert calls == expected


@pytest.mark.parametrize("model", ["C-7000", "C-800"])
def test_button_acquisition_preserves_configuration(session, model):
    session.model_name = model
    with patch("skreader.device.time.sleep"):
        session.acquire(None, DEVICE_INFO)
    session.cmd_read_setting.assert_not_called()
    session.cmd_set_measurement_configuration.assert_not_called()
    session.cmd_start_measuring.assert_called_once()


@pytest.mark.parametrize("model", ["C-7000", "C-800"])
def test_button_already_measuring_does_not_restart(session, model):
    session.model_name = model
    with patch("skreader.device.time.sleep"):
        session.acquire(None, copy_info(SKF_STATUS_DEVICE.BUSY_MEASURING))
    session.cmd_start_measuring.assert_not_called()
    session.cmd_read_setting.assert_not_called()
    session.cmd_set_measurement_configuration.assert_not_called()
    session.cmd_get_measuring_result.assert_called_once()


def test_repeated_acquisitions_keep_session_open(session):
    usb_device = session.device
    with patch("skreader.device.time.sleep"):
        session.acquire(MeasConfig())
        session.acquire(MeasConfig())
    assert session.device is usb_device
    assert session.cmd_start_measuring.call_count == 2
    session.close.assert_not_called()


def test_acquisition_returns_final_status_after_busy_poll(session):
    finished = copy_info(SKF_STATUS_DEVICE.IDLE_OUT_MEAS)
    session.cmd_get_device_info.side_effect = [
        copy_info(SKF_STATUS_DEVICE.BUSY_MEASURING),
        finished,
    ]
    with patch("skreader.device.time.sleep"):
        _, info = session.acquire(MeasConfig(), DEVICE_INFO)
    assert info is finished
    assert session.cmd_get_device_info.call_count == 2


def test_acquisitions_use_independent_deadlines(session):
    with (
        patch("skreader.device.time.monotonic", side_effect=[10, 10, 50, 50]),
        patch("skreader.device.time.sleep"),
    ):
        _, first_info = session.acquire(MeasConfig(), DEVICE_INFO)
        _, second_info = session.acquire(MeasConfig(), DEVICE_INFO)
    assert first_info is DEVICE_INFO
    assert second_info is DEVICE_INFO


@pytest.mark.parametrize("ticks", [[10, 41], [10, 10, 41]])
def test_acquisition_timeout_never_reads_stale_result(session, ticks):
    session.cmd_get_device_info.return_value = copy_info(
        SKF_STATUS_DEVICE.BUSY_MEASURING
    )
    with (
        patch("skreader.device.time.monotonic", side_effect=ticks),
        patch("skreader.device.time.sleep"),
    ):
        with pytest.raises(TimeoutError):
            session.acquire(MeasConfig(), DEVICE_INFO)
    session.cmd_get_measuring_result.assert_not_called()


def test_transport_error_propagates_to_session_owner(session):
    failure = TransportError("disconnected")
    session.cmd_start_measuring.side_effect = failure
    with pytest.raises(TransportError) as caught:
        session.acquire(MeasConfig(), DEVICE_INFO)
    assert caught.value is failure
    session.cmd_get_measuring_result.assert_not_called()


def copy_info(status):
    return replace(DEVICE_INFO, status=status)


@pytest.mark.parametrize("mode", [1, 2])
def test_c7000_flash_config_is_forwarded_to_configuration(session, mode):
    session.model_name = "C-7000"
    cfg = MeasConfig(measuring_mode=SKF_MEASURING_MODE(mode))
    with patch("skreader.device.time.sleep"):
        session.acquire(cfg, DEVICE_INFO)
    session.cmd_set_measurement_configuration.assert_called_once_with(cfg)
    session.cmd_start_measuring.assert_called_once()
    session.cmd_get_measuring_result.assert_called_once()


@pytest.mark.parametrize(
    "status",
    [
        SKF_STATUS_DEVICE.ERROR_HW,
        SKF_STATUS_DEVICE.BUSY_FLASH_STANDBY,
        SKF_STATUS_DEVICE.BUSY_DARK_CALIBRATION,
    ],
)
def test_invalid_button_status_never_reads_result(session, status):
    with pytest.raises(CommandError):
        session.acquire(None, copy_info(status))
    session.cmd_start_measuring.assert_not_called()
    session.cmd_get_measuring_result.assert_not_called()


def test_high_ring_rejected_without_settings_changes(session):
    info = replace(DEVICE_INFO, ring=SKF_STATUS_RING.HIGH)
    with pytest.raises(CommandError, match="LOW"):
        session.acquire(None, info)
    session.cmd_read_setting.assert_not_called()
    session.cmd_set_measurement_configuration.assert_not_called()
    session.cmd_start_measuring.assert_not_called()
    session.cmd_get_measuring_result.assert_not_called()


def test_c7000_configuration_failure_prevents_start_and_read(session):
    session.model_name = "C-7000"
    session.cmd_set_measurement_configuration.side_effect = CommandError(
        "configuration failed"
    )
    with pytest.raises(CommandError, match="configuration failed"):
        session.acquire(MeasConfig(), DEVICE_INFO)
    session.cmd_start_measuring.assert_not_called()
    session.cmd_get_measuring_result.assert_not_called()


def test_status_failure_cannot_read_stale_result(session):
    session.cmd_get_device_info.side_effect = CommandError("status failed")
    with patch("skreader.device.time.sleep"):
        with pytest.raises(CommandError, match="status failed"):
            session.acquire(None, DEVICE_INFO)
    session.cmd_get_measuring_result.assert_not_called()
