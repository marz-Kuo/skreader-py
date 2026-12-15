"""Regression checks using C-7000 firmware 26 hardware captures."""

import struct
from pathlib import Path
from unittest.mock import patch

import pytest
from tests.device_testing import StubDevice

from skreader.device import Device, PayloadError
from skreader.extended import ExtendedResult, HueBin
from skreader.measurement import MeasurementResult

EVIDENCE = Path(__file__).resolve().parents[1] / "doc" / "evidence"


@pytest.fixture
def ambient() -> MeasurementResult:
    return MeasurementResult(
        (EVIDENCE / "c7000-f26-ambient-nr.bin").read_bytes()
    )


@pytest.fixture
def extended_packet() -> bytes:
    return (EVIDENCE / "c7000-f26-ambient-ne.bin").read_bytes()


def test_captured_extended_metrics(
    ambient: MeasurementResult, extended_packet: bytes
) -> None:
    extended = ExtendedResult.parse(extended_packet, ambient)
    assert (extended.rf, extended.rg) == ("88", "95")
    assert (extended.ssi_t, extended.ssi_d, extended.tlci) == ("69", "67", "91")
    assert len(extended.hue_bins) == 16
    first = extended.hue_bins[0]
    assert first.refer_x == pytest.approx(0.97278881)
    assert first.refer_y == pytest.approx(0.23169349)
    assert first.test_x == pytest.approx(0.92239952)
    assert first.test_y == pytest.approx(0.24194074)
    assert (extended.ssi_1, extended.ssi_2, extended.tlmf) == ("---",) * 3
    assert not extended.has_ssi_1
    assert not extended.has_ssi_2
    assert not extended.has_tlmf


def test_reference_availability(
    ambient: MeasurementResult, extended_packet: bytes
) -> None:
    packet = bytearray(extended_packet)
    for flag_pos in (345, 352, 364):
        packet[flag_pos] = ord("1")
        struct.pack_into(">f", packet, flag_pos + 2, 78.2)
    extended = ExtendedResult.parse(bytes(packet), ambient)
    assert (extended.ssi_1, extended.ssi_2, extended.tlmf) == ("78",) * 3
    assert extended.has_ssi_1 and extended.has_ssi_2 and extended.has_tlmf


@pytest.mark.parametrize("flag_pos", [345, 352, 364])
def test_invalid_reference_flag(
    ambient: MeasurementResult, extended_packet: bytes, flag_pos: int
) -> None:
    packet = bytearray(extended_packet)
    packet[flag_pos] = ord("2")
    with pytest.raises(ValueError, match="availability flag"):
        ExtendedResult.parse(bytes(packet), ambient)


@pytest.mark.parametrize("prefix", [b"NRB@@", b"NEB@ "])
def test_invalid_extended_identity(
    ambient: MeasurementResult, extended_packet: bytes, prefix: bytes
) -> None:
    with pytest.raises(ValueError, match="identity or length"):
        ExtendedResult.parse(prefix + extended_packet[5:], ambient)


def test_truncated_extended(
    ambient: MeasurementResult, extended_packet: bytes
) -> None:
    with pytest.raises(ValueError, match="identity or length"):
        ExtendedResult.parse(extended_packet[:-1], ambient)


@pytest.mark.parametrize(
    "offset", [9, 334, 344, 346, 351, 353, 358, 363, 365, 370]
)
def test_extended_separator(
    ambient: MeasurementResult, extended_packet: bytes, offset: int
) -> None:
    packet = bytearray(extended_packet)
    packet[offset] = 0
    with pytest.raises(ValueError, match="separator"):
        ExtendedResult.parse(bytes(packet), ambient)


@pytest.mark.parametrize(
    "case",
    [
        (offset, value)
        for offset in (5, 10, 15, 330, 335, 340, 347, 354, 359, 366)
        for value in (float("nan"), float("inf"), -float("inf"))
    ],
)
def test_nonfinite_extended(
    ambient: MeasurementResult,
    extended_packet: bytes,
    case: tuple[int, float],
) -> None:
    offset, value = case
    packet = bytearray(extended_packet)
    struct.pack_into(">f", packet, offset, value)
    with pytest.raises(ValueError, match="Non-finite"):
        ExtendedResult.parse(bytes(packet), ambient)


@pytest.mark.parametrize("case", [(1, "Under"), (2, "Over"), (3, "Under")])
def test_illuminance_limits(
    ambient: MeasurementResult,
    extended_packet: bytes,
    case: tuple[int, str],
) -> None:
    flag, warning = case
    ambient.LimFlag = flag
    extended = ExtendedResult.parse(extended_packet, ambient)
    assert (
        extended.rf,
        extended.rg,
        extended.ssi_t,
        extended.ssi_d,
        extended.tlci,
    ) == (warning,) * 5
    assert extended.hue_bins == [HueBin()] * 16
    assert extended.ssi_1 == extended.ssi_2 == extended.tlmf == "---"


@pytest.mark.parametrize(
    "case",
    [
        ("Under", "Under", "Under"),
        ("Over", "Over", "Over"),
        ("1599", "88", "Under"),
        ("16000", "88", "91"),
        ("16001", "88", "Over"),
        ("20000", "88", "Over"),
        ("20001", "Over", "Over"),
    ],
)
def test_cct_limits(
    ambient: MeasurementResult,
    extended_packet: bytes,
    case: tuple[str, str, str],
) -> None:
    cct, rf, tlci = case
    ambient.ColorTemperature.Tcp = cct
    extended = ExtendedResult.parse(extended_packet, ambient)
    assert extended.rf == rf
    assert extended.tlci == tlci


def test_device_reads_extended_only_for_qualified_firmware(
    extended_packet: bytes,
) -> None:
    device = StubDevice()
    device.fw_version = 26
    packet = (EVIDENCE / "c7000-f26-ambient-nr.bin").read_bytes()
    with patch.object(
        device, "run_cmd_or_error", side_effect=[packet, extended_packet]
    ) as command:
        meas = Device.cmd_get_measuring_result(device)
        assert meas.Extended.rf == "88"
        assert [call.args[0] for call in command.call_args_list] == ["NR", "NE"]
    device.fw_version = 25
    with patch.object(
        device, "run_cmd_or_error", return_value=packet
    ) as command:
        assert Device.cmd_get_measuring_result(device).Extended.rf == "N/A"
        assert command.call_count == 1


def test_invalid_extended_fails_entire_readout() -> None:
    device = StubDevice()
    device.fw_version = 26
    packet = (EVIDENCE / "c7000-f26-ambient-nr.bin").read_bytes()
    with patch.object(device, "run_cmd_or_error", side_effect=[packet, b"NE"]):
        with pytest.raises(PayloadError, match="extended result"):
            Device.cmd_get_measuring_result(device)
