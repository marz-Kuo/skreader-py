"""Preserve captured wire values through SDK parsing and JSON conversion."""

import json
import struct
from unittest.mock import patch

import pytest
from tests.device_testing import EVIDENCE, captured_outcome

from skreader.extended import ExtendedResult
from skreader.measurement import MeasurementResult
from skreader.service.codec import measurement_json

NR_FIELDS = {
    "cci": (">f", 168),
    "lux": (">f", 271),
    "fc": (">f", 276),
    "cct": (">f", 50),
    "delta_uv": (">f", 55),
    "xyz_x": (">d", 281),
    "xyz_y": (">d", 290),
    "xyz_z": (">d", 299),
    "xy_x": (">f", 308),
    "xy_y": (">f", 313),
    "u_prime": (">f", 328),
    "v_prime": (">f", 333),
    "dominant_wavelength": (">f", 338),
    "excitation_purity": (">f", 343),
    "ra": (">f", 348),
    "ppfd": (">f", 2376),
}
NE_FIELDS = {
    "rf": 5,
    "rg": 10,
    "ssi_t": 335,
    "ssi_d": 340,
    "ssi1": 347,
    "ssi2": 354,
    "tlci": 359,
    "tlmf": 366,
}


@pytest.fixture
def readout():
    nr = (EVIDENCE / "c800-f13-ambient-nr.bin").read_bytes()
    ne = (EVIDENCE / "c800-f13-ambient-ne.bin").read_bytes()
    return nr, ne


@pytest.mark.parametrize("stem", ["c7000-f26", "c800-f13"])
def test_captured_readout_preserves_wire_precision(instrument, stem):
    nr = (EVIDENCE / f"{stem}-ambient-nr.bin").read_bytes()
    ne = (EVIDENCE / f"{stem}-ambient-ne.bin").read_bytes()
    with patch.object(instrument, "run_cmd_or_error", side_effect=[nr, ne]):
        meas = instrument.cmd_get_measuring_result()
    assert_base_scalars(nr, meas)
    assert_extended_scalars(ne, meas)
    assert_arrays(nr, ne, meas)


def assert_base_scalars(nr, meas):
    expected = {
        name: struct.unpack_from(fmt, nr, offset)[0]
        for name, (fmt, offset) in NR_FIELDS.items()
    }
    sdk_values = {
        "cci": meas.CCi,
        "lux": meas.Illuminance.Lux,
        "fc": meas.Illuminance.FootCandle,
        "cct": meas.ColorTemperature.Tcp,
        "delta_uv": meas.ColorTemperature.Delta_uv,
        "xyz_x": meas.Tristimulus.X,
        "xyz_y": meas.Tristimulus.Y,
        "xyz_z": meas.Tristimulus.Z,
        "xy_x": meas.CIE1931.x,
        "xy_y": meas.CIE1931.y,
        "u_prime": meas.CIE1976.ud,
        "v_prime": meas.CIE1976.vd,
        "dominant_wavelength": meas.DWL.Wavelength,
        "excitation_purity": meas.DWL.ExcitationPurity,
        "ra": meas.ColorRenditionIndexes.Ra,
        "ppfd": meas.PPFD,
    }
    assert sdk_values == expected
    assert all(isinstance(value, float) for value in sdk_values.values())
    payload = json.loads(
        json.dumps(measurement_json(captured_outcome(meas)), allow_nan=False)
    )
    assert {name: payload[name] for name in expected} == expected
    expected_z = 1.0 - expected["xy_x"] - expected["xy_y"]
    assert meas.CIE1931.z == payload["xy_z"] == expected_z


def assert_extended_scalars(ne, meas):
    expected = {
        name: struct.unpack_from(">f", ne, offset)[0]
        for name, offset in NE_FIELDS.items()
    }
    sdk_values = {
        "rf": meas.Extended.rf,
        "rg": meas.Extended.rg,
        "ssi_t": meas.Extended.ssi_t,
        "ssi_d": meas.Extended.ssi_d,
        "ssi1": meas.Extended.ssi_1,
        "ssi2": meas.Extended.ssi_2,
        "tlci": meas.Extended.tlci,
        "tlmf": meas.Extended.tlmf,
    }
    assert sdk_values == expected
    assert all(isinstance(value, float) for value in sdk_values.values())
    payload = json.loads(
        json.dumps(measurement_json(captured_outcome(meas)), allow_nan=False)
    )
    assert {name: payload[name] for name in expected} == expected


def assert_arrays(nr, ne, meas):
    ri = [struct.unpack_from(">f", nr, 353 + i * 5)[0] for i in range(15)]
    spec1nm = list(struct.unpack_from(">401f", nr, 753))
    spec5nm = list(struct.unpack_from(">81f", nr, 428))
    assert meas.ColorRenditionIndexes.Ri == ri
    assert meas.SpectralData_1nm == spec1nm
    assert meas.SpectralData_5nm == spec5nm
    payload = json.loads(
        json.dumps(measurement_json(captured_outcome(meas)), allow_nan=False)
    )
    assert payload["ri"] == ri
    assert payload["spec1nm"] == spec1nm
    assert payload["spec5nm"] == spec5nm
    assert (
        meas.PeakWavelength
        == payload["peak_wavelength"]
        == 380 + spec1nm.index(max(spec1nm))
    )
    for index, hue in enumerate(meas.Extended.hue_bins):
        expected = tuple(
            struct.unpack_from(">f", ne, 15 + index * 20 + i * 5)[0]
            for i in range(4)
        )
        assert (hue.refer_x, hue.refer_y, hue.test_x, hue.test_y) == expected
        assert payload["hue_bins"][index] == dict(
            zip(("refer_x", "refer_y", "test_x", "test_y"), expected)
        )


@pytest.mark.parametrize("has_reference", [False, True])
def test_reference_values_preserve_wire_precision(readout, has_reference):
    nr, ne = readout
    packet = bytearray(ne)
    expected = {}
    for name, flag_pos, value in (
        ("ssi1", 345, 78.234567),
        ("ssi2", 352, 63.123456),
        ("tlmf", 364, 91.765432),
    ):
        packet[flag_pos] = ord("1") if has_reference else ord("0")
        struct.pack_into(">f", packet, flag_pos + 2, value)
        expected[name] = struct.unpack_from(">f", packet, flag_pos + 2)[0]
    meas = MeasurementResult(nr)
    meas.Extended = ExtendedResult.parse(bytes(packet))
    assert (
        meas.Extended.ssi_1,
        meas.Extended.ssi_2,
        meas.Extended.tlmf,
    ) == tuple(expected.values())
    payload = json.loads(
        json.dumps(measurement_json(captured_outcome(meas)), allow_nan=False)
    )
    assert {name: payload[name] for name in expected} == expected
    assert (
        payload["has_ssi1"]
        == payload["has_ssi2"]
        == payload["has_tlmf"]
        == has_reference
    )


@pytest.mark.parametrize(
    "lux", [-0.5, 0.0, 4.5, 99.96, 100.01, 199999.9, 200000.1, 300000.25]
)
def test_illuminance_flags_do_not_replace_values(readout, lux):
    nr, ne = readout
    packet = bytearray(nr)
    struct.pack_into(">f", packet, 271, lux)
    meas = MeasurementResult(bytes(packet))
    meas.Extended = ExtendedResult.parse(ne)
    assert_base_scalars(bytes(packet), meas)
    assert_extended_scalars(ne, meas)
    assert_arrays(bytes(packet), ne, meas)
    if lux < 100:
        assert meas.LimFlag == 1
        return
    if lux > 200000:
        assert meas.LimFlag == 2
        return
    assert meas.LimFlag == 0


@pytest.mark.parametrize(
    "field, value",
    [
        ("cct", 120000.25),
        ("delta_uv", 0.25),
        ("fc", 20000.125),
        ("xyz_x", -1.23456789012345),
        ("xyz_y", 1000000.123456789),
        ("xyz_z", -2.34567890123456),
        ("xy_x", 1.25),
        ("xy_y", -0.25),
        ("u_prime", 1.5),
        ("v_prime", -0.5),
        ("dominant_wavelength", -900.25),
        ("excitation_purity", 110.125),
        ("ra", -150.25),
        ("ppfd", 12000.25),
    ],
)
def test_base_values_outside_display_ranges(readout, field, value):
    nr, ne = readout
    packet = bytearray(nr)
    fmt, offset = NR_FIELDS[field]
    struct.pack_into(fmt, packet, offset, value)
    meas = MeasurementResult(bytes(packet))
    meas.Extended = ExtendedResult.parse(ne)
    assert_base_scalars(bytes(packet), meas)


@pytest.mark.parametrize("field", list(NE_FIELDS))
@pytest.mark.parametrize("value", [-1.23456, 250.123456])
def test_extended_values_outside_display_ranges(readout, field, value):
    nr, ne = readout
    packet = bytearray(ne)
    struct.pack_into(">f", packet, NE_FIELDS[field], value)
    meas = MeasurementResult(nr)
    meas.Extended = ExtendedResult.parse(bytes(packet))
    assert_extended_scalars(bytes(packet), meas)


@pytest.mark.parametrize("ri", [-150.125, 150.125])
def test_cri_array_outside_display_ranges(readout, ri):
    nr, ne = readout
    packet = bytearray(nr)
    for index in range(15):
        struct.pack_into(">f", packet, 353 + index * 5, ri)
    meas = MeasurementResult(bytes(packet))
    meas.Extended = ExtendedResult.parse(ne)
    assert_arrays(bytes(packet), ne, meas)
