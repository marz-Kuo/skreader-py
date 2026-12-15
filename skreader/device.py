"""
Seconic USB device handler class.

Based on original C-7000 SDK from Sekonic.
"""

import logging
import time
from dataclasses import dataclass
from types import TracebackType
from typing import Optional, Tuple, Type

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
from .conv import ParseFloat
from .extended import ExtendedResult
from .measurement import MeasurementResult
from .usbadapter import remaining_ms

SK_VENDOR_ID = 0x0A41  # SEKONIC
SK_PRODUCT_ID = 0x7003  # SPECTROMASTER


RESP_OK = bytes([6, 48])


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
class Capabilities:
    has_ambient: bool = False
    has_config_readback: bool = False
    has_extended: bool = False
    has_cci: bool = False


def capabilities_for(model: str, firmware: int) -> Capabilities:
    if (model, firmware) == ("C-7000", 26):
        return Capabilities(True, True, True)
    if (model, firmware) == ("C-800", 13):
        return Capabilities(has_ambient=True, has_extended=True, has_cci=True)
    return Capabilities()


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


class Device:
    device: usbadapter.Device
    out_endpoint: usbadapter.Endpoint

    model_name: str
    fw_version: int

    meas_config: MeasConfig

    is_connected: bool

    def __init__(
        self,
        deadline: Optional[float] = None,
        location: Optional[Tuple[int, int]] = None,
    ) -> None:
        self.device = None
        self.out_endpoint = None
        self.is_connected = False
        self.model_name = ""
        self.fw_version = 0
        self.meas_config = MeasConfig()
        self.has_valid_config = False
        self.deadline = deadline
        self.location = location
        try:
            self.init_usb()
            self.model_name = self.cmd_get_device_model_name()
            self.fw_version = self.cmd_get_device_fw_version()
            self.is_connected = True
        except BaseException:
            try:
                self.close()
            except Exception:
                logging.exception("USB cleanup failed during initialization")
            raise

    def __str__(self) -> str:
        if not self.is_connected:
            return "Not connected"
        if self.device is None:
            return "Device not found"
        return (
            f"{self.device.manufacturer} "
            f"{self.model_name} "
            f"FW v{self.fw_version}"
        )

    def init_usb(self) -> None:
        try:
            self.device = usbadapter.get_usb_device(
                SK_VENDOR_ID, SK_PRODUCT_ID, self.location
            )
        except usbadapter.NoBackendError as e:
            self.is_connected = False
            raise DeviceNotFoundError(str(e)) from e
        except usbadapter.USBError as e:
            raise TransportError(str(e)) from e

        if self.device is None:
            self.is_connected = False
            raise DeviceNotFoundError

        try:
            self.out_endpoint = usbadapter.get_usb_out_endpoint(self.device)
        except usbadapter.USBError as e:
            raise TransportError(str(e)) from e
        if self.out_endpoint is None:
            self.is_connected = False
            raise USBEndpointNotFoundError

    @property
    def found(self) -> bool:
        return self.device is not None

    def close(self) -> None:
        instrument = self.device
        self.device = None
        self.out_endpoint = None
        self.is_connected = False
        self.has_valid_config = False
        self.model_name = ""
        self.fw_version = 0
        self.meas_config = MeasConfig()
        self.deadline = None
        if instrument is not None:
            usbadapter.dispose_resources(instrument)

    def release(self) -> None:
        try:
            if self.device is not None:
                self.deadline = time.monotonic() + 1
                self.cmd_set_remote_mode_off()
        finally:
            self.close()

    def __enter__(self) -> "Device":
        return self

    def __exit__(
        self,
        exc_type: Optional[Type[BaseException]],
        exc: Optional[BaseException],
        traceback: Optional[TracebackType],
    ) -> None:
        try:
            self.release()
        except Exception:
            if exc is None:
                raise
            logging.exception("Device cleanup failed after acquisition error")

    def run_cmd_or_error(self, cmd: str, errmsg: str) -> bytes:
        if self.device is None or self.out_endpoint is None:
            raise TransportError("Device is closed; reconnect explicitly")
        deadline = self.deadline
        if deadline is None:
            deadline = time.monotonic() + 10
        try:
            usbadapter.usb_write(self.out_endpoint, cmd, remaining_ms(deadline))
            resp = usbadapter.usb_read(
                self.device, timeout=remaining_ms(deadline)
            )
            if resp != RESP_OK:
                raise CommandError(f"{errmsg}: invalid ACK {resp.hex()}")
            return usbadapter.usb_read(
                self.device, timeout=remaining_ms(deadline)
            )
        except usbadapter.USBError as e:
            try:
                self.close()
            except Exception:
                logging.exception("USB cleanup failed after transport error")
            if isinstance(e, usbadapter.USBTimeoutError):
                raise TransportError(errmsg + " (timed out)") from e
            raise TransportError(errmsg + f" ({str(e)})") from e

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

        return DeviceInfo(
            status=status,
            remote=remote,
            button=button,
            ring=ring,
        )

    def cmd_set_remote_mode_on(self) -> None:
        self.run_cmd_or_error("RT1", errmsg="cmd_set_remote_mode_on")

    def cmd_set_remote_mode_off(self) -> None:
        self.run_cmd_or_error("RT0", errmsg="cmd_set_remote_mode_off")

    def cmd_set_measurement_configuration(self) -> None:
        self.has_valid_config = False
        if (self.model_name, self.fw_version) == ("C-800", 13):
            self.cmd_check_ambient_configuration()
            return
        if self.model_name != "C-7000":
            return

        # set FIELD_OF_VIEW
        self.run_cmd_or_error(
            f"AGw,{self.meas_config.field_of_view.value}",
            errmsg="cmd_set_measurement_configuration (FIELD_OF_VIEW)",
        )

        # set SKF_MEASURING_MODE
        self.run_cmd_or_error(
            f"MMw,{self.meas_config.measuring_mode.value}",
            errmsg="cmd_set_measurement_configuration (MEASURING_MODE)",
        )

        # set SKF_EXPOSURE_TIME
        self.run_cmd_or_error(
            f"AMw,{self.meas_config.exposure_time.value}",
            errmsg="md_set_measurement_configuration (EXPOSURE_TIME)",
        )

        if (
            self.fw_version > 25
            and self.meas_config.measuring_mode != SKF_MEASURING_MODE.AMBIENT
            and self.meas_config.shutter_speed is not None
        ):
            # set SKF_SHUTTER_SPEED
            self.run_cmd_or_error(
                f"SSw,0,{self.meas_config.shutter_speed.value}",
                errmsg="cmd_set_measurement_configuration (SHUTTER_SPEED)",
            )

        self.has_valid_config = True
        if capabilities_for(
            self.model_name, self.fw_version
        ).has_config_readback:
            self.has_valid_config = False
            expected = {
                "MM": self.meas_config.measuring_mode.value,
                "AG": self.meas_config.field_of_view.value,
                "AM": self.meas_config.exposure_time.value,
            }
            for cmd, value in expected.items():
                if self.cmd_read_setting(cmd) != value:
                    raise CommandError(f"{cmd} configuration readback mismatch")
            self.has_valid_config = True

    def cmd_check_ambient_configuration(self) -> None:
        self.has_valid_config = False
        cfg = self.meas_config
        if cfg.measuring_mode != SKF_MEASURING_MODE.AMBIENT:
            raise CommandError("Only ambient measurements are supported")
        if cfg.field_of_view != SKF_FIELD_OF_VIEW._2DEG:
            raise CommandError(
                f"fieldOfView is unverified on {self.model_name}"
            )
        if cfg.exposure_time != SKF_EXPOSURE_TIME.AUTO:
            raise CommandError(
                f"exposureTime is unverified on {self.model_name}"
            )
        if self.cmd_read_setting("MM") != SKF_MEASURING_MODE.AMBIENT.value:
            raise CommandError(
                f"Select ambient mode locally on {self.model_name}"
            )
        self.has_valid_config = True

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
        data = self.run_cmd_or_error("NR", errmsg="cmd_get_measuring_result")
        try:
            meas = MeasurementResult(data)
            caps = capabilities_for(self.model_name, self.fw_version)
            if caps.has_cci:
                meas.CCi = f"{ParseFloat(data, 168):.1f}"
            if caps.has_extended:
                reply = self.run_cmd_or_error("NE", "Read extended result")
                meas.Extended = ExtendedResult.parse(reply, meas)
            return meas
        except ValueError as e:
            raise PayloadError("cmd_get_measuring_result: " + str(e)) from e
