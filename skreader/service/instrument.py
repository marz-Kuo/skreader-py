"""Worker-owned USB session; request handlers never call this module."""

import time
from dataclasses import asdict
from typing import Any, Optional, Tuple

from skreader.const import SKF_STATUS_DEVICE, SKF_STATUS_RING
from skreader.controller import READY_STATUSES, check_status, wait_measurement
from skreader.device import CommandError, Device, DeviceInfo, capabilities_for

from .codec import RequestConfig, ResultContext, measurement_json


class Instrument:
    def __init__(self, location: Optional[Tuple[int, int]] = None) -> None:
        self.device: Optional[Device] = None
        self.location = location

    def connect(self) -> dict[str, Any]:
        self.device = Device(
            deadline=time.monotonic() + 5, location=self.location
        )
        caps = capabilities_for(self.device.model_name, self.device.fw_version)
        if not caps.has_ambient:
            raise CommandError(
                f"Unqualified ambient model/firmware: "
                f"{self.device.model_name} {self.device.fw_version}"
            )
        self.device.cmd_set_remote_mode_on()
        return {
            "model": self.device.model_name,
            "firmware": self.device.fw_version,
            "capabilities": asdict(caps),
        }

    def poll(self) -> DeviceInfo:
        assert self.device is not None
        self.device.deadline = time.monotonic() + 2
        return self.device.cmd_get_device_info()

    def acquire(
        self, cfg: Optional[RequestConfig], info: DeviceInfo
    ) -> dict[str, Any]:
        device = self.device
        assert device is not None
        device.deadline = time.monotonic() + 30
        check_status(info)
        if info.ring != SKF_STATUS_RING.LOW:
            raise CommandError("Set the device ring to LOW before measuring")
        if cfg is not None:
            if cfg.measuring_mode != 0:
                raise CommandError("Only ambient measurements are supported")
            device.meas_config = cfg.sdk_config()
            device.cmd_set_measurement_configuration()
        else:
            # Button measurements preserve all local settings.
            if device.cmd_read_setting("MM") != 0:
                raise CommandError("Only ambient measurements are supported")
        if info.status in READY_STATUSES:
            device.cmd_start_measuring()
        elif cfg is not None or info.status != SKF_STATUS_DEVICE.BUSY_MEASURING:
            raise CommandError(f"Device is not ready: {info.status.name}")
        finished = wait_measurement(device)
        meas = device.cmd_get_measuring_result()
        context = ResultContext(
            device.model_name,
            device.fw_version,
            finished,
            int(time.time() * 1000),
        )
        return measurement_json(meas, context)

    def close(self) -> None:
        device = self.device
        self.device = None
        if device is not None:
            device.release()
