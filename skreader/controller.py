"""
Seconic spectrometer controller class.

This is the main library class used to interface with the Sekonic device.
"""

from __future__ import annotations

import logging
import time
from types import TracebackType
from typing import Optional, Tuple, Type

from .const import (
    SKF_MEASURING_MODE,
    SKF_STATUS_BUTTON,
    SKF_STATUS_DEVICE,
    SKF_STATUS_RING,
)
from .device import (
    CommandError,
    Device,
    DeviceInfo,
    DeviceNotFoundError,
    USBEndpointNotFoundError,
)
from .measurement import MeasurementResult
from .testdata import ret_ok as FAKE_MEASUREMENT
from .usbadapter import remaining_ms

FAKE_MEASUREMENT_DELAY_SEC = 0.1

MAX_CONN_WAIT_TIME_SEC = 5
CONN_WAIT_STEP_SEC = 0.05

MAX_MEAS_WAIT_TIME_SEC = 20
MEAS_WAIT_STEP_SEC = 0.05

READY_STATUSES = (
    SKF_STATUS_DEVICE.IDLE,
    SKF_STATUS_DEVICE.IDLE_OUT_MEAS,
)


def check_status(info: DeviceInfo) -> None:
    if info.status == SKF_STATUS_DEVICE.ERROR_HW:
        raise CommandError("Device reported a hardware error")
    if info.status == SKF_STATUS_DEVICE.BUSY_FLASH_STANDBY:
        raise CommandError("Only ambient measurements are supported")


def wait_measurement(device: Device, poll_sec: float = 0.05) -> DeviceInfo:
    while True:
        remaining = remaining_ms(device.deadline)
        time.sleep(min(poll_sec, remaining / 1000))
        remaining_ms(device.deadline)
        info = device.cmd_get_device_info()
        check_status(info)
        if info.status in READY_STATUSES:
            return info
        if info.status != SKF_STATUS_DEVICE.BUSY_MEASURING:
            raise CommandError(f"Measurement interrupted: {info.status.name}")


class SekonicError(Exception):
    pass


class Sekonic:
    device: Device | None = None

    def __init__(self, location: Optional[Tuple[int, int]] = None) -> None:
        self.device = None
        self.deadline: Optional[float] = None
        self.location = location

    def measure(self, use_fake_data: bool = False) -> MeasurementResult:
        """
        Runs one measurement on the connected Sekonic device.
        Raises SekonicError if device is not ready.
        """
        if use_fake_data:
            time.sleep(FAKE_MEASUREMENT_DELAY_SEC)

            return MeasurementResult(FAKE_MEASUREMENT)

        self.deadline = time.monotonic() + 30
        has_failed = True
        try:
            self.ensure_connection()
            assert self.device is not None
            self.device.deadline = self.deadline
            try:
                self.device.cmd_set_remote_mode_on()
                cfg = self.device.meas_config
                if cfg.measuring_mode != SKF_MEASURING_MODE.AMBIENT:
                    raise CommandError(
                        "Only ambient measurements are supported"
                    )
                self.device.cmd_set_measurement_configuration()
            except CommandError as e:
                raise SekonicError(f"Error setting up device: {e}") from e
            try:
                self.device.cmd_start_measuring()
                self.wait_measurement_result()
                meas = self.device.cmd_get_measuring_result()
            except CommandError as e:
                raise SekonicError(f"Error getting measurement: {e}") from e
            has_failed = False
            return meas
        except TimeoutError as e:
            raise SekonicError("Measurement execution deadline exceeded") from e
        finally:
            try:
                self.close()
            except Exception:
                if not has_failed:
                    raise
                logging.exception(
                    "Device cleanup failed after acquisition error"
                )
            finally:
                self.deadline = None

    def info(self) -> DeviceInfo:
        """
        Returns information about the connected Sekonic device.
        Raises SekonicError if device is not ready.
        """
        if self.device is None:
            self.connect()

        if self.device is None:
            raise SekonicError("Sekonic device not connected")

        try:
            self.device.deadline = self.deadline
            info = self.device.cmd_get_device_info()
        except CommandError as e:
            try:
                self.close()
            except Exception:
                logging.exception("Device cleanup failed after info error")
            raise SekonicError(f"Error getting device info: {e}") from e

        return info

    def ensure_connection(self) -> None:
        """
        Ensures that the Sekonic device is connected.
        Raises SekonicError if device is not ready.
        """
        if self.device is None:
            self.connect()

        if self.device is None:
            raise SekonicError("Sekonic device not connected")

        try:
            self.device.deadline = self.deadline
            self.wait_until_ready()
        except Exception as e:
            try:
                self.close()
            except Exception:
                logging.exception("Device cleanup failed after readiness error")
            if isinstance(e, SekonicError):
                raise
            raise SekonicError(f"{type(e)}: {e}") from e

    def connect(self) -> None:
        """
        Connect to the sole matching USB instrument.
        """
        try:
            if self.device is not None:
                return
            self.device = Device(deadline=self.deadline, location=self.location)
        except DeviceNotFoundError as e:
            raise SekonicError(
                "SEKONIC not found" + (f": {e}" if str(e) else "")
            ) from e
        except USBEndpointNotFoundError as e:
            raise SekonicError(f"USB connection failed: {e}") from e
        except CommandError as e:
            raise SekonicError(f"USB initialization failed: {e}") from e

    def close(self) -> None:
        """
        Close connection to Sekonic device.
        Also switches off remote mode.
        """
        if self.device is None:
            return

        instrument = self.device
        self.device = None
        try:
            instrument.deadline = time.monotonic() + 1
            instrument.cmd_set_remote_mode_off()
        finally:
            instrument.close()

    def __enter__(self) -> Sekonic:
        return self

    def __exit__(
        self,
        exc_type: Optional[Type[BaseException]],
        exc: Optional[BaseException],
        traceback: Optional[TracebackType],
    ) -> None:
        try:
            self.close()
        except Exception:
            if exc is None:
                raise
            logging.exception("Device cleanup failed after SDK error")

    def wait_until_ready(self) -> None:
        """
        Waits for device to be ready for next measurement.
        """
        if self.device is None:
            raise SekonicError("Sekonic device not connected")

        deadline = time.monotonic() + MAX_CONN_WAIT_TIME_SEC
        if self.deadline is not None:
            deadline = min(deadline, self.deadline)
        self.device.deadline = deadline
        while time.monotonic() < deadline:
            try:
                info = self.device.cmd_get_device_info()
            except CommandError as e:
                raise SekonicError(f"Error getting device info: {e}") from e
            check_status(info)

            if info.ring != SKF_STATUS_RING.LOW:
                raise SekonicError("Ring is not set to LOW position!")

            if info.button == SKF_STATUS_BUTTON.MEASURING:
                raise SekonicError("Measuring button is pressed!")

            if info.status in READY_STATUSES:
                return
            time.sleep(min(CONN_WAIT_STEP_SEC, remaining_ms(deadline) / 1000))
        raise SekonicError("Max connect time exceeded.")

    def wait_measurement_result(self) -> None:
        """
        Waits until device is finished measurement.
        """
        if self.device is None:
            raise SekonicError("Sekonic device not connected")

        deadline = time.monotonic() + MAX_MEAS_WAIT_TIME_SEC
        if self.deadline is not None:
            deadline = self.deadline
        self.device.deadline = deadline
        try:
            wait_measurement(self.device, MEAS_WAIT_STEP_SEC)
        except TimeoutError as e:
            raise SekonicError("Max wait time exceeded.") from e

    @property
    def model_name(self) -> str:
        if self.device is None:
            return ""
        return self.device.model_name

    @property
    def fw_version(self) -> int:
        if self.device is None:
            return 0
        return self.device.fw_version

    def __str__(self) -> str:
        if self.device is None:
            return "Not connected"

        return str(self.device)
