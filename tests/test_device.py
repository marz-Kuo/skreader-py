"""Device commands, status decoding and configuration readback."""

from unittest.mock import patch

import pytest

from skreader.const import (
    SKF_EXPOSURE_TIME,
    SKF_FIELD_OF_VIEW,
    SKF_MEASURING_MODE,
    SKF_REMOTE,
    SKF_SHUTTER_SPEED,
    SKF_STATUS_BUTTON,
    SKF_STATUS_DEVICE,
    SKF_STATUS_RING,
)
from skreader.device import (
    CommandError,
    Device,
    DeviceNotFoundError,
    MeasConfig,
    PayloadError,
    USBEndpointNotFoundError,
)


def test_missing_device(mock_usb_device):
    mock_usb_device["get_device"].return_value = None
    with pytest.raises(DeviceNotFoundError):
        Device()
    mock_usb_device["get_endpoint"].assert_not_called()


def test_missing_endpoint_disposes_usb(mock_usb_device):
    mock_usb_device["get_endpoint"].return_value = None
    with pytest.raises(USBEndpointNotFoundError):
        Device()
    mock_usb_device["dispose"].assert_called_once_with(
        mock_usb_device["device"]
    )


def test_string_representation(instrument):
    assert str(instrument) == "SEKONIC C-7000 FW v27"
    instrument.out_endpoint = None
    assert str(instrument) == "Not connected"


def test_command_reads_ack_before_payload(instrument, mock_usb_device):
    mock_usb_device["read"].side_effect = [b"\x060", b"payload"]
    mock_usb_device["write"].reset_mock()
    assert instrument.run_cmd_or_error("ST", "status") == b"payload"
    mock_usb_device["write"].assert_called_once_with(
        instrument.out_endpoint, "ST"
    )


@pytest.mark.parametrize("ack", [b"ERROR", b"", b"\x15", b"\x155"])
def test_bad_ack_does_not_read_payload(instrument, mock_usb_device, ack):
    mock_usb_device["read"].reset_mock()
    mock_usb_device["read"].side_effect = [ack, b"stale"]
    with pytest.raises(CommandError, match="status: invalid ACK"):
        instrument.run_cmd_or_error("ST", "status")
    mock_usb_device["read"].assert_called_once_with(instrument.device)


@pytest.mark.parametrize(
    "nak",
    [
        (b"\x151", "command error"),
        (b"\x152", "parameter error"),
        (b"\x153", "unsupported model"),
        (b"\x154", "unsupported command"),
    ],
)
def test_nak_reports_reason_without_reading_payload(
    instrument, mock_usb_device, nak
):
    reply, message = nak
    mock_usb_device["read"].reset_mock()
    mock_usb_device["read"].side_effect = [reply, b"stale"]
    with pytest.raises(CommandError) as caught:
        instrument.cmd_read_setting("MM")
    assert str(caught.value) == f"Read MM: NAK {reply.hex()} ({message})"
    mock_usb_device["read"].assert_called_once_with(instrument.device)


@pytest.mark.parametrize(
    "flags, status",
    [
        ((0, 0), SKF_STATUS_DEVICE.IDLE),
        ((0x19, 0x1D), SKF_STATUS_DEVICE.ERROR_HW),
        ((1, 0x1D), SKF_STATUS_DEVICE.BUSY_INITIALIZING),
        ((1, 0x1C), SKF_STATUS_DEVICE.BUSY_DARK_CALIBRATION),
        ((1, 0x18), SKF_STATUS_DEVICE.BUSY_FLASH_STANDBY),
        ((1, 8), SKF_STATUS_DEVICE.BUSY_MEASURING),
        ((8, 0), SKF_STATUS_DEVICE.IDLE_OUT_MEAS),
    ],
)
def test_status_flags_and_precedence(instrument, flags, status):
    packet = b"ST" + bytes(flags) + b"\0"
    with patch.object(instrument, "run_cmd_or_error", return_value=packet):
        assert instrument.cmd_get_device_info().status == status


@pytest.mark.parametrize("remote", list(SKF_REMOTE))
def test_remote_flag(instrument, remote):
    packet = b"ST" + bytes([remote.value << 1, 0, 0])
    with patch.object(instrument, "run_cmd_or_error", return_value=packet):
        assert instrument.cmd_get_device_info().remote == remote


@pytest.mark.parametrize("button", list(SKF_STATUS_BUTTON))
def test_button_bits_ignore_ring(instrument, button):
    packet = b"ST\0\0" + bytes([button.value | 0x40])
    with patch.object(instrument, "run_cmd_or_error", return_value=packet):
        info = instrument.cmd_get_device_info()
    assert info.button == button
    assert info.ring == SKF_STATUS_RING.LOW


@pytest.mark.parametrize("ring", list(SKF_STATUS_RING))
def test_ring_bits_ignore_button_and_reserved_bit(instrument, ring):
    key = SKF_STATUS_BUTTON.MENU.value | (ring.value << 5) | 0x80
    with patch.object(
        instrument, "run_cmd_or_error", return_value=b"ST\0\0" + bytes([key])
    ):
        info = instrument.cmd_get_device_info()
    assert info.ring == ring
    info.ring = SKF_STATUS_RING.LOW
    assert instrument.ring == ring
    assert info.button == SKF_STATUS_BUTTON.MENU


def test_unknown_button_ignores_reserved_bit(instrument):
    with patch.object(
        instrument, "run_cmd_or_error", return_value=b"ST\0\0\xff"
    ):
        info = instrument.cmd_get_device_info()
    assert info.button == SKF_STATUS_BUTTON.NONE
    assert info.ring == SKF_STATUS_RING.HIGH


@pytest.mark.parametrize("packet", [b"ST", b"NR\0\0\0", b"ST\0\0\0\0"])
def test_invalid_status_packet(instrument, packet):
    with patch.object(instrument, "run_cmd_or_error", return_value=packet):
        with pytest.raises(PayloadError, match="invalid status packet"):
            instrument.cmd_get_device_info()


def test_configuration_uses_each_calls_settings(instrument):
    cfg = MeasConfig(field_of_view=SKF_FIELD_OF_VIEW._10DEG)
    with (
        patch.object(instrument, "run_cmd_or_error") as command,
        patch.object(
            instrument, "cmd_read_setting", side_effect=[0, 1, 0, 0, 0, 0]
        ) as read,
    ):
        instrument.cmd_set_measurement_configuration(cfg)
        instrument.cmd_set_measurement_configuration(MeasConfig())
    assert [call.args[0] for call in command.call_args_list] == [
        "AGw,1",
        "MMw,0",
        "AMw,0",
        "AGw,0",
        "MMw,0",
        "AMw,0",
    ]
    assert [call.args[0] for call in read.call_args_list] == [
        "MM",
        "AG",
        "AM",
        "MM",
        "AG",
        "AM",
    ]


@pytest.mark.parametrize("firmware", [25, 27])
def test_flash_shutter_command_requires_new_firmware(instrument, firmware):
    instrument.fw_version = firmware
    cfg = MeasConfig(
        measuring_mode=SKF_MEASURING_MODE.CORDLESS_FLASH,
        field_of_view=SKF_FIELD_OF_VIEW._10DEG,
        exposure_time=SKF_EXPOSURE_TIME._1SEC,
        shutter_speed=SKF_SHUTTER_SPEED._1_60SEC,
    )
    with (
        patch.object(instrument, "run_cmd_or_error") as command,
        patch.object(instrument, "cmd_read_setting", side_effect=[1, 1, 2]),
    ):
        instrument.cmd_set_measurement_configuration(cfg)
    expected = ["AGw,1", "MMw,1", "AMw,2"]
    if firmware > 25:
        expected.append(f"SSw,0,{cfg.shutter_speed.value}")
    assert [call.args[0] for call in command.call_args_list] == expected


def test_unsupported_model_cannot_write_configuration(instrument):
    instrument.model_name = "UNKNOWN"
    with patch.object(instrument, "run_cmd_or_error") as command:
        with pytest.raises(CommandError, match="Unsupported model"):
            instrument.cmd_set_measurement_configuration(MeasConfig())
    command.assert_not_called()


def test_invalid_measurement_packet_fails_readout(instrument):
    with patch.object(instrument, "run_cmd_or_error", return_value=b"NR@"):
        with pytest.raises(PayloadError, match="measurement data size"):
            instrument.cmd_get_measuring_result()
