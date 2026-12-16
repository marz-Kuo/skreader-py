"""Regression checks using C-7000 firmware 26 hardware captures."""

import struct
from unittest.mock import patch

import pytest
from tests.device_testing import EVIDENCE

from skreader.device import Device, PayloadError
from skreader.extended import ExtendedResult


@pytest.fixture
def extended_packet() -> bytes:
    return (EVIDENCE / "c7000-f26-ambient-ne.bin").read_bytes()


def test_captured_extended_metrics(extended_packet: bytes) -> None:
    extended = ExtendedResult.parse(extended_packet)
    assert (extended.rf, extended.rg) == (88.49351501464844, 95.14752960205078)
    assert (extended.ssi_t, extended.ssi_d, extended.tlci) == (
        68.77071380615234,
        66.80484771728516,
        90.5594711303711,
    )
    assert len(extended.hue_bins) == 16
    first = extended.hue_bins[0]
    assert first.refer_x == pytest.approx(0.97278881)
    assert first.refer_y == pytest.approx(0.23169349)
    assert first.test_x == pytest.approx(0.92239952)
    assert first.test_y == pytest.approx(0.24194074)
    assert (extended.ssi_1, extended.ssi_2, extended.tlmf) == (0.0,) * 3
    assert not extended.has_ssi_1
    assert not extended.has_ssi_2
    assert not extended.has_tlmf


@pytest.mark.parametrize("flag_pos", [345, 352, 364])
def test_invalid_reference_flag(extended_packet: bytes, flag_pos: int) -> None:
    packet = bytearray(extended_packet)
    packet[flag_pos] = ord("2")
    with pytest.raises(ValueError, match="availability flag"):
        ExtendedResult.parse(bytes(packet))


@pytest.mark.parametrize("prefix", [b"NRB@@", b"NEB@ "])
def test_invalid_extended_identity(
    extended_packet: bytes, prefix: bytes
) -> None:
    with pytest.raises(ValueError, match="identity or length"):
        ExtendedResult.parse(prefix + extended_packet[5:])


def test_truncated_extended(extended_packet: bytes) -> None:
    with pytest.raises(ValueError, match="identity or length"):
        ExtendedResult.parse(extended_packet[:-1])


@pytest.mark.parametrize(
    "offset", [9, 334, 344, 346, 351, 353, 358, 363, 365, 370]
)
def test_extended_separator(extended_packet: bytes, offset: int) -> None:
    packet = bytearray(extended_packet)
    packet[offset] = 0
    with pytest.raises(ValueError, match="separator"):
        ExtendedResult.parse(bytes(packet))


@pytest.mark.parametrize(
    "case",
    [
        (offset, float("nan"))
        for offset in (5, 10, 15, 330, 335, 340, 347, 354, 359, 366)
    ]
    + [(5, float("inf")), (5, -float("inf"))],
)
def test_nonfinite_extended(
    extended_packet: bytes,
    case: tuple[int, float],
) -> None:
    offset, value = case
    packet = bytearray(extended_packet)
    struct.pack_into(">f", packet, offset, value)
    with pytest.raises(ValueError, match="Non-finite"):
        ExtendedResult.parse(bytes(packet))


def test_invalid_extended_fails_entire_readout(instrument: Device) -> None:
    instrument.fw_version = 26
    packet = (EVIDENCE / "c7000-f26-ambient-nr.bin").read_bytes()
    with patch.object(
        instrument, "run_cmd_or_error", side_effect=[packet, b"NE"]
    ):
        with pytest.raises(PayloadError, match="extended result"):
            instrument.cmd_get_measuring_result()
