"""Convert SDK readings and HTTP configuration."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Sequence

from skreader.const import (
    SKF_EXPOSURE_TIME,
    SKF_FIELD_OF_VIEW,
    SKF_MEASURING_MODE,
    SKF_STATUS_BUTTON,
    SKF_STATUS_DEVICE,
    SKF_STATUS_RING,
)
from skreader.device import MeasConfig

from .manager import Outcome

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
            ("measuring_mode", 2),
            ("field_of_view", 1),
            ("exposure_time", 2),
            ("shutter_speed", 9),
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


def number(value: float) -> float:
    numeric = float(value)
    if not math.isfinite(numeric):
        raise ValueError("Non-finite measurement value")
    return numeric


def numbers(values: Sequence[float], length: int) -> list[float]:
    if len(values) != length:
        raise ValueError(f"Expected {length} measurement values")
    return [number(value) for value in values]


def measurement_json(outcome: Outcome) -> dict[str, Any]:
    meas = outcome.measurement
    extended = meas.Extended
    if len(extended.hue_bins) != 16:
        raise ValueError("Expected 16 hue bins")
    return {
        "model": outcome.model,
        "firmware": str(outcome.firmware),
        "status": STATUS_TEXT[outcome.info.status],
        "ring": RING_TEXT[outcome.info.ring],
        "button": BUTTON_TEXT[outcome.info.button],
        "timestamp": outcome.finished_at,
        "result_valid": True,
        "lim_flag": meas.LimFlag,
        "cci": number(meas.CCi),
        "lux": number(meas.Illuminance.Lux),
        "fc": number(meas.Illuminance.FootCandle),
        "cct": number(meas.ColorTemperature.Tcp),
        "delta_uv": number(meas.ColorTemperature.Delta_uv),
        "xyz_x": number(meas.Tristimulus.X),
        "xyz_y": number(meas.Tristimulus.Y),
        "xyz_z": number(meas.Tristimulus.Z),
        "xy_x": number(meas.CIE1931.x),
        "xy_y": number(meas.CIE1931.y),
        "xy_z": number(meas.CIE1931.z),
        "u_prime": number(meas.CIE1976.ud),
        "v_prime": number(meas.CIE1976.vd),
        "dominant_wavelength": number(meas.DWL.Wavelength),
        "excitation_purity": number(meas.DWL.ExcitationPurity),
        "ra": number(meas.ColorRenditionIndexes.Ra),
        "ri": numbers(meas.ColorRenditionIndexes.Ri, 15),
        "rf": number(extended.rf),
        "rg": number(extended.rg),
        "hue_bins": [
            {
                "refer_x": number(hue.refer_x),
                "refer_y": number(hue.refer_y),
                "test_x": number(hue.test_x),
                "test_y": number(hue.test_y),
            }
            for hue in extended.hue_bins
        ],
        "ssi_t": number(extended.ssi_t),
        "ssi_d": number(extended.ssi_d),
        "ssi1": number(extended.ssi_1),
        "ssi2": number(extended.ssi_2),
        "has_ssi1": extended.has_ssi_1,
        "has_ssi2": extended.has_ssi_2,
        "tlci": number(extended.tlci),
        "tlmf": number(extended.tlmf),
        "has_tlmf": extended.has_tlmf,
        "ppfd": number(meas.PPFD),
        "peak_wavelength": number(meas.PeakWavelength),
        "spec1nm": numbers(meas.SpectralData_1nm, 401),
        "spec5nm": numbers(meas.SpectralData_5nm, 81),
    }
