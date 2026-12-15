# skreader

Synchronous Python SDK for SEKONIC spectrometers, with HTTP service integration in progress.

[![PyPI](https://img.shields.io/pypi/v/skreader)](https://pypi.org/project/skreader/)
[![PyPI - Python Version](https://img.shields.io/pypi/pyversions/skreader)](https://pypi.org/project/skreader/)
[![CI](https://github.com/akares/skreader-py/actions/workflows/ci.yml/badge.svg)](https://github.com/akares/skreader-py/actions/workflows/ci.yml)
[![codecov](https://codecov.io/gh/akares/skreader-py/branch/main/graph/badge.svg)](https://codecov.io/gh/akares/skreader-py)

Based on original C# SDK for Windows from SEKONIC.

<img src="https://raw.githubusercontent.com/akares/skreader-py/main/doc/Sekonic-C-7000.jpg" width="640" alt="SEKONIC C-7000" />

## Protocol qualification

The retained SDK originally supported C-700, C-800, C-800-U and C-7000.
This branch qualifies each model and firmware separately for the new service.
Current protocol evidence covers **C-7000 firmware 26 on Windows 11 using
PyUSB/libusb-1.0**: ambient acquisition, configuration readback, 15 CRI values,
401/81 spectral samples, TM-30 Rf/Rg and 16 hue bins, SSI-T/SSI-D and TLCI.
SSI reference values and TLMF are decoded when their availability flags are set;
the hardware capture has no selected references. Positive reference flags are
covered with synthetic fixtures.

**C-800 firmware 13** now has an ambient NR/NE protocol baseline on the same
Windows/PyUSB/libusb setup. Mode readback works; FOV/exposure read commands
return NAK. Default placeholders preserve local settings, and non-default
requests are rejected. One ambient NR/NE measurement is retained as the baseline.
CCi is exposed as `meas.CCi` for this model/firmware, using the signed value from
NR rounded to one decimal; the captured `-0.9` matches the meter's `0.9G`.

See [C-7000 qualification](doc/C7000_QUALIFICATION.md) and
[C-800 qualification](doc/C800_QUALIFICATION.md) for evidence and limits.
These checks verify protocol and decoding; light readings vary with the environment.
Further C-800 hardware qualification and the HTTP manager/routes are pending.

Only ambient measurements are in scope. The original CLI was removed from this
branch and remains available on `main`.

## Requirements and platform support

### USB driver

Default implementation uses [pyusb](https://github.com/pyusb/pyusb) wrapper for the libusb library.

You must have [libusb-1.0](https://github.com/libusb/libusb/wiki) installed on your target system to be able to communicate with USB devices.

Installation for different platforms is covered in
[pyusb documentation](https://github.com/pyusb/pyusb?tab=readme-ov-file#requirements-and-platform-support).

_If you use Linux, you probably already have it._\
_If you use Mac or Windows and was using USB devices that needed custom driver, you also probably have it._

## Installation

```sh
python -m pip install .
```

## Usage

### Library

```python
from skreader import Sekonic

with Sekonic() as instrument:
    meas = instrument.measure()
    print(meas)
    print("R15:", meas.ColorRenditionIndexes.Ri[14])
    print("Rf:", meas.Extended.rf, "Rg:", meas.Extended.rg)
    print("SSI-T:", meas.Extended.ssi_t, "TLCI:", meas.Extended.tlci)
    print("CCi (C-800 f13):", meas.CCi)
```

If multiple instruments match, explicitly select one with
`Sekonic(location=(usb_bus, usb_address))`. Otherwise connection fails clearly.
Closing releases USB resources even if leaving remote mode fails. Transport,
command and malformed-payload errors remain distinguishable through the SDK's
error causes. Acquisition errors take precedence over cleanup errors, which are
logged. A single measurement uses a monotonic 30-second execution deadline;
remote-release cleanup has a separate one-second budget.

### Monitor the physical MEASURE button

With the device in ambient mode and its ring set to LOW, run this example
from the repository root after installing the library:

```sh
python -m examples.monitor_button
```

## Contribution

### Development setup

As 3.9 is the minimum supported by the library version of Python, it is recommended to use it during development to avoid backward compatibility issues introduced by newer versions.

Install the project and development tools from `pyproject.toml`:

```sh
conda activate sekonic
python -m pip install -e ".[dev]"
python -m pytest
python -m mypy skreader
python -m flake8 skreader
python -m black --check skreader
python -m isort --check-only skreader
```

Unit tests use saved device packets and mocks. Live hardware tests are opt-in:
set `SKREADER_C7000_TEST=1` or `SKREADER_C800_TEST=1`, plus `SKREADER_USB_BUS`
and `SKREADER_USB_ADDRESS`, then run
`python -m pytest tests/test_hardware.py`. The live check reads the current
ambient configuration and performs one acquisition without changing field of
view, exposure or shutter settings. C-800 reads only the measuring mode.
Set ambient mode and the LOW ring locally
before testing. Do not run a monitor or another USB client concurrently.

## License

This project is licensed under the terms of the MIT license.

## Legal notices

All product names, logos, and brands are property of their respective owners. All company, product and service names used in this package are for identification purposes only. Use of these names, logos, and brands does not imply endorsement.

- SEKONIC is a registered trademark of SEKONIC CORPORATION.
- Google is a registered trademark of Google LLC.
- Windows is a registered trademark of Microsoft Corporation.
- Linux is the registered trademark of Linus Torvalds.
