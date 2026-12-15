"""Convert SDK readings and HTTP configuration."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

from skreader.const import (
    SKF_EXPOSURE_TIME,
    SKF_FIELD_OF_VIEW,
    SKF_MEASURING_MODE,
    SKF_STATUS_BUTTON,
    SKF_STATUS_DEVICE,
    SKF_STATUS_RING,
)
from skreader.device import DeviceInfo, MeasConfig
from skreader.measurement import MeasurementResult

NO_DEVICE = 539033602
NO_RESULT = -2

STATUS_TEXT = {
    SKF_STATUS_DEVICE.IDLE: "Idle",
    SKF_STATUS_DEVICE.IDLE_OUT_MEAS: "Idle (Out of Measurement Range)",
    SKF_STATUS_DEVICE.BUSY_FLASH_STANDBY: "Flash Standby",
    SKF_STATUS_DEVICE.BUSY_MEASURING: "Measuring...",
    SKF_STATUS_DEVICE.BUSY_INITIALIZING: "Initilize",
    SKF_STATUS_DEVICE.BUSY_DARK_CALIBRATION: "Dark Calibration",
    SKF_STATUS_DEVICE.ERROR_HW: "H/W Error",
}
RING_TEXT = {
    SKF_STATUS_RING.UNPOSITIONED: "Ring: Unpositioned",
    SKF_STATUS_RING.CAL: "Ring: CAL",
    SKF_STATUS_RING.LOW: "Ring: Low",
    SKF_STATUS_RING.HIGH: "Ring: High",
}
BUTTON_TEXT = {
    SKF_STATUS_BUTTON.NONE: "No Button Pressed",
    SKF_STATUS_BUTTON.POWER: "Button: Power Pressed",
    SKF_STATUS_BUTTON.MEASURING: "Button: Measure Pressed",
    SKF_STATUS_BUTTON.MEMORY: "Button: Memory Pressed",
    SKF_STATUS_BUTTON.MENU: "Button: Menu Pressed",
    SKF_STATUS_BUTTON.PANEL: "Button: Panel Touch",
}


def envelope(code: int, message: str, payload: Any = None) -> dict[str, Any]:
    return {"code": code, "message": message, "data": payload}


@dataclass(frozen=True)
class RequestConfig:
    measuring_mode: int
    field_of_view: int
    exposure_time: int
    shutter_speed: int

    @classmethod
    def parse(cls, body: Any) -> "RequestConfig":
        if not isinstance(body, dict):
            raise ValueError("expected a JSON object")
        fields = (
            ("measuringMode", 2),
            ("fieldOfView", 1),
            ("exposureTime", 2),
            ("shutterSpeed", 9),
        )
        values = []
        for name, maximum in fields:
            value = body.get(name)
            if type(value) is not int or not 0 <= value <= maximum:
                raise ValueError(f"{name} must be an integer in 0..{maximum}")
            values.append(value)
        return cls(*values)

    def sdk_config(self) -> MeasConfig:
        # Shutter speed is retained but has no verified ambient use.
        return MeasConfig(
            measuring_mode=SKF_MEASURING_MODE(self.measuring_mode),
            field_of_view=SKF_FIELD_OF_VIEW(self.field_of_view),
            exposure_time=SKF_EXPOSURE_TIME(self.exposure_time),
        )


@dataclass(frozen=True)
class ResultContext:
    model: str
    firmware: int
    info: DeviceInfo
    timestamp: int


def number(value: str | float) -> float:
    if value in ("Under", "Over", "N/A", "---", ""):
        return 0.0
    numeric = float(value)
    if not math.isfinite(numeric):
        raise ValueError("Non-finite measurement value")
    return numeric


def numbers(values: list[float] | list[str], length: int) -> list[float]:
    if len(values) != length:
        raise ValueError(f"Expected {length} measurement values")
    return [number(value) for value in values]


def measurement_json(
    meas: MeasurementResult, context: ResultContext
) -> dict[str, Any]:
    extended = meas.Extended
    if len(extended.hue_bins) != 16:
        raise ValueError("Expected 16 hue bins")
    return {
        "model": context.model,
        "firmware": str(context.firmware),
        "status": STATUS_TEXT[context.info.status],
        "ring": RING_TEXT[context.info.ring],
        "button": BUTTON_TEXT[context.info.button],
        "timestamp": context.timestamp,
        "resultValid": True,
        "limFlag": meas.LimFlag,
        "cci": number(meas.CCi),
        "lux": number(meas.Illuminance.Lux),
        "fc": number(meas.Illuminance.FootCandle),
        "cct": number(meas.ColorTemperature.Tcp),
        "deltaUv": number(meas.ColorTemperature.Delta_uv),
        "xyzX": number(meas.Tristimulus.X),
        "xyzY": number(meas.Tristimulus.Y),
        "xyzZ": number(meas.Tristimulus.Z),
        "xyX": number(meas.CIE1931.x),
        "xyY": number(meas.CIE1931.y),
        "xyZ": number(meas.CIE1931.z),
        "uPrime": number(meas.CIE1976.ud),
        "vPrime": number(meas.CIE1976.vd),
        "dominantWavelength": number(meas.DWL.Wavelength),
        "excitationPurity": number(meas.DWL.ExcitationPurity),
        "ra": number(meas.ColorRenditionIndexes.Ra),
        "ri": numbers(meas.ColorRenditionIndexes.Ri, 15),
        "rf": number(extended.rf),
        "rg": number(extended.rg),
        "hueBins": [
            {
                "referX": number(hue.refer_x),
                "referY": number(hue.refer_y),
                "testX": number(hue.test_x),
                "testY": number(hue.test_y),
            }
            for hue in extended.hue_bins
        ],
        "ssiT": number(extended.ssi_t),
        "ssiD": number(extended.ssi_d),
        "ssi1": number(extended.ssi_1),
        "ssi2": number(extended.ssi_2),
        "hasSsi1": extended.has_ssi_1,
        "hasSsi2": extended.has_ssi_2,
        "tlci": number(extended.tlci),
        "tlmf": number(extended.tlmf),
        "hasTlmf": extended.has_tlmf,
        "ppfd": number(meas.PPFD),
        "peakWavelength": number(meas.PeakWavelength),
        "spec1nm": numbers(meas.SpectralData_1nm, 401),
        "spec5nm": numbers(meas.SpectralData_5nm, 81),
    }
