"""Run with: uvicorn skreader.service.app:app --host 127.0.0.1 --port 8080."""

import logging
import os
from contextlib import asynccontextmanager
from typing import Any, AsyncIterator, Optional, Tuple

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from .codec import NO_RESULT, RequestConfig, envelope
from .instrument import Instrument
from .manager import DeviceManager


def usb_location() -> Optional[Tuple[int, int]]:
    bus = os.environ.get("SKREADER_USB_BUS")
    address = os.environ.get("SKREADER_USB_ADDRESS")
    if bus is None and address is None:
        return None
    if bus is None or address is None:
        raise ValueError("Set both SKREADER_USB_BUS and SKREADER_USB_ADDRESS")
    return int(bus), int(address)


def create_app(manager: Optional[DeviceManager] = None) -> FastAPI:
    if manager is None:
        location = usb_location()
        manager = DeviceManager(lambda: Instrument(location))

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        assert manager is not None
        try:
            manager.start()
            yield
        finally:
            manager.stop()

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
    return JSONResponse(envelope(-1, "invalid request body: " + str(exc)))


async def unexpected_error(request: Request, exc: Exception) -> JSONResponse:
    logging.getLogger(__name__).error(
        "Unexpected HTTP failure", exc_info=(type(exc), exc, exc.__traceback__)
    )
    return JSONResponse(envelope(NO_RESULT, "internal service error"))


async def submit(request: Request) -> dict[str, Any]:
    try:
        cfg = RequestConfig.parse(await request.json())
    except ValueError as exc:
        return envelope(-1, "invalid request body: " + str(exc))
    manager: DeviceManager = request.app.state.manager
    return manager.submit(cfg)


def result(request: Request, job_id: str) -> dict[str, Any]:
    manager: DeviceManager = request.app.state.manager
    return manager.result(job_id)


def button_result(request: Request) -> dict[str, Any]:
    manager: DeviceManager = request.app.state.manager
    return manager.button_result()


def status(request: Request) -> dict[str, Any]:
    manager: DeviceManager = request.app.state.manager
    return envelope(0, "ok", manager.status())


app = create_app()
