"""Measurement validation and values outside the meter's display range."""

import struct

import pytest

from skreader.measurement import CIE1931Value, MeasurementResult
from skreader.testdata import ret_ok, ret_under_1, ret_under_2


@pytest.mark.parametrize(
    "offset", [50, 168, 271, 281, 423, 428, 753, 2353, 2376]
)
def test_nonfinite_payload_is_rejected(offset):
    packet = bytearray(ret_ok)
    fmt = ">d" if offset == 281 else ">f"
    struct.pack_into(fmt, packet, offset, float("nan"))
    with pytest.raises(ValueError, match="Non-finite"):
        MeasurementResult(bytes(packet))


@pytest.mark.parametrize("cci", [0.034, -0.034, 0.0, 1.234567])
def test_cci_preserves_packet_precision(cci):
    packet = bytearray(ret_ok)
    struct.pack_into(">f", packet, 168, cci)
    expected = struct.unpack_from(">f", packet, 168)[0]
    assert MeasurementResult(bytes(packet)).CCi == expected


@pytest.mark.parametrize("packet", [ret_under_1, ret_under_2])
def test_low_light_preserves_packet_values(packet):
    meas = MeasurementResult(packet)
    assert meas.Illuminance.Lux == struct.unpack_from(">f", packet, 271)[0]
    assert (
        meas.Illuminance.FootCandle == struct.unpack_from(">f", packet, 276)[0]
    )
    assert meas.ColorTemperature.Tcp == struct.unpack_from(">f", packet, 50)[0]
    assert (
        meas.ColorTemperature.Delta_uv
        == struct.unpack_from(">f", packet, 55)[0]
    )
    assert meas.LimFlag == 1


@pytest.mark.parametrize(
    "packet, message",
    [(b"BAD@@" + ret_ok[5:], "identity"), (b"NR", "data size")],
)
def test_invalid_measurement_packet(packet, message):
    with pytest.raises(ValueError, match=message):
        MeasurementResult(packet)


@pytest.mark.parametrize("xy", [(0.312712345, 0.329012345), (1.25, -0.5)])
def test_cie1931_calculates_z_without_clamping(xy):
    value = CIE1931Value(*xy)
    assert value.z == 1.0 - xy[0] - xy[1]


def test_string_representation():
    meas = MeasurementResult(ret_ok)
    assert str(meas) == (
        f"lux={meas.Illuminance.Lux} x={meas.CIE1931.x} "
        f"y={meas.CIE1931.y} CCT={meas.ColorTemperature.Tcp}"
    )
