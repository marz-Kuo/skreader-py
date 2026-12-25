"""
SEKONIC USB sessions and ambient measurement acquisition.

Based on original C-7000 SDK from Sekonic.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, replace
from types import TracebackType
from typing import Optional, Type

from . import usbadapter
from .const import (
    SKF_EXPOSURE_TIME,
    SKF_FIELD_OF_VIEW,
    SKF_MEASURING_MODE,
    SKF_REMOTE,
    SKF_SHUTTER_SPEED,
    SKF_STATUS_BUTTON,
    SKF_STATUS_DEVICE,
    SKF_STATUS_RING,
)
from .extended import ExtendedResult
from .measurement import MeasurementResult

SK_VENDOR_ID = 0x0A41  # SEKONIC
SK_PRODUCT_ID = 0x7003  # SPECTROMASTER


RESP_OK = bytes([6, 48])
NAK_ERRORS = {
    b"\x151": "command error",
    b"\x152": "parameter error",
    b"\x153": "unsupported model",
    b"\x154": "unsupported command",
}
MEASUREMENT_TIMEOUT_SEC = 30
MEASUREMENT_POLL_SEC = 0.05

READY_STATUSES = (
    SKF_STATUS_DEVICE.IDLE,
    SKF_STATUS_DEVICE.IDLE_OUT_MEAS,
)


class DeviceNotFoundError(Exception):
    pass


class USBEndpointNotFoundError(Exception):
    pass


class CommandError(Exception):
    pass


class TransportError(CommandError):
    pass


class PayloadError(CommandError):
    pass


@dataclass(frozen=True)
class MeasConfig:
    # the default values are optimal for automated measurement
    measuring_mode: SKF_MEASURING_MODE = SKF_MEASURING_MODE.AMBIENT
    field_of_view: SKF_FIELD_OF_VIEW = SKF_FIELD_OF_VIEW._2DEG
    exposure_time: SKF_EXPOSURE_TIME = SKF_EXPOSURE_TIME.AUTO
    shutter_speed: Optional[SKF_SHUTTER_SPEED] = None


@dataclass
class DeviceInfo:
    status: SKF_STATUS_DEVICE
    remote: SKF_REMOTE
    button: SKF_STATUS_BUTTON
    ring: SKF_STATUS_RING


def check_status(info: DeviceInfo) -> None:
    if info.status == SKF_STATUS_DEVICE.ERROR_HW:
        raise CommandError("Device reported a hardware error")
    if info.status == SKF_STATUS_DEVICE.BUSY_FLASH_STANDBY:
        raise CommandError("Only ambient measurements are supported")


def wait_measurement(device: Device) -> DeviceInfo:
    deadline = time.monotonic() + MEASUREMENT_TIMEOUT_SEC
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("Measurement execution deadline exceeded")
        time.sleep(min(MEASUREMENT_POLL_SEC, remaining))
        info = device.cmd_get_device_info()
        check_status(info)
        if info.status in READY_STATUSES:
            return info
        if info.status != SKF_STATUS_DEVICE.BUSY_MEASURING:
            raise CommandError(f"Measurement interrupted: {info.status.name}")


class Device:
    """Open one remote session on construction; close it when finished."""

    device: usbadapter.Device
    out_endpoint: usbadapter.Endpoint

    model_name: str
    fw_version: int

    def __init__(self) -> None:
        self.device = None
        self.out_endpoint = None
        self.model_name = ""
        self.fw_version = 0
        self._info: Optional[DeviceInfo] = None
        should_release = False
        try:
            self.init_usb()
            self.model_name = self.cmd_get_device_model_name()
            if self.model_name not in ("C-7000", "C-800"):
                raise CommandError(f"Unsupported model: {self.model_name}")
            self.fw_version = self.cmd_get_device_fw_version()
            should_release = True
            self.cmd_set_remote_mode_on()
        except BaseException:
            try:
                if should_release:
                    self.close()
                else:
                    self._dispose_usb()
            except Exception:
                logging.exception("USB cleanup failed during initialization")
            raise

    def __str__(self) -> str:
        if not self.is_connected:
            return "Not connected"
        return (
            f"{self.device.manufacturer} "
            f"{self.model_name} "
            f"FW v{self.fw_version}"
        )

    def init_usb(self) -> None:
        try:
            self.device = usbadapter.get_usb_device(SK_VENDOR_ID, SK_PRODUCT_ID)
        except usbadapter.NoBackendError as e:
            raise DeviceNotFoundError(str(e)) from e
        except usbadapter.USBError as e:
            raise TransportError(str(e)) from e

        if self.device is None:
            raise DeviceNotFoundError

        try:
            self.out_endpoint = usbadapter.get_usb_out_endpoint(self.device)
        except usbadapter.USBError as e:
            raise TransportError(str(e)) from e
        if self.out_endpoint is None:
            raise USBEndpointNotFoundError

    @property
    def is_connected(self) -> bool:
        return self.device is not None and self.out_endpoint is not None

    @property
    def ring(self) -> Optional[SKF_STATUS_RING]:
        info = self._info
        return info.ring if info is not None else None

    @property
    def is_measuring(self) -> bool:
        info = self._info
        return (
            info is not None and info.status == SKF_STATUS_DEVICE.BUSY_MEASURING
        )

    @property
    def found(self) -> bool:
        return self.device is not None

    def close(self) -> None:
        """Leave remote mode and dispose USB resources, even on failure."""
        try:
            if self.is_connected:
                self.cmd_set_remote_mode_off()
        finally:
            self._dispose_usb()

    def _dispose_usb(self) -> None:
        instrument = self.device
        self.device = None
        self.out_endpoint = None
        self.model_name = ""
        self.fw_version = 0
        self._info = None
        if instrument is not None:
            usbadapter.dispose_resources(instrument)

    def __enter__(self) -> "Device":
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
            logging.exception("Device cleanup failed after acquisition error")

    def run_cmd_or_error(self, cmd: str, errmsg: str) -> bytes:
        if self.device is None or self.out_endpoint is None:
            raise TransportError("Device is closed; reconnect explicitly")
        try:
            usbadapter.usb_write(self.out_endpoint, cmd)
            resp = usbadapter.usb_read(self.device)
            if resp in NAK_ERRORS:
                raise CommandError(
                    f"{errmsg}: NAK {resp.hex()} ({NAK_ERRORS[resp]})"
                )
            if resp != RESP_OK:
                raise CommandError(f"{errmsg}: invalid ACK {resp.hex()}")
            return usbadapter.usb_read(self.device)
        except usbadapter.USBError as e:
            try:
                self._dispose_usb()
            except Exception:
                logging.exception("USB cleanup failed after transport error")
            if isinstance(e, usbadapter.USBTimeoutError):
                raise TransportError(errmsg + " (timed out)") from e
            raise TransportError(errmsg + f" ({str(e)})") from e

    def acquire(
        self,
        cfg: Optional[MeasConfig] = None,
        info: Optional[DeviceInfo] = None,
    ) -> tuple[MeasurementResult, DeviceInfo]:
        """Return a reading and final status, keeping the remote session open.

        Pass cfg to start a new measurement and apply settings on C-7000.
        C-800 ignores cfg values and uses its local settings. Without cfg,
        allow a button measurement already running.
        Device command and timeout errors propagate to the session owner.
        """
        if not self.is_connected:
            raise TransportError("Device is closed; reconnect explicitly")
        if info is None:
            info = self.cmd_get_device_info()
        check_status(info)
        if info.ring != SKF_STATUS_RING.LOW:
            raise CommandError("Set the device ring to LOW before measuring")
        if cfg is not None and self.model_name == "C-7000":
            self.cmd_set_measurement_configuration(cfg)
        if info.status in READY_STATUSES:
            self.cmd_start_measuring()
        elif cfg is not None or info.status != SKF_STATUS_DEVICE.BUSY_MEASURING:
            raise CommandError(f"Device is not ready: {info.status.name}")
        finished = wait_measurement(self)
        return self.cmd_get_measuring_result(), finished

    def cmd_get_device_model_name(self) -> str:
        resp = self.run_cmd_or_error("MN", errmsg="cmd_get_device_model_name")
        if not resp.startswith(b"MN") or len(resp) < 6:
            raise PayloadError("Invalid model response")
        sret = "".join([chr(x) for x in resp[5:]])
        return sret.strip("\0")

    def cmd_get_device_fw_version(self) -> int:
        resp = self.run_cmd_or_error("FV", errmsg="cmd_get_device_fw_version")
        if not resp.startswith(b"FV") or not resp[13:15].isdigit():
            raise PayloadError("Invalid firmware response")
        # full response (chars):
        # FV@@@20,C36E,27,7881,11,B216,14,50CC,17,74EC
        # fw version chars at pos 13 and 14:
        #              27
        sret = "".join([chr(x) for x in resp[13:15]])
        return int(sret.strip("\0"))

    def cmd_get_device_info(self) -> DeviceInfo:
        data = self.run_cmd_or_error("ST", errmsg="cmd_get_device_info")
        if len(data) != 5 or not data.startswith(b"ST"):
            raise PayloadError("cmd_get_device_info: invalid status packet")

        sta_1 = data[2]
        sta_2 = data[3]
        key = data[4]

        status = SKF_STATUS_DEVICE.IDLE
        if sta_1 & 0x10 != 0:
            status = SKF_STATUS_DEVICE.ERROR_HW
        elif sta_1 & 1 != 0:
            if sta_2 & 1 != 0:
                status = SKF_STATUS_DEVICE.BUSY_INITIALIZING
            elif sta_2 & 4 != 0:
                status = SKF_STATUS_DEVICE.BUSY_DARK_CALIBRATION
            elif sta_2 & 0x10 != 0:
                status = SKF_STATUS_DEVICE.BUSY_FLASH_STANDBY
            elif sta_2 & 8 != 0:
                status = SKF_STATUS_DEVICE.BUSY_MEASURING
        elif sta_1 & 8 != 0:
            status = SKF_STATUS_DEVICE.IDLE_OUT_MEAS

        if (sta_1 & 2) == 0:
            remote = SKF_REMOTE.REMOTE_OFF
        else:
            remote = SKF_REMOTE.REMOTE_ON

        try:
            button = SKF_STATUS_BUTTON(key & 0x1F)
        except ValueError:
            button = SKF_STATUS_BUTTON.NONE

        try:
            ring = SKF_STATUS_RING((key & 0x60) >> 5)
        except ValueError:
            ring = SKF_STATUS_RING.UNPOSITIONED

        info = DeviceInfo(
            status=status,
            remote=remote,
            button=button,
            ring=ring,
        )
        self._info = replace(info)
        return info

    def cmd_set_remote_mode_on(self) -> None:
        self.run_cmd_or_error("RT1", errmsg="cmd_set_remote_mode_on")

    def cmd_set_remote_mode_off(self) -> None:
        self.run_cmd_or_error("RT0", errmsg="cmd_set_remote_mode_off")

    def cmd_set_measurement_configuration(self, cfg: MeasConfig) -> None:
        if self.model_name == "C-800":
            return
        if self.model_name != "C-7000":
            raise CommandError(f"Unsupported model: {self.model_name}")

        # set FIELD_OF_VIEW
        self.run_cmd_or_error(
            f"AGw,{cfg.field_of_view.value}",
            errmsg="cmd_set_measurement_configuration (FIELD_OF_VIEW)",
        )

        # set SKF_MEASURING_MODE
        self.run_cmd_or_error(
            f"MMw,{cfg.measuring_mode.value}",
            errmsg="cmd_set_measurement_configuration (MEASURING_MODE)",
        )

        # set SKF_EXPOSURE_TIME
        self.run_cmd_or_error(
            f"AMw,{cfg.exposure_time.value}",
            errmsg="md_set_measurement_configuration (EXPOSURE_TIME)",
        )

        if (
            self.fw_version > 25
            and cfg.measuring_mode != SKF_MEASURING_MODE.AMBIENT
            and cfg.shutter_speed is not None
        ):
            # set SKF_SHUTTER_SPEED
            self.run_cmd_or_error(
                f"SSw,0,{cfg.shutter_speed.value}",
                errmsg="cmd_set_measurement_configuration (SHUTTER_SPEED)",
            )

        expected = {
            "MM": cfg.measuring_mode.value,
            "AG": cfg.field_of_view.value,
            "AM": cfg.exposure_time.value,
        }
        for cmd, value in expected.items():
            if self.cmd_read_setting(cmd) != value:
                raise CommandError(f"{cmd} configuration readback mismatch")

    def cmd_read_setting(self, cmd: str) -> int:
        reply = self.run_cmd_or_error(cmd + "r", f"Read {cmd}")
        if (
            len(reply) != 6
            or reply[:3] != (cmd + "B").encode("ascii")
            or not reply[5:6].isdigit()
        ):
            raise PayloadError(f"Invalid {cmd} setting response")
        return int(reply[5:6])

    def cmd_start_measuring(self) -> None:
        self.run_cmd_or_error("RM0", errmsg="cmd_start_measuring")

    def cmd_get_measuring_result(self) -> MeasurementResult:
        packet = self.run_cmd_or_error("NR", errmsg="cmd_get_measuring_result")
        try:
            meas = MeasurementResult(packet)
            reply = self.run_cmd_or_error("NE", "Read extended result")
            meas.Extended = ExtendedResult.parse(reply)
            return meas
        except ValueError as e:
            raise PayloadError("cmd_get_measuring_result: " + str(e)) from e
