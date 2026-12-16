"""USB discovery, endpoint selection and wire I/O."""

from array import array
from unittest.mock import MagicMock, patch

import pytest

from skreader import usbadapter


@pytest.mark.parametrize("count", [0, 1, 2])
def test_discovery_requires_at_most_one_device(count):
    instruments = [MagicMock() for _ in range(count)]
    with patch("usb.core.find", return_value=instruments) as find:
        if count > 1:
            with pytest.raises(usbadapter.USBError, match="connect only one"):
                usbadapter.get_usb_device(0x0123, 0x4567)
        else:
            expected = instruments[0] if instruments else None
            assert usbadapter.get_usb_device(0x0123, 0x4567) is expected
    find.assert_called_once_with(
        find_all=True, idVendor=0x0123, idProduct=0x4567
    )


@pytest.mark.parametrize("has_active_config", [True, False])
def test_out_endpoint_initializes_configuration_once(has_active_config):
    device = MagicMock()
    cfg = MagicMock()
    endpoint = MagicMock()
    configs = [cfg] if has_active_config else [None, cfg]
    device.get_active_configuration.side_effect = configs
    with patch("usb.util.find_descriptor", return_value=endpoint) as find:
        assert usbadapter.get_usb_out_endpoint(device) is endpoint
    assert device.set_configuration.call_count == int(not has_active_config)
    cfg.__getitem__.assert_called_once_with((0, 0))
    assert find.call_args.args == (cfg[(0, 0)],)
    matches = find.call_args.kwargs["custom_match"]
    assert matches(MagicMock(bEndpointAddress=0x01))
    assert not matches(MagicMock(bEndpointAddress=0x81))


def test_usb_write_uses_fixed_timeout():
    endpoint = MagicMock()
    usbadapter.usb_write(endpoint, "ST")
    endpoint.write.assert_called_once_with("ST", timeout=1000)


@pytest.mark.parametrize("buf_len", [usbadapter.READ_BUF_LEN, 1000])
def test_usb_read_returns_bytes_with_fixed_timeout(buf_len):
    device = MagicMock()
    device.read.return_value = array("B", [6, 48])
    reply = usbadapter.usb_read(device, buf_len)
    assert isinstance(reply, bytes)
    assert reply == b"\x060"
    device.read.assert_called_once_with(0x81, buf_len, 1000)


def test_dispose_resources():
    device = MagicMock()
    with patch("usb.util.dispose_resources") as dispose:
        usbadapter.dispose_resources(device)
    dispose.assert_called_once_with(device)
