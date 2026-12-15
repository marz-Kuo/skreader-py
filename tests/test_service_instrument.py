"""Worker session obeys the qualified ambient acquisition sequence."""

from unittest.mock import MagicMock, patch

import pytest
from tests.test_service_codec import CONTEXT, captured_result

from skreader.const import SKF_STATUS_DEVICE, SKF_STATUS_RING
from skreader.device import CommandError, MeasConfig
from skreader.service.codec import RequestConfig
from skreader.service.instrument import Instrument


@pytest.fixture
def session():
    instrument = Instrument()
    instrument.device = MagicMock()
    instrument.device.model_name = "C-800"
    instrument.device.fw_version = 13
    instrument.device.cmd_read_setting.return_value = 0
    instrument.device.meas_config = MeasConfig()
    instrument.device.cmd_get_device_info.return_value = CONTEXT.info
    instrument.device.cmd_get_measuring_result.return_value = captured_result()
    return instrument


def test_api_acquisition_configures_then_starts_and_reads(session):
    with patch("skreader.controller.time.sleep"):
        payload = session.acquire(RequestConfig(0, 0, 0, 9), CONTEXT.info)
    assert payload["firmware"] == "13"
    assert session.device.meas_config.shutter_speed is None
    calls = [call[0] for call in session.device.mock_calls]
    assert calls == [
        "cmd_set_measurement_configuration",
        "cmd_start_measuring",
        "cmd_get_device_info",
        "cmd_get_measuring_result",
    ]


def test_button_acquisition_preserves_configuration(session):
    cfg = session.device.meas_config
    with patch("skreader.controller.time.sleep"):
        session.acquire(None, CONTEXT.info)
    assert session.device.meas_config is cfg
    session.device.cmd_read_setting.assert_called_once_with("MM")
    session.device.cmd_set_measurement_configuration.assert_not_called()
    session.device.cmd_start_measuring.assert_called_once()


def test_button_already_measuring_does_not_restart(session):
    with patch("skreader.controller.time.sleep"):
        session.acquire(None, copy_info(SKF_STATUS_DEVICE.BUSY_MEASURING))
    session.device.cmd_start_measuring.assert_not_called()
    session.device.cmd_get_measuring_result.assert_called_once()


def copy_info(status):
    from dataclasses import replace

    return replace(CONTEXT.info, status=status)


@pytest.mark.parametrize("mode", [1, 2])
def test_flash_request_never_configures_or_starts(session, mode):
    with pytest.raises(CommandError, match="ambient"):
        session.acquire(RequestConfig(mode, 0, 0, 1), CONTEXT.info)
    session.device.cmd_set_measurement_configuration.assert_not_called()
    session.device.cmd_start_measuring.assert_not_called()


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
    session.device.cmd_start_measuring.assert_not_called()
    session.device.cmd_get_measuring_result.assert_not_called()


def test_button_flash_configuration_never_starts(session):
    session.device.cmd_read_setting.return_value = 1
    with pytest.raises(CommandError, match="ambient"):
        session.acquire(None, CONTEXT.info)
    session.device.cmd_start_measuring.assert_not_called()


def test_high_ring_rejected_without_settings_changes(session):
    from dataclasses import replace

    info = replace(CONTEXT.info, ring=SKF_STATUS_RING.HIGH)
    with pytest.raises(CommandError, match="LOW"):
        session.acquire(None, info)
    assert session.device.mock_calls == []


def test_configuration_failure_prevents_start_and_read(session):
    session.device.cmd_set_measurement_configuration.side_effect = CommandError(
        "configuration failed"
    )
    with pytest.raises(CommandError, match="configuration failed"):
        session.acquire(RequestConfig(0, 0, 0, 0), CONTEXT.info)
    session.device.cmd_start_measuring.assert_not_called()
    session.device.cmd_get_measuring_result.assert_not_called()


def test_status_failure_cannot_read_stale_result(session):
    session.device.cmd_get_device_info.side_effect = CommandError(
        "status failed"
    )
    with patch("skreader.controller.time.sleep"):
        with pytest.raises(CommandError, match="status failed"):
            session.acquire(None, CONTEXT.info)
    session.device.cmd_get_measuring_result.assert_not_called()


def test_session_rejects_unqualified_model_before_remote_commands():
    instrument = Instrument()
    with patch("skreader.service.instrument.Device") as device_cls:
        device_cls.return_value.model_name = "C-800-U"
        device_cls.return_value.fw_version = 13
        with pytest.raises(CommandError, match="Unqualified"):
            instrument.connect()
        instrument.close()
    device_cls.return_value.cmd_start_measuring.assert_not_called()
    device_cls.return_value.release.assert_called_once()
