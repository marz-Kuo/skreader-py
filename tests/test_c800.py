"""C-800 firmware 13 hardware evidence and configuration boundaries."""

import struct
from unittest.mock import patch

import pytest
from tests.device_testing import EVIDENCE

from skreader.const import (
    SKF_EXPOSURE_TIME,
    SKF_FIELD_OF_VIEW,
    SKF_MEASURING_MODE,
    SKF_SHUTTER_SPEED,
)
from skreader.device import Device, MeasConfig, PayloadError
from skreader.extended import ExtendedResult
from skreader.measurement import MeasurementResult

CONFIGS = [
    MeasConfig(),
    MeasConfig(field_of_view=SKF_FIELD_OF_VIEW._10DEG),
    MeasConfig(exposure_time=SKF_EXPOSURE_TIME._1SEC),
    MeasConfig(measuring_mode=SKF_MEASURING_MODE.CORDLESS_FLASH),
    MeasConfig(
        measuring_mode=SKF_MEASURING_MODE.CORD_FLASH,
        field_of_view=SKF_FIELD_OF_VIEW._10DEG,
        exposure_time=SKF_EXPOSURE_TIME._100MSEC,
        shutter_speed=SKF_SHUTTER_SPEED._1_60SEC,
    ),
]


@pytest.fixture
def c800(instrument: Device) -> Device:
    instrument.model_name = "C-800"
    instrument.fw_version = 13
    return instrument


@pytest.fixture
def ambient() -> MeasurementResult:
    return MeasurementResult(
        (EVIDENCE / "c800-f13-ambient-nr.bin").read_bytes()
    )


@pytest.mark.parametrize("cfg", [None, *CONFIGS])
def test_acquisition_without_setting_commands(c800, mock_usb_device, cfg):
    replies = {
        "ST": [b"\x060", b"ST\x02\x00\x40"],
        "RM0": [b"\x060", b"RM0"],
        "NR": [b"\x060", (EVIDENCE / "c800-f13-ambient-nr.bin").read_bytes()],
        "NE": [b"\x060", (EVIDENCE / "c800-f13-ambient-ne.bin").read_bytes()],
    }

    def respond(endpoint, cmd):
        mock_usb_device["read"].side_effect = replies.get(cmd, [b"\x154"])

    mock_usb_device["write"].reset_mock()
    mock_usb_device["write"].side_effect = respond
    with patch("skreader.device.time.sleep"):
        meas, finished = c800.acquire(cfg)

    assert meas.Illuminance.Lux == 2326.6259765625
    assert meas.Extended.rf == 93.01303100585938
    assert finished.ring.name == "LOW"
    assert [
        call.args[1] for call in mock_usb_device["write"].call_args_list
    ] == ["ST", "RM0", "ST", "NR", "NE"]


def test_captured_base_result(ambient: MeasurementResult) -> None:
    assert ambient.Illuminance.Lux == 2326.6259765625
    assert ambient.ColorTemperature.Tcp == 5561.96484375
    assert ambient.ColorRenditionIndexes.Ra == 93.1904296875
    assert ambient.ColorRenditionIndexes.Ri == [
        89.43363189697266,
        92.54466247558594,
        98.4127197265625,
        92.99356842041016,
        90.85233306884766,
        90.11128234863281,
        97.5470962524414,
        93.62812805175781,
        79.05267333984375,
        87.27076721191406,
        89.7765121459961,
        82.05052185058594,
        89.51768493652344,
        98.18528747558594,
        87.33157348632812,
    ]
    assert len(ambient.SpectralData_1nm) == 401
    assert len(ambient.SpectralData_5nm) == 81


def test_captured_extended_decoding() -> None:
    packet = (EVIDENCE / "c800-f13-ambient-ne.bin").read_bytes()
    extended = ExtendedResult.parse(packet)
    assert (extended.rf, extended.rg) == (93.01303100585938, 102.90036010742188)
    assert (extended.ssi_t, extended.ssi_d, extended.tlci) == (
        48.818260192871094,
        73.9568099975586,
        98.6311264038086,
    )
    first = extended.hue_bins[0]
    assert first.refer_x == pytest.approx(0.97710067)
    assert first.refer_y == pytest.approx(0.21277748)
    assert first.test_x == pytest.approx(0.98574603)
    assert first.test_y == pytest.approx(0.22937128)
    assert (extended.ssi_1, extended.ssi_2, extended.tlmf) == (0.0,) * 3
    assert not (extended.has_ssi_1 or extended.has_ssi_2 or extended.has_tlmf)


@pytest.mark.parametrize("cfg", CONFIGS)
def test_configuration_is_ignored(c800: Device, cfg: MeasConfig) -> None:
    with patch.object(c800, "run_cmd_or_error") as command:
        c800.cmd_set_measurement_configuration(cfg)
    command.assert_not_called()


@pytest.mark.parametrize("cci", [float("nan"), float("inf"), -float("inf")])
def test_nonfinite_cci_fails_readout(c800: Device, cci: float) -> None:
    packet = bytearray((EVIDENCE / "c800-f13-ambient-nr.bin").read_bytes())
    struct.pack_into(">f", packet, 168, cci)
    with patch.object(c800, "run_cmd_or_error", return_value=bytes(packet)):
        with pytest.raises(
            PayloadError, match="Non-finite float at offset 168"
        ):
            c800.cmd_get_measuring_result()
