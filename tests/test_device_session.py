"""Device owns remote mode and USB resources for SDK and service callers."""

from unittest.mock import patch

import pytest
import usb.core
from tests.device_testing import session_replies

from skreader import Device
from skreader.device import CommandError, MeasConfig, TransportError


@pytest.mark.parametrize(
    "model, firmware",
    [
        ("C-7000", 25),
        ("C-7000", 26),
        ("C-7000", 27),
        ("C-800", 12),
        ("C-800", 13),
    ],
)
def test_context_opens_and_closes_remote_session(
    mock_usb_device, model, firmware
):
    mock_usb_device["read"].side_effect = session_replies(model, firmware) + [
        b"\x060",
        b"RT0",
    ]
    with Device() as instrument:
        assert instrument.model_name == model
        assert instrument.fw_version == firmware
        assert instrument.is_connected
    assert [
        call.args[1] for call in mock_usb_device["write"].call_args_list
    ] == [
        "MN",
        "FV",
        "RT1",
        "RT0",
    ]
    mock_usb_device["dispose"].assert_called_once()
    assert not instrument.is_connected
    assert instrument.model_name == ""
    assert instrument.fw_version == 0


def test_close_is_idempotent_and_closed_device_rejects_work(mock_usb_device):
    mock_usb_device["read"].side_effect = session_replies() + [b"\x060", b"RT0"]
    instrument = Device()
    instrument.close()
    instrument.close()
    mock_usb_device["dispose"].assert_called_once()
    for operation in (instrument.cmd_get_device_info, instrument.acquire):
        with pytest.raises(TransportError, match="closed"):
            operation()
    with pytest.raises(TransportError, match="closed"):
        instrument.acquire(MeasConfig())


def test_remote_mode_failure_disposes_partial_session(mock_usb_device, caplog):
    mock_usb_device["read"].side_effect = session_replies()[:4]
    with (
        patch.object(
            Device,
            "cmd_set_remote_mode_on",
            side_effect=CommandError("remote failed"),
        ),
        patch.object(
            Device,
            "cmd_set_remote_mode_off",
            side_effect=CommandError("cleanup failed"),
        ),
    ):
        with pytest.raises(CommandError, match="remote failed"):
            Device()
    mock_usb_device["dispose"].assert_called_once()
    assert "cleanup failed" in caplog.text


def test_remote_off_failure_still_disposes_and_detaches(mock_usb_device):
    mock_usb_device["read"].side_effect = session_replies()
    instrument = Device()
    with patch.object(
        Device,
        "cmd_set_remote_mode_off",
        side_effect=CommandError("release failed"),
    ):
        with pytest.raises(CommandError, match="release failed"):
            instrument.close()
    instrument.close()
    mock_usb_device["dispose"].assert_called_once()
    assert not instrument.is_connected
    assert instrument.device is instrument.out_endpoint is None


def test_context_reports_cleanup_failure_without_body_error(mock_usb_device):
    mock_usb_device["read"].side_effect = session_replies()
    with patch.object(
        Device,
        "cmd_set_remote_mode_off",
        side_effect=CommandError("release failed"),
    ):
        with pytest.raises(CommandError, match="release failed"):
            with Device():
                pass
    mock_usb_device["dispose"].assert_called_once()


def test_transport_failure_disposes_without_remote_off_commands(
    mock_usb_device,
):
    mock_usb_device["read"].side_effect = session_replies()
    instrument = Device()
    mock_usb_device["write"].reset_mock()
    mock_usb_device["write"].side_effect = usb.core.USBError("unplugged")
    with pytest.raises(TransportError):
        with instrument:
            instrument.cmd_get_device_info()
    assert [
        call.args[1] for call in mock_usb_device["write"].call_args_list
    ] == ["ST"]
    mock_usb_device["dispose"].assert_called_once()


@pytest.mark.parametrize(
    "failure", [usb.core.USBError, usb.core.USBTimeoutError]
)
def test_transport_failure_enabling_remote_mode_does_not_retry_usb(
    mock_usb_device, failure
):
    mock_usb_device["read"].side_effect = session_replies()[:4] + [
        failure("unplugged")
    ]
    with pytest.raises(TransportError):
        Device()
    assert [
        call.args[1] for call in mock_usb_device["write"].call_args_list
    ] == ["MN", "FV", "RT1"]
    mock_usb_device["dispose"].assert_called_once()
