"""C-800 firmware 13 hardware evidence and configuration boundaries."""

import struct
from pathlib import Path
from unittest.mock import patch

import pytest
from tests.device_testing import StubDevice

from skreader.const import (
    SKF_EXPOSURE_TIME,
    SKF_FIELD_OF_VIEW,
    SKF_MEASURING_MODE,
)
from skreader.device import (
    CommandError,
    Device,
    MeasConfig,
    PayloadError,
    capabilities_for,
)
from skreader.extended import ExtendedResult, HueBin
from skreader.measurement import MeasurementResult

EVIDENCE = Path(__file__).resolve().parents[1] / "doc" / "evidence"


@pytest.fixture
def c800() -> StubDevice:
    instrument = StubDevice()
    instrument.model_name = "C-800"
    instrument.fw_version = 13
    return instrument


@pytest.fixture
def ambient() -> MeasurementResult:
    return MeasurementResult(
        (EVIDENCE / "c800-f13-ambient-nr.bin").read_bytes()
    )


def test_captured_base_result(ambient: MeasurementResult) -> None:
    assert ambient.Illuminance.Lux == "2330"
    assert ambient.ColorTemperature.Tcp == "5562"
    assert ambient.ColorRenditionIndexes.Ra == "93.2"
    assert ambient.ColorRenditionIndexes.Ri == [
        "89.4",
        "92.5",
        "98.4",
        "93.0",
        "90.9",
        "90.1",
        "97.5",
        "93.6",
        "79.1",
        "87.3",
        "89.8",
        "82.1",
        "89.5",
        "98.2",
        "87.3",
    ]
    assert len(ambient.SpectralData_1nm) == 401
    assert len(ambient.SpectralData_5nm) == 81


def test_captured_extended_limits(ambient: MeasurementResult) -> None:
    ambient.LimFlag = 1
    packet = (EVIDENCE / "c800-f13-ambient-ne.bin").read_bytes()
    extended = ExtendedResult.parse(packet, ambient)
    assert (
        extended.rf,
        extended.rg,
        extended.ssi_t,
        extended.ssi_d,
        extended.tlci,
    ) == ("Under",) * 5
    assert extended.hue_bins == [HueBin()] * 16
    assert (extended.ssi_1, extended.ssi_2, extended.tlmf) == ("---",) * 3
    assert not (extended.has_ssi_1 or extended.has_ssi_2 or extended.has_tlmf)


def test_captured_extended_decoding(ambient: MeasurementResult) -> None:
    packet = (EVIDENCE / "c800-f13-ambient-ne.bin").read_bytes()
    extended = ExtendedResult.parse(packet, ambient)
    assert (extended.rf, extended.rg) == ("93", "103")
    assert (extended.ssi_t, extended.ssi_d, extended.tlci) == ("49", "74", "99")
    first = extended.hue_bins[0]
    assert first.refer_x == pytest.approx(0.97710067)
    assert first.refer_y == pytest.approx(0.21277748)
    assert first.test_x == pytest.approx(0.98574603)
    assert first.test_y == pytest.approx(0.22937128)


@pytest.mark.parametrize(
    "identity", [("C-800", 13), ("C-800", 12), ("C-800-U", 13)]
)
def test_extended_reads_are_firmware_and_model_specific(
    c800: StubDevice, identity: tuple[str, int]
) -> None:
    c800.model_name, c800.fw_version = identity
    packets = [
        (EVIDENCE / "c800-f13-ambient-nr.bin").read_bytes(),
        (EVIDENCE / "c800-f13-ambient-ne.bin").read_bytes(),
    ]
    is_qualified = identity == ("C-800", 13)
    with patch.object(c800, "run_cmd_or_error", side_effect=packets) as command:
        meas = Device.cmd_get_measuring_result(c800)
    assert [call.args[0] for call in command.call_args_list] == (
        ["NR", "NE"] if is_qualified else ["NR"]
    )
    assert (meas.Extended.rf != "N/A") == is_qualified
    assert meas.CCi == ("-0.9" if is_qualified else "N/A")


def test_ambient_defaults_only_read_mode(c800: StubDevice) -> None:
    with patch.object(
        c800, "run_cmd_or_error", return_value=b"MMB@@0"
    ) as command:
        c800.cmd_set_measurement_configuration()
    assert c800.has_valid_config
    assert [call.args[0] for call in command.call_args_list] == ["MMr"]
    caps = capabilities_for(c800.model_name, c800.fw_version)
    assert caps.has_ambient and caps.has_extended and caps.has_cci
    assert not caps.has_config_readback


@pytest.mark.parametrize(
    "cfg, field",
    [
        (MeasConfig(field_of_view=SKF_FIELD_OF_VIEW._10DEG), "fieldOfView"),
        (MeasConfig(exposure_time=SKF_EXPOSURE_TIME._1SEC), "exposureTime"),
        (MeasConfig(measuring_mode=SKF_MEASURING_MODE.CORD_FLASH), "ambient"),
    ],
)
def test_unverified_requests_fail_without_writes(
    c800: StubDevice, cfg: MeasConfig, field: str
) -> None:
    c800.meas_config = cfg
    c800.has_valid_config = True
    with patch.object(c800, "run_cmd_or_error") as command:
        with pytest.raises(CommandError, match=field):
            c800.cmd_set_measurement_configuration()
    assert not c800.has_valid_config
    command.assert_not_called()


@pytest.mark.parametrize("reply", [b"MMB@@1", b"MMB@@2", b"MMB@@9", b"MM"])
def test_nonambient_or_malformed_mode_prevents_configuration(
    c800: StubDevice, reply: bytes
) -> None:
    c800.has_valid_config = True
    with patch.object(c800, "run_cmd_or_error", return_value=reply) as command:
        with pytest.raises(CommandError):
            c800.cmd_set_measurement_configuration()
    assert not c800.has_valid_config
    assert [call.args[0] for call in command.call_args_list] == ["MMr"]


def test_mode_read_failure_invalidates_configuration(c800: StubDevice) -> None:
    c800.has_valid_config = True
    with patch.object(
        c800, "run_cmd_or_error", side_effect=CommandError("NAK 1533")
    ):
        with pytest.raises(CommandError, match="NAK"):
            c800.cmd_set_measurement_configuration()
    assert not c800.has_valid_config


def test_captured_above_threshold_result(c800: StubDevice) -> None:
    packets = [
        (EVIDENCE / "c800-f13-ambient-nr.bin").read_bytes(),
        (EVIDENCE / "c800-f13-ambient-ne.bin").read_bytes(),
    ]
    with patch.object(c800, "run_cmd_or_error", side_effect=packets):
        meas = Device.cmd_get_measuring_result(c800)
    assert meas.Illuminance.Lux == "2330"
    assert meas.ColorTemperature.Tcp == "5562"
    assert meas.ColorRenditionIndexes.Ra == "93.2"
    assert meas.CCi == "-0.9"
    assert meas.LimFlag == 0
    assert (meas.Extended.rf, meas.Extended.rg) == ("93", "103")
    assert (meas.Extended.ssi_t, meas.Extended.ssi_d, meas.Extended.tlci) == (
        "49",
        "74",
        "99",
    )
    assert len(meas.SpectralData_1nm) == 401
    assert len(meas.SpectralData_5nm) == 81
    assert any(value > 0 for value in meas.SpectralData_1nm)
    assert any(value > 0 for value in meas.SpectralData_5nm)
    assert len(meas.Extended.hue_bins) == 16
    assert meas.Extended.hue_bins[0].refer_x != 0


@pytest.mark.parametrize("cci", [float("nan"), float("inf"), -float("inf")])
def test_nonfinite_cci_fails_readout(c800: StubDevice, cci: float) -> None:
    packet = bytearray((EVIDENCE / "c800-f13-ambient-nr.bin").read_bytes())
    struct.pack_into(">f", packet, 168, cci)
    with patch.object(c800, "run_cmd_or_error", return_value=bytes(packet)):
        with pytest.raises(
            PayloadError, match="Non-finite float at offset 168"
        ):
            Device.cmd_get_measuring_result(c800)
