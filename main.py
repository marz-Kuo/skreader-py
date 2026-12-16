"""Run from the project root with fastapi dev or python main.py."""

import argparse
from contextlib import asynccontextmanager
from typing import AsyncGenerator

import uvicorn
from fastapi import FastAPI

from skreader.service.app import create_app
from skreader.service.manager import DeviceManager


@asynccontextmanager
async def lifespan(application: FastAPI) -> AsyncGenerator[None, None]:
    manager: DeviceManager = application.state.manager
    try:
        manager.start()
        yield
    finally:
        manager.stop()


app = create_app(DeviceManager(), lifespan=lifespan)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Run the skreader HTTP service"
    )
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8080)
    args = parser.parse_args()

    manager = DeviceManager()
    application = create_app(manager)
    try:
        manager.start()
        uvicorn.run(
            application,
            host=args.host,
            port=args.port,
            workers=1,
            loop="asyncio",
            http="h11",
            ws="none",
            lifespan="on",
        )
    finally:
        manager.stop()


if __name__ == "__main__":
    main()
