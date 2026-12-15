"""
USB driver interface.

(to avoid pyusb specific calls spread through the main code)
"""

import math
import time
from typing import Optional, Tuple

import usb.util
from usb.core import Device as Device
from usb.core import Endpoint as Endpoint
from usb.core import NoBackendError as _pyusbNoBackendError
from usb.core import USBError as _pyusbUSBError
from usb.core import USBTimeoutError as _pyusbUSBTimeoutError

NoBackendError = _pyusbNoBackendError
USBError = _pyusbUSBError
USBTimeoutError = _pyusbUSBTimeoutError


READ_BUF_LEN = 4160
READ_TIMEOUT_MS = 10000


def remaining_ms(deadline: Optional[float]) -> int:
    if deadline is None:
        return 10000
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise TimeoutError("Measurement execution deadline exceeded")
    return max(1, math.ceil(remaining * 1000))


def get_usb_device(
    vendor_id: int,
    product_id: int,
    location: Optional[Tuple[int, int]] = None,
) -> Optional[Device]:
    instruments = list(
        usb.core.find(
            find_all=True,
            idVendor=vendor_id,
            idProduct=product_id,
        )
    )
    if location is not None:
        instruments = [
            instrument
            for instrument in instruments
            if (instrument.bus, instrument.address) == location
        ]
    if len(instruments) > 1:
        raise USBError("Multiple instruments found; select a USB bus/address")
    return instruments[0] if instruments else None


def get_usb_out_endpoint(device: Device) -> Endpoint:
    cfg = device.get_active_configuration()

    if not cfg:
        # set the active configuration. With no arguments, the first
        # configuration will be the active one.
        # Do this only once because fail on second attempt (in Linux).
        device.set_configuration()
        cfg = device.get_active_configuration()

    # get an endpoint instance
    intf = cfg[(0, 0)]

    return usb.util.find_descriptor(
        intf,
        # match the first OUT endpoint
        custom_match=lambda e: (
            usb.util.endpoint_direction(e.bEndpointAddress)
            == usb.util.ENDPOINT_OUT
        ),
    )


def usb_write(
    out_endpoint: Endpoint, cmd: str, timeout: int = READ_TIMEOUT_MS
) -> None:
    out_endpoint.write(cmd, timeout=timeout)


def usb_read(
    device: Device, buf_len: int = READ_BUF_LEN, timeout: int = READ_TIMEOUT_MS
) -> bytes:
    return bytes(device.read(0x81, buf_len, timeout))


def dispose_resources(device: Device) -> None:
    usb.util.dispose_resources(device)
