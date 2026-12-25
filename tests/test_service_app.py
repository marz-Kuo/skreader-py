"""Route envelopes without accessing USB."""

from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient
from tests.device_testing import REQUEST, captured_outcome, captured_result

from skreader.device import DeviceNotFoundError
from skreader.service.app import ResponseCode, create_app, envelope
from skreader.service.codec import RequestConfig, measurement_json
from skreader.service.manager import JobState, Outcome, QueueFullError


@pytest.fixture
def client():
    manager = MagicMock()
    manager.submit.return_value = "accepted"
    manager.result.return_value = Outcome(JobState.PENDING)
    manager.button_result.return_value = Outcome(JobState.PENDING)
    manager.status.return_value = {"connected": True, "firmware": 13}
    with TestClient(create_app(manager)) as connection:
        yield connection, manager
    manager.start.assert_not_called()
    manager.stop.assert_not_called()


@pytest.mark.parametrize(
    "body",
    [
        "",
        "{",
        "null",
        "[]",
        "true",
        '{"measuring_mode":true}',
        '{"measuring_mode":NaN}',
        '{"measuring_mode":Infinity}',
    ],
)
def test_bad_bodies_keep_proxy_envelope_and_http_200(client, body):
    connection, manager = client
    response = connection.post("/measure", content=body)
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/json"
    payload = response.json()
    assert payload["code"] == -1
    assert payload["message"].startswith("invalid request body: ")
    assert payload["data"] is None
    manager.submit.assert_not_called()


def test_routes_keep_exact_envelopes_and_ignored_fields(client):
    connection, manager = client
    response = connection.post(
        "/measure", json={**REQUEST, "measuring_method": {"ignored": True}}
    )
    assert response.json() == envelope(
        ResponseCode.OK, "ok", {"id": "accepted"}
    )
    manager.submit.assert_called_once_with(
        RequestConfig(0, 0, 0, 1).sdk_config()
    )
    assert connection.get("/measure/accepted").json() == envelope(
        ResponseCode.PENDING, "pending"
    )
    manager.result.assert_called_once_with("accepted")
    assert connection.get("/button-measure").json() == envelope(
        ResponseCode.PENDING, "pending"
    )
    assert connection.get("/status").json() == envelope(
        ResponseCode.OK, "ok", manager.status.return_value
    )


@pytest.mark.parametrize(
    "failure, code",
    [
        (DeviceNotFoundError("device not connected"), 539033602),
        (QueueFullError("measurement queue full"), 4),
    ],
)
def test_submit_errors_use_http_response_codes(client, failure, code):
    connection, manager = client
    manager.submit.side_effect = failure
    response = connection.post("/measure", json=REQUEST)
    assert response.status_code == 200
    assert response.json() == {
        "code": code,
        "message": str(failure),
        "data": None,
    }


def test_unknown_job_uses_http_response_code(client):
    connection, manager = client
    manager.result.side_effect = KeyError("missing")
    response = connection.get("/measure/missing")
    assert response.status_code == 200
    assert response.json() == {
        "code": 3,
        "message": "unknown measure id",
        "data": None,
    }


@pytest.mark.parametrize(
    "case",
    [
        (
            "/measure/accepted",
            JobState.PENDING,
            1,
            "pending",
        ),
        (
            "/measure/accepted",
            JobState.RUNNING,
            2,
            "running",
        ),
        (
            "/button-measure",
            JobState.PENDING,
            1,
            "pending",
        ),
        (
            "/button-measure",
            JobState.RUNNING,
            2,
            "running",
        ),
        (
            "/measure/accepted",
            JobState.FAILED,
            -2,
            "acquisition failed",
        ),
        (
            "/button-measure",
            JobState.FAILED,
            -2,
            "acquisition failed",
        ),
    ],
)
def test_job_states_use_shared_messages(client, case):
    connection, manager = client
    path, state, code, message = case
    outcome = Outcome(state, error="acquisition failed")
    if path == "/measure/accepted":
        manager.result.return_value = outcome
    else:
        manager.button_result.return_value = outcome
    response = connection.get(path)
    assert response.status_code == 200
    assert response.json() == {"code": code, "message": message, "data": None}


@pytest.mark.parametrize("path", ["/measure/accepted", "/button-measure"])
def test_app_serializes_raw_reading_with_acquisition_metadata(client, path):
    connection, manager = client
    meas = captured_result()
    outcome = captured_outcome(meas)
    manager.result.return_value = outcome
    manager.button_result.return_value = outcome
    manager.status.return_value = {"model": "C-7000", "firmware": 26}
    expected = {
        "code": 0,
        "message": "ok",
        "data": measurement_json(outcome),
    }
    assert connection.get(path).json() == expected
    assert connection.get(path).json() == expected
    manager.status.assert_not_called()


@pytest.mark.parametrize("path", ["/measure/accepted", "/button-measure"])
def test_serialization_failure_keeps_raw_result_and_returns_http_error(
    client, path
):
    connection, manager = client
    meas = captured_result()
    meas.Illuminance.Lux = float("nan")
    outcome = captured_outcome(meas)
    manager.result.return_value = outcome
    manager.button_result.return_value = outcome
    response = connection.get(path)
    assert response.status_code == 200
    assert response.json() == {
        "code": -2,
        "message": "Non-finite measurement value",
        "data": None,
    }
    assert outcome.state == JobState.SUCCEEDED


def test_unexpected_errors_use_generic_envelope():
    manager = MagicMock()
    manager.result.side_effect = RuntimeError("internal details")
    with TestClient(
        create_app(manager), raise_server_exceptions=False
    ) as client:
        response = client.get("/measure/accepted")
    assert response.status_code == 200
    assert response.json() == envelope(
        ResponseCode.NO_RESULT, "internal service error"
    )
