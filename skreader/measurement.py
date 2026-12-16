"""
Seconic spectral measurement result class.

Based on original C-7000 SDK from Sekonic.
Names are kept as close as possible to the original SDK.
"""

from dataclasses import dataclass, field

from .conv import ParseDouble, ParseFloat
from .extended import ExtendedResult


@dataclass
class TristimulusValue:
    X: float
    Y: float
    Z: float


@dataclass
class CIE1931Value:
    x: float
    y: float
    z: float = field(init=False)

    def __post_init__(self) -> None:
        self.z = 1.0 - self.x - self.y


@dataclass
class CIE1976Value:
    ud: float
    vd: float


@dataclass
class ColorRenditionIndexesValue:
    Ra: float
    Ri: list[float]


@dataclass
class IlluminanceValue:
    Lux: float
    FootCandle: float


@dataclass
class DominantWavelengthValue:
    Wavelength: float
    ExcitationPurity: float


@dataclass
class ColorTemperatureValue:
    Tcp: float
    Delta_uv: float


@dataclass(init=False)
class MeasurementResult:
    """
    MeasurementResult represents a measurement data from SEKONIC device.

    Data format is based on original C-7000 SDK from SEKONIC (distributed only
    as Windows DLL).
    """

    Tristimulus: TristimulusValue  # Tristimulus values in XYZ color space
    CIE1931: CIE1931Value  # CIE 1931 (x, y, z) chromaticity coordinates
    CIE1976: CIE1976Value  # CIE 1976 (u', v') chromaticity coordinates
    ColorTemperature: ColorTemperatureValue  # Correlated Color Temperature
    ColorRenditionIndexes: ColorRenditionIndexesValue  # Color Rendition Indexes
    Illuminance: IlluminanceValue  # Illuminance (LUX)
    DWL: DominantWavelengthValue  # Dominant Wavelength
    PPFD: float
    PeakWavelength: float
    SpectralData_1nm: list[float]  # Spectral Data 380-780nm (1nm step)
    SpectralData_5nm: list[float]  # Spectral Data 380-780nm (5nm step)
    LimFlag: int  # SDK illuminance range indicator; readings stay unchanged.
    Extended: ExtendedResult
    CCi: float

    def __init__(self, packet: bytes) -> None:
        if len(packet) != 2380:
            raise ValueError(
                f"Invalid measurement data size {len(packet)} != 2380"
            )
        if packet[:5] != b"NRB@@":
            raise ValueError("Invalid measurement packet identity")
        self.Extended = ExtendedResult()
        self.CCi = ParseFloat(packet, 168)
        self.ColorTemperature = ColorTemperatureValue(
            Tcp=ParseFloat(packet, 50),
            Delta_uv=ParseFloat(packet, 55),
        )

        self.Illuminance = IlluminanceValue(
            Lux=ParseFloat(packet, 271),
            FootCandle=ParseFloat(packet, 276),
        )

        self.Tristimulus = TristimulusValue(
            X=ParseDouble(packet, 281),
            Y=ParseDouble(packet, 290),
            Z=ParseDouble(packet, 299),
        )

        self.CIE1931 = CIE1931Value(
            x=ParseFloat(packet, 308),
            y=ParseFloat(packet, 313),
        )

        self.CIE1976 = CIE1976Value(
            ud=ParseFloat(packet, 328),
            vd=ParseFloat(packet, 333),
        )

        self.DWL = DominantWavelengthValue(
            Wavelength=ParseFloat(packet, 338),
            ExcitationPurity=ParseFloat(packet, 343),
        )

        self.ColorRenditionIndexes = ColorRenditionIndexesValue(
            Ra=ParseFloat(packet, 348),
            Ri=[ParseFloat(packet, 353 + i * 5) for i in range(15)],
        )

        self.PPFD = ParseFloat(packet, 2376)
        self._parse_spectra(packet)
        self.LimFlag = 0
        if self.Illuminance.Lux < 100:
            self.LimFlag = 1
        elif self.Illuminance.Lux > 200000:
            self.LimFlag = 2

    def _parse_spectra(self, packet: bytes) -> None:
        self.SpectralData_5nm = [
            ParseFloat(packet, 428 + i * 4) for i in range(81)
        ]
        self.SpectralData_1nm = [
            ParseFloat(packet, 753 + i * 4) for i in range(401)
        ]
        self.PeakWavelength = float(
            380 + self.SpectralData_1nm.index(max(self.SpectralData_1nm))
        )

    def __str__(self) -> str:
        return (
            f"lux={self.Illuminance.Lux} "
            f"x={self.CIE1931.x} "
            f"y={self.CIE1931.y} "
            f"CCT={self.ColorTemperature.Tcp}"
        )
