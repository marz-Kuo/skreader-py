# C-7000 protocol checkpoint

Tested on 2026-12-15: C-7000 firmware **26**, Windows 11 build 26300,
Python 3.12 in Conda environment `sekonic`, PyUSB 1.3.1, libusb-1.0.
Qualification covers USB protocol and decoding, not photometric accuracy.
Only one ambient result pair is retained. No further FOV/exposure variations
are needed for this checkpoint.

## Evidence

- `evidence/sdk-baseline.xml`: original SDK baseline, 80 passed.
- `evidence/c7000-initial.json`: MN/FV/ST and remote-mode MMr/AGr/AMr replies.
- `evidence/c7000-f26-ambient-nr.bin`: 2,380-byte ambient NR packet.
- `evidence/c7000-f26-ambient-ne.bin`: matching 385-byte NE packet.
- `evidence/c7000-qualification.json`: decoded baseline and release state.

Read commands require remote mode: the same queries received NAK before RT1
and succeeded after RT1. A timeout is treated as a transport failure, never as
proof that a control is unsupported. Firmware is parsed from the actual FV reply.

## Decoding

The base packet confirms 15 CRI slots at offset 353 with a five-byte stride,
including R15 at 423. Spectra contain 81 and 401 samples, including under/over
sentinel arrays. The original SDK's formatting, rounding and 100-lux lower
bound are retained. The lower bound needs separate device evidence before any
change; this checkpoint makes no claim about low-light accuracy.

At the user's request, the proxy's extended decoder was used as a protocol
reference. The captured NE packet confirms its length, `NEB@@` identity,
five-byte scalar stride and comma separators:

| Fields | Offsets |
| --- | --- |
| Rf, Rg | 5, 10 |
| 16 hue bins: reference X/Y, test X/Y | 15/20/25/30 + 20 per bin |
| SSI-T, SSI-D | 335, 340 |
| SSI1 flag/value | 345/347 |
| SSI2 flag/value | 352/354 |
| TLCI | 359 |
| TLMF flag/value | 364/366 |

Flags are ASCII `0` or `1`. Missing reference values remain `---` in the SDK.
Reference flags are zero in the capture; positive flags use synthetic regression
fixtures, and need hardware qualification with selected references. No metric is
calculated from other metrics. Unsupported model/firmware combinations return
`N/A` without sending NE. This checkpoint qualifies C-7000 firmware 26 for NE;
the subsequent C-800 firmware 13 baseline is in `C800_QUALIFICATION.md`.

Tests cover packet identity, length, separators, all known availability flags,
NaN/Infinity, CCT and illuminance limits, fixed array sizes and numeric rounding.
A header-only NR reply (`4e52424040`, observed before acquisition) is rejected.
Readout follows a successfully initiated acquisition and ready-state polling;
an interrupted acquisition or status-read failure cannot fall through to a stale
readout. The device supplies no independently qualified acquisition identifier.

## Software checks

The checkpoint suite passes 167 tests; one live hardware test is skipped by
default. MyPy, Flake8, Black, isort and `pip check` pass in `sekonic` on Python
3.12. All SDK files also parse with the Python 3.9 grammar; a Python 3.9 runtime
was not available for execution. The checkpoint test report is saved as
`evidence/c7000-checkpoint-tests.xml`.

## Lifecycle and remaining work

USB reads and writes share a monotonic execution deadline. Real PyUSB exceptions
preserve their causes and invalidate handles and cached state. Initialization
failure, acquisition failure and failed remote release all release USB resources.
Cleanup errors are logged when another error is already being propagated.
There is no automatic replay of a failed command.

The C-7000 was left at its original FOV/exposure settings, with remote mode off,
LOW ring and USB resources released. Further hardware testing is paused for the
C-800 switch. Physical-button service integration, queue/recovery tests, API
serialization, routes, client migration and other OS/model qualification remain
pending under `PROXY_PARITY_PLAN.md`.
