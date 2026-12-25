"""Shared USB replies and captured readings for SDK and service tests."""

from pathlib import Path

from skreader.const import (
    SKF_REMOTE,
    SKF_STATUS_BUTTON,
    SKF_STATUS_DEVICE,
    SKF_STATUS_RING,
)
from skreader.device import DeviceInfo
from skreader.extended import ExtendedResult
from skreader.measurement import MeasurementResult
from skreader.service.manager import JobState, Outcome

EVIDENCE = Path(__file__).resolve().parents[1] / "doc" / "evidence"
REQUEST = {
    "measuring_mode": 0,
    "field_of_view": 0,
    "exposure_time": 0,
    "shutter_speed": 1,
}
DEVICE_INFO = DeviceInfo(
    SKF_STATUS_DEVICE.IDLE,
    SKF_REMOTE.REMOTE_ON,
    SKF_STATUS_BUTTON.NONE,
    SKF_STATUS_RING.LOW,
)


def session_replies(model="C-7000", firmware=27):
    return [
        b"\x060",
        b"MN@@@" + model.encode("ascii"),
        b"\x060",
        f"FV@@@20,C36E,{firmware:02d},75DA".encode("ascii"),
        b"\x060",
        b"RT1",
    ]


def captured_result():
    meas = MeasurementResult(
        (EVIDENCE / "c800-f13-ambient-nr.bin").read_bytes()
    )
    meas.Extended = ExtendedResult.parse(
        (EVIDENCE / "c800-f13-ambient-ne.bin").read_bytes()
    )
    return meas


def captured_outcome(meas):
    return Outcome(
        JobState.SUCCEEDED,
        measurement=meas,
        model="C-800",
        firmware=13,
        info=DEVICE_INFO,
        finished_at=1234567890000,
    )
