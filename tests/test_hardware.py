"""Opt-in protocol check: one acquisition, preserving device settings."""

import math
import os

import pytest

from skreader.const import SKF_STATUS_RING
from skreader.device import READY_STATUSES, Device, MeasConfig, wait_measurement


@pytest.mark.skipif(
    os.environ.get("SKREADER_C7000_TEST") != "1",
    reason="Set SKREADER_C7000_TEST=1 to access a connected C-7000",
)
def test_c7000_ambient_protocol() -> None:
    with Device() as instrument:
        assert instrument.model_name == "C-7000"
        settings = {
            cmd: instrument.cmd_read_setting(cmd) for cmd in ("MM", "AG", "AM")
        }
        assert settings["MM"] == 0, "Select ambient mode locally"
        info = instrument.cmd_get_device_info()
        assert info.ring == SKF_STATUS_RING.LOW
        assert info.status in READY_STATUSES
        instrument.cmd_start_measuring()
        wait_measurement(instrument)
        meas = instrument.cmd_get_measuring_result()
        assert len(meas.ColorRenditionIndexes.Ri) == 15
        assert len(meas.SpectralData_1nm) == 401
        assert len(meas.SpectralData_5nm) == 81
        assert len(meas.Extended.hue_bins) == 16
        assert math.isfinite(meas.Extended.rf)
        assert math.isfinite(float(meas.CCi))
        assert settings == {
            cmd: instrument.cmd_read_setting(cmd) for cmd in settings
        }


@pytest.mark.skipif(
    os.environ.get("SKREADER_C800_TEST") != "1",
    reason="Set SKREADER_C800_TEST=1 to access a connected C-800",
)
def test_c800_ambient_protocol() -> None:
    with Device() as instrument:
        assert instrument.model_name == "C-800"
        instrument.cmd_set_measurement_configuration(MeasConfig())
        info = instrument.cmd_get_device_info()
        assert info.ring == SKF_STATUS_RING.LOW
        assert info.status in READY_STATUSES
        instrument.cmd_start_measuring()
        wait_measurement(instrument)
        meas = instrument.cmd_get_measuring_result()
        assert len(meas.ColorRenditionIndexes.Ri) == 15
        assert len(meas.SpectralData_1nm) == 401
        assert len(meas.SpectralData_5nm) == 81
        assert len(meas.Extended.hue_bins) == 16
        assert math.isfinite(meas.Extended.rf)
        assert math.isfinite(float(meas.CCi))
