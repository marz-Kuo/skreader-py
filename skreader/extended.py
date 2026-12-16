"""Extended results qualified with C-7000 f26 and C-800 f13 NE captures."""

from __future__ import annotations

from dataclasses import dataclass, field

from .conv import ParseFloat


@dataclass(frozen=True)
class HueBin:
    refer_x: float = 0.0
    refer_y: float = 0.0
    test_x: float = 0.0
    test_y: float = 0.0


@dataclass
class ExtendedResult:
    rf: float = 0.0
    rg: float = 0.0
    hue_bins: list[HueBin] = field(
        default_factory=lambda: [HueBin() for _ in range(16)]
    )
    ssi_t: float = 0.0
    ssi_d: float = 0.0
    ssi_1: float = 0.0
    ssi_2: float = 0.0
    tlci: float = 0.0
    tlmf: float = 0.0
    has_ssi_1: bool = False
    has_ssi_2: bool = False
    has_tlmf: bool = False

    @classmethod
    def parse(cls, packet: bytes) -> ExtendedResult:
        validate_packet(packet)
        return cls(
            rf=ParseFloat(packet, 5),
            rg=ParseFloat(packet, 10),
            hue_bins=[
                HueBin(
                    ParseFloat(packet, 15 + i * 20),
                    ParseFloat(packet, 20 + i * 20),
                    ParseFloat(packet, 25 + i * 20),
                    ParseFloat(packet, 30 + i * 20),
                )
                for i in range(16)
            ],
            ssi_t=ParseFloat(packet, 335),
            ssi_d=ParseFloat(packet, 340),
            ssi_1=ParseFloat(packet, 347),
            ssi_2=ParseFloat(packet, 354),
            tlci=ParseFloat(packet, 359),
            tlmf=ParseFloat(packet, 366),
            has_ssi_1=packet[345] == ord("1"),
            has_ssi_2=packet[352] == ord("1"),
            has_tlmf=packet[364] == ord("1"),
        )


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
