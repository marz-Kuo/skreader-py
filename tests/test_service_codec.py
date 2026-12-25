"""HTTP conversion checks using captured Python results."""

import json
import struct

import pytest
from tests.device_testing import REQUEST, captured_outcome, captured_result

from skreader.measurement import MeasurementResult
from skreader.service.codec import RequestConfig, measurement_json, number
from skreader.testdata import ret_under_1


@pytest.mark.parametrize("method", [None, 0, 1, True, "any", {}, []])
def test_measuring_method_is_ignored(method):
    cfg = RequestConfig.parse(
        {**REQUEST, "measuring_method": method, "extra": 1}
    )
    assert cfg == RequestConfig(0, 0, 0, 1)
    assert cfg.sdk_config().shutter_speed is None


@pytest.mark.parametrize("invalid", [None, True, False, 0.0, "0", [], {}])
def test_config_rejects_nonintegers(invalid):
    with pytest.raises(ValueError, match="measuring_mode"):
        RequestConfig.parse({**REQUEST, "measuring_mode": invalid})


@pytest.mark.parametrize(
    "field, maximum",
    [
        ("measuring_mode", 2),
        ("field_of_view", 1),
        ("exposure_time", 2),
        ("shutter_speed", 9),
    ],
)
def test_config_enforces_field_integer_ranges(field, maximum):
    for invalid in (True, -1, maximum + 1):
        with pytest.raises(ValueError, match=field):
            RequestConfig.parse({**REQUEST, field: invalid})


@pytest.mark.parametrize("field", list(REQUEST))
def test_config_requires_each_field(field):
    missing = dict(REQUEST)
    missing.pop(field)
    with pytest.raises(ValueError, match=field):
        RequestConfig.parse(missing)


@pytest.mark.parametrize("body", [None, [], 1, "object", True])
def test_config_requires_object(body):
    with pytest.raises(ValueError, match="object"):
        RequestConfig.parse(body)


def test_captured_numeric_values():
    payload = measurement_json(captured_outcome(captured_result()))
    expected = {
        "lux": 2326.6259765625,
        "cct": 5561.96484375,
        "ra": 93.1904296875,
        "rf": 93.01303100585938,
        "rg": 102.90036010742188,
        "ssi_t": 48.818260192871094,
        "ssi_d": 73.9568099975586,
        "tlci": 98.6311264038086,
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
    assert payload["result_valid"] is True
    assert payload["cci"] == -0.9495697021484375
    assert payload["lim_flag"] == 0
    assert payload["has_ssi1"] is False
    assert payload["has_ssi2"] is False
    assert payload["has_tlmf"] is False
    assert len(payload["ri"]) == 15
    assert len(payload["spec1nm"]) == 401
    assert len(payload["spec5nm"]) == 81
    assert len(payload["hue_bins"]) == 16
    assert set(payload["hue_bins"][0]) == {
        "refer_x",
        "refer_y",
        "test_x",
        "test_y",
    }
    json.dumps(payload, allow_nan=False)


def test_low_light_packet_values_survive_json():
    meas = MeasurementResult(ret_under_1)
    payload = measurement_json(captured_outcome(meas))
    assert (
        meas.Illuminance.Lux
        == payload["lux"]
        == struct.unpack_from(">f", ret_under_1, 271)[0]
    )
    assert payload["spec1nm"] == list(
        struct.unpack_from(">401f", ret_under_1, 753)
    )
    assert payload["spec5nm"] == list(
        struct.unpack_from(">81f", ret_under_1, 428)
    )
    assert payload["ri"] == meas.ColorRenditionIndexes.Ri
    assert payload["lim_flag"] == 1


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
        measurement_json(captured_outcome(meas))
    meas = captured_result()
    meas.Extended.hue_bins.pop()
    with pytest.raises(ValueError, match="16"):
        measurement_json(captured_outcome(meas))
