"""HTTP routes for the worker owned by the service entry point."""

import logging
from enum import Enum
from typing import Any, AsyncContextManager, Callable, Optional

from fastapi import Body, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from skreader.device import DeviceNotFoundError

from .codec import RequestConfig, measurement_json
from .manager import DeviceManager, JobState, Outcome, QueueFullError


class ResponseCode(Enum):
    OK = 0
    PENDING = 1
    RUNNING = 2
    UNKNOWN_ID = 3
    QUEUE_FULL = 4
    INVALID_REQUEST = -1
    NO_RESULT = -2
    NO_DEVICE = 539033602


def envelope(
    code: ResponseCode, message: str, payload: Any = None
) -> dict[str, Any]:
    return {"code": code.value, "message": message, "data": payload}


def outcome_response(outcome: Outcome) -> dict[str, Any]:
    if outcome.state in (JobState.PENDING, JobState.RUNNING):
        return envelope(ResponseCode[outcome.state.name], outcome.state.value)
    if outcome.state == JobState.FAILED:
        return envelope(ResponseCode.NO_RESULT, outcome.error)
    try:
        payload = measurement_json(outcome)
    except ValueError as exc:
        print(f"[service] Measurement serialization failed: {exc}", flush=True)
        return envelope(ResponseCode.NO_RESULT, str(exc))
    return envelope(ResponseCode.OK, "ok", payload)


def create_app(
    manager: DeviceManager,
    lifespan: Optional[Callable[[FastAPI], AsyncContextManager[None]]] = None,
) -> FastAPI:
    application = FastAPI(lifespan=lifespan)
    application.state.manager = manager
    application.add_exception_handler(RequestValidationError, validation_error)
    application.add_exception_handler(Exception, unexpected_error)
    application.add_api_route("/measure", submit, methods=["POST"])
    application.add_api_route("/measure/{job_id}", result, methods=["GET"])
    application.add_api_route("/button-measure", button_result, methods=["GET"])
    application.add_api_route("/status", status, methods=["GET"])
    return application


async def validation_error(request: Request, exc: Exception) -> JSONResponse:
    print(
        f"[service] Invalid request: {request.method} {request.url.path}",
        flush=True,
    )
    return JSONResponse(
        envelope(
            ResponseCode.INVALID_REQUEST, "invalid request body: " + str(exc)
        )
    )


async def unexpected_error(request: Request, exc: Exception) -> JSONResponse:
    logging.getLogger(__name__).error(
        "Unexpected HTTP failure", exc_info=(type(exc), exc, exc.__traceback__)
    )
    return JSONResponse(
        envelope(ResponseCode.NO_RESULT, "internal service error")
    )


def submit(request: Request, body: Any = Body(default=None)) -> dict[str, Any]:
    try:
        cfg = RequestConfig.parse(body)
    except ValueError as exc:
        print(f"[service] Measurement request rejected: {exc}", flush=True)
        return envelope(
            ResponseCode.INVALID_REQUEST, "invalid request body: " + str(exc)
        )
    manager: DeviceManager = request.app.state.manager
    try:
        job_id = manager.submit(cfg.sdk_config())
    except DeviceNotFoundError as exc:
        print(f"[service] Measurement request rejected: {exc}", flush=True)
        return envelope(ResponseCode.NO_DEVICE, str(exc))
    except QueueFullError as exc:
        print(f"[service] Measurement request rejected: {exc}", flush=True)
        return envelope(ResponseCode.QUEUE_FULL, str(exc))
    return envelope(ResponseCode.OK, "ok", {"id": job_id})


def result(request: Request, job_id: str) -> dict[str, Any]:
    manager: DeviceManager = request.app.state.manager
    try:
        outcome = manager.result(job_id)
    except KeyError:
        return envelope(ResponseCode.UNKNOWN_ID, "unknown measure id")
    return outcome_response(outcome)


def button_result(request: Request) -> dict[str, Any]:
    manager: DeviceManager = request.app.state.manager
    return outcome_response(manager.button_result())


def status(request: Request) -> dict[str, Any]:
    manager: DeviceManager = request.app.state.manager
    return envelope(ResponseCode.OK, "ok", manager.status())
