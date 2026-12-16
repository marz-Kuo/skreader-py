"""
USB driver interface.

(to avoid pyusb specific calls spread through the main code)
"""

from typing import Optional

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
READ_TIMEOUT_MS = 1000
WRITE_TIMEOUT_MS = 1000


def get_usb_device(
    vendor_id: int,
    product_id: int,
) -> Optional[Device]:
    instruments = list(
        usb.core.find(
            find_all=True,
            idVendor=vendor_id,
            idProduct=product_id,
        )
    )
    if len(instruments) > 1:
        raise USBError("Multiple instruments found; connect only one meter")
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


def usb_write(out_endpoint: Endpoint, cmd: str) -> None:
    out_endpoint.write(cmd, timeout=WRITE_TIMEOUT_MS)


def usb_read(device: Device, buf_len: int = READ_BUF_LEN) -> bytes:
    return bytes(device.read(0x81, buf_len, READ_TIMEOUT_MS))


def dispose_resources(device: Device) -> None:
    usb.util.dispose_resources(device)
