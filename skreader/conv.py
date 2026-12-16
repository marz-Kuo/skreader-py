"""
Helper utils for Seconic specific measurements conversions.

Based on original C-7000 SDK from Sekonic.
Names are kept as close as possible to the original SDK.
"""

import math
import struct


def ParseFloat(data: bytes, pos: int) -> float:
    val = float(struct.unpack(">f", data[pos : pos + 4])[0])
    if not math.isfinite(val):
        raise ValueError(f"Non-finite float at offset {pos}")
    return val


def ParseDouble(data: bytes, pos: int) -> float:
    val = float(struct.unpack(">d", data[pos : pos + 8])[0])
    if not math.isfinite(val):
        raise ValueError(f"Non-finite double at offset {pos}")
    return val
