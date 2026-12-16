"""Transport timeouts and cleanup must survive actual PyUSB exceptions."""

from unittest.mock import MagicMock, patch

import pytest
import usb.core

from skreader.device import (
    CommandError,
    Device,
    MeasConfig,
    PayloadError,
    TransportError,
)


@pytest.mark.parametrize("stage", [0, 1, 2])
@pytest.mark.parametrize(
    "failure", [usb.core.USBError, usb.core.USBTimeoutError]
)
def test_real_pyusb_exception_invalidates_handles(
    instrument: Device, stage: int, failure: type[usb.core.USBError]
) -> None:
    cause = failure("Disconnected")
    replies = [b"\x060", b"payload"]
    write_failure = None
    if stage == 0:
        write_failure = cause
    else:
        replies[stage - 1] = cause
    with (
        patch("skreader.usbadapter.usb_write", side_effect=write_failure),
        patch("skreader.usbadapter.usb_read", side_effect=replies),
        patch("skreader.usbadapter.dispose_resources") as dispose,
    ):
        with pytest.raises(TransportError) as caught:
            instrument.run_cmd_or_error("ST", "status")
        assert caught.value.__cause__ is cause
        assert not instrument.is_connected
        assert not instrument.found
        assert instrument.device is instrument.out_endpoint is None
        assert instrument.model_name == ""
        assert instrument.fw_version == 0
        dispose.assert_called_once()


def test_failed_initialization_disposes_usb(mock_usb_device):
    mock_usb_device["read"].side_effect = [b"\x060", b"BAD"]
    with pytest.raises(PayloadError):
        Device()
    mock_usb_device["dispose"].assert_called_once()


@pytest.mark.parametrize("model", ["C-800-U", "C-700", "UNKNOWN"])
def test_unsupported_model_disposes_usb_before_further_commands(
    mock_usb_device, model
):
    mock_usb_device["read"].side_effect = [
        b"\x060",
        b"MN@@@" + model.encode("ascii"),
    ]
    with pytest.raises(CommandError, match="Unsupported model"):
        Device()
    assert [
        call.args[1] for call in mock_usb_device["write"].call_args_list
    ] == ["MN"]
    mock_usb_device["dispose"].assert_called_once()


def test_context_preserves_original_error_and_logs_cleanup(
    instrument: Device, caplog: pytest.LogCaptureFixture
) -> None:
    with (
        patch.object(
            instrument,
            "cmd_set_remote_mode_off",
            side_effect=CommandError("release failed"),
        ),
        patch("skreader.usbadapter.dispose_resources") as dispose,
    ):
        with pytest.raises(ValueError, match="original"):
            with instrument:
                raise ValueError("original")
        dispose.assert_called_once()
        assert "release failed" in caplog.text
        assert instrument.device is None


def test_acquisition_failure_preserved_when_cleanup_fails(
    mock_device: MagicMock, caplog: pytest.LogCaptureFixture
) -> None:
    mock_device.cmd_start_measuring.side_effect = CommandError(
        "acquisition failed"
    )
    mock_device.close.side_effect = CommandError("release failed")
    with pytest.raises(CommandError, match="acquisition failed"):
        with mock_device:
            mock_device.acquire(MeasConfig())
    mock_device.close.assert_called_once()
    assert "release failed" in caplog.text


def test_config_readback_mismatch_raises(instrument: Device) -> None:
    with (
        patch.object(instrument, "run_cmd_or_error", return_value=b"OK"),
        patch.object(instrument, "cmd_read_setting", return_value=1),
    ):
        with pytest.raises(CommandError, match="readback mismatch"):
            instrument.cmd_set_measurement_configuration(MeasConfig())


def test_ambient_configuration_does_not_write_shutter(
    instrument: Device,
) -> None:
    with (
        patch.object(
            instrument, "run_cmd_or_error", return_value=b"OK"
        ) as command,
        patch.object(instrument, "cmd_read_setting", return_value=0),
    ):
        instrument.cmd_set_measurement_configuration(MeasConfig())
        assert [call.args[0] for call in command.call_args_list] == [
            "AGw,0",
            "MMw,0",
            "AMw,0",
        ]
