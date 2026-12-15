"""Transport deadlines and cleanup must survive actual PyUSB exceptions."""

from unittest.mock import MagicMock, patch

import pytest
import usb.core

from skreader import Sekonic, SekonicError
from skreader.const import SKF_MEASURING_MODE
from skreader.device import CommandError, Device, PayloadError, TransportError
from skreader.usbadapter import get_usb_device


def usb_replies() -> list[bytes]:
    return [b"\x060", b"MN@@@C-7000", b"\x060", b"FV@@@20,C36E,26,75DA"]


@pytest.fixture
def instrument() -> Device:
    with (
        patch("skreader.usbadapter.get_usb_device", return_value=MagicMock()),
        patch(
            "skreader.usbadapter.get_usb_out_endpoint", return_value=MagicMock()
        ),
        patch("skreader.usbadapter.usb_write"),
        patch("skreader.usbadapter.usb_read", side_effect=usb_replies()),
    ):
        return Device()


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


def test_transfer_timeouts_share_one_deadline(instrument: Device) -> None:
    instrument.deadline = 5.0
    with (
        patch("skreader.usbadapter.time.monotonic", side_effect=[1.0, 2.0, 4.0]),
        patch("skreader.usbadapter.usb_write") as write,
        patch(
            "skreader.usbadapter.usb_read", side_effect=[b"\x060", b"ST@@ "]
        ) as read,
    ):
        instrument.run_cmd_or_error("ST", "status")
        assert write.call_args.args[2] == 4000
        assert [call.kwargs["timeout"] for call in read.call_args_list] == [
            3000,
            1000,
        ]


def test_expired_deadline_prevents_usb_transfer(instrument: Device) -> None:
    instrument.deadline = 1.0
    with (
        patch("skreader.usbadapter.time.monotonic", return_value=2.0),
        patch("skreader.usbadapter.usb_write") as write,
    ):
        with pytest.raises(TimeoutError):
            instrument.run_cmd_or_error("ST", "status")
        write.assert_not_called()


def test_failed_initialization_disposes_usb() -> None:
    with (
        patch("skreader.usbadapter.get_usb_device", return_value=MagicMock()),
        patch(
            "skreader.usbadapter.get_usb_out_endpoint", return_value=MagicMock()
        ),
        patch("skreader.usbadapter.usb_write"),
        patch("skreader.usbadapter.usb_read", side_effect=[b"\x060", b"BAD"]),
        patch("skreader.usbadapter.dispose_resources") as dispose,
    ):
        with pytest.raises(PayloadError):
            Device()
        dispose.assert_called_once()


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


def test_multiple_instruments_require_selection() -> None:
    first = MagicMock(bus=1, address=2)
    second = MagicMock(bus=1, address=3)
    with patch("usb.core.find", return_value=[first, second]):
        with pytest.raises(usb.core.USBError, match="Multiple instruments"):
            get_usb_device(0x0A41, 0x7003)
        assert get_usb_device(0x0A41, 0x7003, (1, 3)) is second


def test_acquisition_failure_preserved_when_cleanup_fails(
    mock_device: MagicMock, caplog: pytest.LogCaptureFixture
) -> None:
    mock_device.cmd_start_measuring.side_effect = CommandError(
        "acquisition failed"
    )
    mock_device.cmd_set_remote_mode_off.side_effect = CommandError(
        "release failed"
    )
    sk = Sekonic()
    sk.device = mock_device
    with pytest.raises(SekonicError, match="acquisition failed"):
        sk.measure()
    mock_device.close.assert_called_once()
    assert sk.device is None
    assert "release failed" in caplog.text


def test_configuration_failure_prevents_acquisition(
    mock_device: MagicMock,
) -> None:
    mock_device.cmd_set_measurement_configuration.side_effect = CommandError(
        "config failed"
    )
    sk = Sekonic()
    sk.device = mock_device
    with pytest.raises(SekonicError, match="config failed"):
        sk.measure()
    mock_device.cmd_start_measuring.assert_not_called()
    mock_device.close.assert_called_once()


def test_config_readback_mismatch_invalidates_cache(instrument: Device) -> None:
    instrument.has_valid_config = True
    with (
        patch.object(instrument, "run_cmd_or_error", return_value=b"OK"),
        patch.object(instrument, "cmd_read_setting", return_value=1),
    ):
        with pytest.raises(CommandError, match="readback mismatch"):
            instrument.cmd_set_measurement_configuration()
        assert not instrument.has_valid_config


def test_ambient_configuration_does_not_write_shutter(
    instrument: Device,
) -> None:
    assert instrument.meas_config.measuring_mode == SKF_MEASURING_MODE.AMBIENT
    assert instrument.meas_config.shutter_speed is None
    with (
        patch.object(
            instrument, "run_cmd_or_error", return_value=b"OK"
        ) as command,
        patch.object(instrument, "cmd_read_setting", return_value=0),
    ):
        instrument.cmd_set_measurement_configuration()
        assert instrument.has_valid_config
        assert [call.args[0] for call in command.call_args_list] == [
            "AGw,0",
            "MMw,0",
            "AMw,0",
        ]
