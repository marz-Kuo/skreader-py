"""Extended results qualified with C-7000 f26 and C-800 f13 NE captures."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from .conv import FloatToStr, ParseFloat

if TYPE_CHECKING:
    from .measurement import MeasurementResult


@dataclass(frozen=True)
class HueBin:
    refer_x: float = 0.0
    refer_y: float = 0.0
    test_x: float = 0.0
    test_y: float = 0.0


@dataclass
class ExtendedResult:
    rf: str = "N/A"
    rg: str = "N/A"
    hue_bins: list[HueBin] = field(
        default_factory=lambda: [HueBin() for _ in range(16)]
    )
    ssi_t: str = "N/A"
    ssi_d: str = "N/A"
    ssi_1: str = "N/A"
    ssi_2: str = "N/A"
    tlci: str = "N/A"
    tlmf: str = "N/A"
    has_ssi_1: bool = False
    has_ssi_2: bool = False
    has_tlmf: bool = False

    @classmethod
    def parse(cls, packet: bytes, meas: MeasurementResult) -> ExtendedResult:
        validate_packet(packet)
        extended = cls(
            rf=FloatToStr(ParseFloat(packet, 5), 0, 100, 0),
            rg=FloatToStr(ParseFloat(packet, 10), 0, 200, 0),
            hue_bins=[
                HueBin(
                    ParseFloat(packet, 15 + i * 20),
                    ParseFloat(packet, 20 + i * 20),
                    ParseFloat(packet, 25 + i * 20),
                    ParseFloat(packet, 30 + i * 20),
                )
                for i in range(16)
            ],
            ssi_t=FloatToStr(ParseFloat(packet, 335), 0, 100, 0),
            ssi_d=FloatToStr(ParseFloat(packet, 340), 0, 100, 0),
            ssi_1=reference_value(packet, 345),
            ssi_2=reference_value(packet, 352),
            tlci=FloatToStr(ParseFloat(packet, 359), 0, 100, 0),
            tlmf=reference_value(packet, 364),
            has_ssi_1=packet[345] == ord("1"),
            has_ssi_2=packet[352] == ord("1"),
            has_tlmf=packet[364] == ord("1"),
        )
        extended.apply_limits(meas)
        return extended

    def apply_limits(self, meas: MeasurementResult) -> None:
        if meas.LimFlag:
            warning = "Under"
            if meas.LimFlag == 2:
                warning = "Over"
            self.rf = self.rg = self.ssi_t = self.ssi_d = self.tlci = warning
            self.hue_bins = [HueBin() for _ in range(16)]
            if self.has_ssi_1:
                self.ssi_1 = warning
            if self.has_ssi_2:
                self.ssi_2 = warning
            if self.has_tlmf:
                self.tlmf = warning
            return

        cct = meas.ColorTemperature.Tcp
        tm30_warning = cct_warning(cct, (1563, 20000))
        if tm30_warning:
            self.rf = self.rg = tm30_warning
            self.hue_bins = [HueBin() for _ in range(16)]
        ssi_warning = cct_warning(cct, (1563, 100000))
        if ssi_warning:
            self.ssi_t = self.ssi_d = ssi_warning
        tlci_warning = cct_warning(cct, (1600, 16000))
        if tlci_warning:
            self.tlci = tlci_warning


def cct_warning(cct: str, bounds: tuple[int, int]) -> str:
    if cct in ("Under", "Over"):
        return cct
    if float(cct) < bounds[0]:
        return "Under"
    if float(cct) > bounds[1]:
        return "Over"
    return ""


def validate_packet(packet: bytes) -> None:
    if len(packet) != 385 or packet[:5] != b"NEB@@":
        raise ValueError("Invalid extended result identity or length")
    positions = list(range(5, 345, 5)) + [347, 354, 359, 366]
    for pos in positions:
        if packet[pos + 4] != ord(","):
            raise ValueError(f"Invalid extended result separator at {pos + 4}")
        ParseFloat(packet, pos)
    for pos in (345, 352, 364):
        if packet[pos] not in (ord("0"), ord("1")):
            raise ValueError(f"Invalid extended availability flag at {pos}")
        if packet[pos + 1] != ord(","):
            raise ValueError(f"Invalid extended flag separator at {pos + 1}")


def reference_value(packet: bytes, flag_pos: int) -> str:
    if packet[flag_pos] == ord("0"):
        return "---"
    return FloatToStr(ParseFloat(packet, flag_pos + 2), 0, 100, 0)
