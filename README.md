# skreader

Synchronous Python SDK and FastAPI service for ambient measurements with SEKONIC C-7000 and C-800 spectrometers.

## Setup and run

Requires Python 3.9+ and PyUSB with a working libusb installation and USB driver/permissions.
The tested Windows setup uses Conda's `sekonic` environment, which exposes `Library/bin/libusb-1.0.dll`.
See [PyUSB setup](https://github.com/pyusb/pyusb#requirements-and-platform-support) for other environments.
Linux and macOS have not been tested.

From the project root:

```sh
conda activate sekonic
python -m pip install -e .
python main.py --host 127.0.0.1 --port 8000
```

Connect one meter, select ambient mode and set the ring to LOW. Close other USB clients and run one service at a time.
The service discovers the meter automatically and retries after disconnection; multiple meters cause discovery to fail.
Stop with Ctrl+C to release USB. The service has no authentication; use it on a trusted network.
The service prints device connections, worker activity and measurement progress to the console,
including job IDs for HTTP measurements. Console output is also available in the standalone executable.

## Standalone executable

Build on the target OS and CPU architecture. On Windows:

```powershell
conda activate sekonic
python -m pip install -e ".[bundle]"
python -m PyInstaller --clean --noconfirm skreader.spec
.\dist\skreader.exe --host 127.0.0.1 --port 8000
```

Distribute `dist/skreader.exe`; Python, FastAPI, Uvicorn and libusb are included.
Target machines need a compatible USB driver and permissions, but no Python or Conda. Stop with Ctrl+C.
The build uses Conda's libusb by default; set `SKREADER_LIBUSB` to a custom library's full path if needed.

## Model support

| Model | Configuration |
| --- | --- |
| C-7000 | Sets measuring mode, field of view and exposure, then verifies them by readback |
| C-800 | Ignores supplied config and uses settings selected on the meter |

C-800 settings are neither read nor written over USB. Select ambient mode on the meter before measuring.

Protocol captures cover C-7000 firmware 26 and C-800 firmware 13; other firmware versions are not blocked.
Both models return illuminance, color metrics, CCi, 15 CRI values, TM-30, SSI, TLCI/TLMF and spectra
(401 samples at 1 nm, 81 at 5 nm, from 380 to 780 nm).
SDK and JSON readings retain decoded numeric precision without display rounding or range clipping.
`limFlag` is 1 below 100 lux, 2 above 200000 lux, and 0 otherwise; readings stay unchanged.
`hasSsi1`, `hasSsi2` and `hasTlmf` indicate whether reference values are available.

## HTTP usage

Open `http://127.0.0.1:8000/docs` to try the endpoints, or use [measure.http](measure.http) with VS Code's REST Client.

Send this JSON to `POST /measure`:

```json
{"measuringMode": 0, "fieldOfView": 0, "exposureTime": 0, "shutterSpeed": 0}
```

All four fields are required integers and validated for both models, even though C-800 ignores their values:

| Field | Values |
| --- | --- |
| `measuringMode` | `0`–`2`; use `0` for ambient measurements |
| `fieldOfView` | `0` = 2°, `1` = 10° |
| `exposureTime` | `0` = auto, `1` = 100 ms, `2` = 1 s |
| `shutterSpeed` | `0`–`9`; unused by the service |

`measuringMethod` is ignored. A successful submission returns:

```json
{"code": 0, "message": "ok", "data": {"id": "<measurement-id>"}}
```

Poll `GET /measure/{id}` until `code` changes from `1` (pending) or `2` (running).
A completed measurement has `code: 0` and readings in `data`; a failed measurement has `code: -2`.
`GET /button-measure` consumes the oldest physical-button result, or reports pending/running.
`GET /status` reports connection, worker and queue status.

These handlers return HTTP 200 with `{code, message, data}`; check `code` for the outcome:
`0` success, `1` pending, `2` running, `3` unknown/expired ID, `4` queue full,
`-1` invalid request, `-2` measurement/service error, `539033602` device not connected.
The queue holds up to 32 pending jobs. Results stay in memory and expire 180 seconds after completion.

## Python SDK

```python
from skreader import Device
from skreader.device import MeasConfig

with Device() as instrument:
    meas, info = instrument.acquire(MeasConfig())
    print("R15:", meas.ColorRenditionIndexes.Ri[14])
    print("Rf:", meas.Extended.rf, "Rg:", meas.Extended.rg)
    print("CCi:", meas.CCi)
```

The context manager opens a remote session and releases USB on exit.
`acquire(cfg)` starts a measurement using the model's configuration rules above and returns
a `MeasurementResult` and final `DeviceInfo`. Call `acquire()` to preserve local settings or collect
a button measurement already running.

Command, connection and timeout errors propagate to the caller. Reconnect by constructing a new `Device`.
USB transfers time out after 1 second; acquisition checks a 30-second deadline between transfers.

## Development

Use the existing Conda `sekonic` environment for development and tests; do not create a separate `.venv`.
Install development tools and start the server with reload:

```sh
conda activate sekonic
python -m pip install -e ".[dev]"
fastapi dev --port 8000
```

Run from the project root so FastAPI discovers `main.py`. Development checks:

```sh
python -m pytest
python -m mypy skreader
python -m flake8 skreader
python -m black --check skreader
python -m isort --check-only skreader
```

Hardware tests are opt-in. Set ambient mode and LOW locally, then enable the relevant check:

| Environment variable | Test command |
| --- | --- |
| `SKREADER_C7000_TEST=1` | `python -m pytest tests/test_hardware.py -k c7000` |
| `SKREADER_C800_TEST=1` | `python -m pytest tests/test_hardware.py -k c800` |
| `SKREADER_SERVICE_TEST=1` | `python -m pytest tests/test_service_hardware.py` |

Stop other USB clients before hardware checks. They discover one meter and preserve supported settings.
The HTTP check starts Uvicorn on a temporary localhost port.

## License

[MIT](LICENSE.md). Based on SEKONIC's original C# SDK. SEKONIC is a trademark of SEKONIC CORPORATION.
