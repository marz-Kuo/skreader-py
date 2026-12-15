# skreader

Synchronous Python SDK and FastAPI service for SEKONIC spectrometers using PyUSB/libusb.
This branch supports ambient measurements; the former CLI remains on `main`.

## Setup and run

Requires Python 3.9+ and [libusb-1.0](https://github.com/libusb/libusb/wiki).
Install from this checkout and start Uvicorn:

```sh
python -m pip install -e .
python -m uvicorn skreader.service.app:app --host 127.0.0.1 --port 8080 --workers 1
```

Set the meter to ambient mode and LOW. Use one worker without auto-reload, and close other USB clients.
The service has no authentication; deploy on a trusted network. Results are held in memory.

The tested Windows setup uses the Conda `sekonic` environment. Activating it exposes
`Library/bin/libusb-1.0.dll`. Other setups need a working libusb installation and USB
driver/permissions; see [PyUSB setup](https://github.com/pyusb/pyusb#requirements-and-platform-support).
Linux and macOS have not been tested with this service.

When multiple meters are connected, select one before starting the server:

```powershell
$env:SKREADER_USB_BUS = '2'
$env:SKREADER_USB_ADDRESS = '46' # replace with the current address
```

Set both variables. Addresses may change after reconnecting; multiple matches without a selection fail.

## Model support

| Model / firmware | Ambient settings |
| --- | --- |
| C-7000 / 26 | Applies FOV/exposure with readback |
| C-800 / 13 | Reads ambient mode; requires FOV/exposure placeholders 0/0 |
| Other models / firmware | Service stays disconnected |

Both supported models provide 15 CRI values, 401/81 spectral samples, TM-30, SSI and TLCI/TLMF decoding.
Reference values depend on selected device references. CCi is enabled only for C-800 firmware 13.

## HTTP usage

Open `http://127.0.0.1:8080/docs` for FastAPI's interactive API reference.

Submit a measurement to `POST /measure`:

```json
{"measuringMode": 0, "fieldOfView": 0, "exposureTime": 0, "shutterSpeed": 1}
```

Poll `GET /measure/{id}` with the returned ID until the measurement finishes.
`GET /button-measure` consumes physical-button outcomes, and `GET /status` reports cached worker/device state.
`measuringMethod` is ignored. Flash measurements are not supported.

## Python SDK

```python
from skreader import Sekonic

with Sekonic() as instrument:
    meas = instrument.measure()
    print(meas)
    print("R15:", meas.ColorRenditionIndexes.Ri[14])
    print("Rf:", meas.Extended.rf, "Rg:", meas.Extended.rg)
    print("CCi:", meas.CCi)
```

Select a meter with `Sekonic(location=(usb_bus, usb_address))` when needed.
Context-manager cleanup releases USB even if leaving remote mode fails.
Standalone button monitoring is available with `python -m examples.monitor_button`.

## Development

```sh
python -m pip install -e ".[dev]"
python -m pytest
python -m mypy skreader
python -m flake8 skreader
python -m black --check skreader
python -m isort --check-only skreader
```

Hardware tests are opt-in. Set ambient mode and LOW locally, select the current USB bus/address
as above, then enable the relevant check:

| Environment variable | Test command |
| --- | --- |
| `SKREADER_C7000_TEST=1` | `python -m pytest tests/test_hardware.py -k c7000` |
| `SKREADER_C800_TEST=1` | `python -m pytest tests/test_hardware.py -k c800` |
| `SKREADER_SERVICE_TEST=1` | `python -m pytest tests/test_service_hardware.py` |

The live checks preserve supported settings. The HTTP check starts Uvicorn on a temporary localhost port.
See [remaining work](doc/PROXY_PARITY_PLAN.md).

## License

[MIT](LICENSE.md). Based on SEKONIC's original C# SDK. SEKONIC is a trademark of SEKONIC CORPORATION.
