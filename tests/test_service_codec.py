"""HTTP conversion checks using captured Python results."""

import json
from pathlib import Path

import pytest

from skreader.const import (
    SKF_REMOTE,
    SKF_STATUS_BUTTON,
    SKF_STATUS_DEVICE,
    SKF_STATUS_RING,
)
from skreader.conv import ParseFloat
from skreader.device import DeviceInfo
from skreader.extended import ExtendedResult
from skreader.measurement import MeasurementResult
from skreader.service.codec import (
    RequestConfig,
    ResultContext,
    measurement_json,
    number,
)
from skreader.testdata import ret_under_1

EVIDENCE = Path(__file__).resolve().parents[1] / "doc" / "evidence"
REQUEST = {
    "measuringMode": 0,
    "fieldOfView": 0,
    "exposureTime": 0,
    "shutterSpeed": 1,
}
CONTEXT = ResultContext(
    "C-800",
    13,
    DeviceInfo(
        SKF_STATUS_DEVICE.IDLE,
        SKF_REMOTE.REMOTE_ON,
        SKF_STATUS_BUTTON.NONE,
        SKF_STATUS_RING.LOW,
    ),
    1234567890000,
)


@pytest.mark.parametrize("method", [None, 0, 1, True, "any", {}, []])
def test_measuring_method_is_ignored(method):
    cfg = RequestConfig.parse(
        {**REQUEST, "measuringMethod": method, "extra": 1}
    )
    assert cfg == RequestConfig(0, 0, 0, 1)
    assert cfg.sdk_config().shutter_speed is None


@pytest.mark.parametrize(
    "field, maximum",
    [
        ("measuringMode", 2),
        ("fieldOfView", 1),
        ("exposureTime", 2),
        ("shutterSpeed", 9),
    ],
)
@pytest.mark.parametrize("invalid", [None, True, False, 0.0, "0", -1, [], {}])
def test_config_rejects_nonintegers_and_out_of_range(field, maximum, invalid):
    with pytest.raises(ValueError, match=field):
        RequestConfig.parse({**REQUEST, field: invalid})
    with pytest.raises(ValueError, match=field):
        RequestConfig.parse({**REQUEST, field: maximum + 1})
    missing = dict(REQUEST)
    missing.pop(field)
    with pytest.raises(ValueError, match=field):
        RequestConfig.parse(missing)


@pytest.mark.parametrize("body", [None, [], 1, "object", True])
def test_config_requires_object(body):
    with pytest.raises(ValueError, match="object"):
        RequestConfig.parse(body)


def captured_result():
    packet = (EVIDENCE / "c800-f13-ambient-nr.bin").read_bytes()
    meas = MeasurementResult(packet)
    meas.CCi = f"{ParseFloat(packet, 168):.1f}"
    meas.Extended = ExtendedResult.parse(
        (EVIDENCE / "c800-f13-ambient-ne.bin").read_bytes(), meas
    )
    return meas


def test_captured_numeric_values():
    payload = measurement_json(captured_result(), CONTEXT)
    expected = {
        "lux": 2330.0,
        "cct": 5562.0,
        "ra": 93.2,
        "rf": 93.0,
        "rg": 103.0,
        "ssiT": 49.0,
        "ssiD": 74.0,
        "tlci": 99.0,
        "ssi1": 0.0,
        "ssi2": 0.0,
        "tlmf": 0.0,
    }
    assert {key: payload[key] for key in expected} == expected
    assert payload["model"] == "C-800"
    assert payload["firmware"] == "13"
    assert payload["status"] == "Idle"
    assert payload["ring"] == "Ring: Low"
    assert payload["button"] == "No Button Pressed"
    assert payload["timestamp"] == 1234567890000
    assert payload["resultValid"] is True
    assert payload["cci"] == -0.9
    assert payload["limFlag"] == 0
    assert payload["hasSsi1"] is False
    assert payload["hasSsi2"] is False
    assert payload["hasTlmf"] is False
    assert len(payload["ri"]) == 15
    assert len(payload["spec1nm"]) == 401
    assert len(payload["spec5nm"]) == 81
    assert len(payload["hueBins"]) == 16
    assert set(payload["hueBins"][0]) == {"referX", "referY", "testX", "testY"}
    json.dumps(payload, allow_nan=False)


def test_sdk_sentinels_convert_only_at_boundary():
    meas = MeasurementResult(ret_under_1)
    payload = measurement_json(meas, CONTEXT)
    assert meas.Illuminance.Lux == "Under"
    assert meas.Extended.rf == "N/A"
    assert payload["lux"] == payload["rf"] == payload["ssi1"] == 0
    assert payload["spec1nm"] == [0.0] * 401
    assert payload["spec5nm"] == [0.0] * 81
    assert payload["ri"] == [
        float(value) for value in meas.ColorRenditionIndexes.Ri
    ]


@pytest.mark.parametrize(
    "value", ["nan", "inf", "-inf", float("nan"), float("inf")]
)
def test_boundary_rejects_nonfinite_values(value):
    with pytest.raises(ValueError, match="Non-finite"):
        number(value)


def test_boundary_rejects_wrong_array_sizes():
    meas = captured_result()
    meas.SpectralData_1nm.pop()
    with pytest.raises(ValueError, match="401"):
        measurement_json(meas, CONTEXT)
    meas = captured_result()
    meas.Extended.hue_bins.pop()
    with pytest.raises(ValueError, match="16"):
        measurement_json(meas, CONTEXT)
