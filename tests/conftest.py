"""Test real device behavior with USB I/O replaced at the boundary."""

from unittest.mock import DEFAULT, MagicMock, patch

import pytest
from tests.device_testing import DEVICE_INFO, session_replies

from skreader.device import Device


@pytest.fixture
def mock_usb_device():
    with patch.multiple(
        "skreader.usbadapter",
        get_usb_device=DEFAULT,
        get_usb_out_endpoint=DEFAULT,
        usb_write=DEFAULT,
        usb_read=DEFAULT,
        dispose_resources=DEFAULT,
    ) as usb:
        device = MagicMock(manufacturer="SEKONIC")
        endpoint = MagicMock()
        usb["get_usb_device"].return_value = device
        usb["get_usb_out_endpoint"].return_value = endpoint
        usb["usb_read"].side_effect = session_replies()
        yield {
            "device": device,
            "endpoint": endpoint,
            "get_device": usb["get_usb_device"],
            "get_endpoint": usb["get_usb_out_endpoint"],
            "write": usb["usb_write"],
            "read": usb["usb_read"],
            "dispose": usb["dispose_resources"],
        }


@pytest.fixture
def instrument(mock_usb_device):
    return Device()


@pytest.fixture
def mock_device(instrument):
    with patch.multiple(
        instrument,
        cmd_get_device_info=DEFAULT,
        cmd_read_setting=DEFAULT,
        cmd_set_measurement_configuration=DEFAULT,
        cmd_start_measuring=DEFAULT,
        cmd_get_measuring_result=DEFAULT,
        close=DEFAULT,
    ) as commands:
        commands["cmd_get_device_info"].return_value = DEVICE_INFO
        yield instrument
