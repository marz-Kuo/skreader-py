# C-800 protocol baseline

Tested on 2026-12-15: **C-800 firmware 13**, Windows 11 build 26300,
Python 3.12 in Conda environment `sekonic`, PyUSB 1.3.1, libusb-1.0.
USB location: bus 2, address 46; addresses may change on reconnect.
This baseline retains one ambient measurement and verifies protocol and decoding.

## Evidence

- `evidence/c800-initial.json`: identity, status and setting-query replies.
- `evidence/c800-f13-ambient-nr.bin`: 2,380-byte NR packet.
- `evidence/c800-f13-ambient-ne.bin`: matching 385-byte NE packet.
- `evidence/c800-qualification.json`: decoded measurement, packet hashes and release state.
- `evidence/c800-before-tests.xml`: pre-change suite, 167 passed, one skipped.
- `evidence/c800-checkpoint-tests.xml`: current suite, 186 passed, two skipped.

| Reading | Value |
| --- | --- |
| Illuminance | Raw 2326.626 lux; SDK 2330 lux |
| CCT | 5562 K |
| CRI | Ra 93.2; R15 87.3; 15 Ri values |
| CCi | Raw -0.9495697; SDK `-0.9`; meter `0.9G` |
| TM-30 | Rf 93, Rg 103 and 16 hue bins |
| SSI | SSI-T 49, SSI-D 74 |
| TLCI | 99 |
| Spectra | 401 samples at 1 nm; 81 at 5 nm |

CCi is the big-endian float at NR offset 168. The user confirmed the meter's
`0.9G` display, matching the SDK's signed `-0.9`. Access it through `meas.CCi`;
`has_cci` is enabled only for C-800 firmware 13. Non-finite CCi rejects readout.

## Configuration and limits

`MMr` confirms ambient mode in remote mode. `AGr` and `AMr` return NAK `1533`;
these replies do not establish whether configuration writes are supported.
The SDK checks ambient mode before acquisition, accepts default FOV/exposure
placeholders and rejects non-default requests. Measurement settings are preserved.
No FOV, exposure, measuring-mode or shutter writes were sent.

SSI1, SSI2 and TLMF reference flags are zero; the SDK returns `---` for them.
The existing 100-lux lower bound and formatting remain unchanged. Selected
references, positive CCi labeling, other firmware/models, physical buttons,
HIGH ring, disconnect/recovery and other operating systems need qualification.
Remote mode was verified off, the ring remained LOW and USB resources were released.

## Checks

The suite passes 186 tests; two opt-in hardware tests are skipped by default.
MyPy, Flake8, Black, isort and `pip check` pass on Python 3.12. SDK files also
parse with the Python 3.9 grammar. HTTP/client integration remains pending.

To repeat the live acquisition, select ambient mode and LOW locally, close other
USB clients and run from an activated `sekonic` environment in PowerShell:

```powershell
$env:SKREADER_C800_TEST = '1'
$env:SKREADER_USB_BUS = '2'
$env:SKREADER_USB_ADDRESS = '46' # use the current address
python -m pytest tests/test_hardware.py -k c800
```

Conda activation or `conda run -n sekonic` makes `Library/bin/libusb-1.0.dll`
discoverable on this Windows setup.
