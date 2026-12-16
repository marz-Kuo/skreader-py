"""Numeric conversion reads big-endian values at the requested offset."""

import struct

import pytest

from skreader.conv import ParseDouble, ParseFloat


@pytest.mark.parametrize(
    "fmt, parse", [(">f", ParseFloat), (">d", ParseDouble)]
)
def test_parse_at_offset(fmt, parse):
    encoded = struct.pack(fmt, 123.456789)
    packet = b"prefix" + encoded + b"suffix"
    assert parse(packet, 6) == struct.unpack(fmt, encoded)[0]
