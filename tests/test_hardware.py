"""Opt-in protocol check: one acquisition, preserving device settings."""

import math
import os
import time

import pytest

from skreader.const import SKF_STATUS_RING
from skreader.controller import READY_STATUSES, wait_measurement
from skreader.device import Device


@pytest.mark.skipif(
    os.environ.get("SKREADER_C7000_TEST") != "1",
    reason="Set SKREADER_C7000_TEST=1 to access a connected C-7000",
)
def test_c7000_ambient_protocol() -> None:
    location = (
        int(os.environ["SKREADER_USB_BUS"]),
        int(os.environ["SKREADER_USB_ADDRESS"]),
    )
    with Device(time.monotonic() + 30, location) as instrument:
        assert (instrument.model_name, instrument.fw_version) == ("C-7000", 26)
        instrument.cmd_set_remote_mode_on()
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
        assert meas.Extended.rf != "N/A"
        assert settings == {
            cmd: instrument.cmd_read_setting(cmd) for cmd in settings
        }


@pytest.mark.skipif(
    os.environ.get("SKREADER_C800_TEST") != "1",
    reason="Set SKREADER_C800_TEST=1 to access a connected C-800",
)
def test_c800_ambient_protocol() -> None:
    location = (
        int(os.environ["SKREADER_USB_BUS"]),
        int(os.environ["SKREADER_USB_ADDRESS"]),
    )
    with Device(time.monotonic() + 30, location) as instrument:
        assert (instrument.model_name, instrument.fw_version) == ("C-800", 13)
        instrument.cmd_set_remote_mode_on()
        instrument.cmd_set_measurement_configuration()
        assert instrument.has_valid_config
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
        assert meas.Extended.rf != "N/A"
        assert instrument.cmd_read_setting("MM") == 0
        assert math.isfinite(float(meas.CCi))
