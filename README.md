# skreader

Python SDK and HTTP service for ambient measurements with SEKONIC C-7000 and C-800 spectrometers.

[System flow](doc/ARCHITECTURE.md) · [Protocol reference](doc/protocol.md) · [HTTP examples](measure.http)

## Run

Requires Python 3.9+, libusb, and a compatible USB driver. Windows with Conda's `sekonic` environment
is tested; see [PyUSB setup](https://github.com/pyusb/pyusb#requirements-and-platform-support) for other setups.
Run from the project root:

```sh
conda activate sekonic
python -m pip install -e .
python main.py --host 127.0.0.1 --port 8000
```

Connect one meter in ambient mode with its ring at LOW. Close other USB clients. C-7000 applies
request settings; C-800 uses local settings. Stop with Ctrl+C. Use a trusted network; there is no authentication.
Without arguments, the service listens on `0.0.0.0:8080`.

Open `http://127.0.0.1:8000/docs` or set `baseUrl` in [measure.http](measure.http) to your service address.
Submit with `POST /measure`, then poll `GET /measure/{id}`. Check the body's `code` even for HTTP 200.
`GET /button-measure` consumes button results; `GET /status` reports service state.

## Python SDK

Stop the HTTP service before opening the meter directly:

```python
from skreader import Device
from skreader.device import MeasConfig

with Device() as meter:
    reading, info = meter.acquire(MeasConfig())
    print(reading.Illuminance.Lux)
```

`acquire()` preserves local settings and can collect a button measurement already running.

## Build executable

Build on the target OS and CPU architecture. In the `sekonic` environment:

```powershell
python -m pip install -e ".[bundle]"
python -m PyInstaller --clean --noconfirm skreader.spec
.\dist\skreader.exe --host 127.0.0.1 --port 8000
```

Distribute `dist/skreader.exe`; libusb is included. Target machines still need a compatible USB driver.
Set `SKREADER_LIBUSB` to a library's full path to override the build's Conda libusb.

## Development

Use the existing `sekonic` environment; do not create a separate `.venv`.

```sh
python -m pip install -e ".[dev]"
fastapi dev --port 8000
```

```sh
python -m pytest
python -m mypy skreader
python -m flake8 skreader
python -m black --check skreader
python -m isort --check-only skreader
```

Hardware checks are opt-in: set `SKREADER_C7000_TEST=1` or `SKREADER_C800_TEST=1` for
[tests/test_hardware.py](tests/test_hardware.py), or `SKREADER_SERVICE_TEST=1` for
[tests/test_service_hardware.py](tests/test_service_hardware.py). Close other USB clients first.

[MIT license](LICENSE.md). Based on SEKONIC's original C# SDK.
