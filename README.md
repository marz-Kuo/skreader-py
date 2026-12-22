# skreader

Python SDK and HTTP service for ambient measurements with SEKONIC C-7000 and C-800 spectrometers.

[System flow](doc/ARCHITECTURE.md) · [Protocol reference](doc/protocol.md) · [HTTP examples](measure.http)

## Setup

With Conda installed, run from the project root. Skip `conda create` if `sekonic` already exists:

```sh
conda create --name sekonic --channel conda-forge python=3.12 pip libusb
conda activate sekonic
python -m pip install -e .
```

Tested on Windows. Requires Python 3.9+, libusb, and a compatible USB driver;
see [PyUSB setup](https://github.com/pyusb/pyusb#requirements-and-platform-support).

### Linux USB permissions

For `[Errno 13] Access denied`, run once as the user who runs skreader:

```sh
sudo tee /etc/udev/rules.d/70-skreader.rules >/dev/null <<EOF
SUBSYSTEM=="usb", ATTR{idVendor}=="0a41", ATTR{idProduct}=="7003", GROUP="$(id -gn)", MODE="0660"
EOF
sudo udevadm control --reload-rules
```

Unplug and reconnect the meter, then start skreader.

## Run

Connect one meter in ambient mode with its ring at LOW. Close other USB clients.
Run from the project root with `sekonic` active:

```sh
python main.py --host 127.0.0.1 --port 8000
```

Open `http://127.0.0.1:8000/docs` or use [measure.http](measure.http) with `baseUrl` set to your service address:

- `POST /measure`, then poll `GET /measure/{id}`. Check the body's `code` even for HTTP 200.
- `GET /button-measure` consumes button results; `GET /status` reports service state.

C-7000 applies request settings; C-800 uses local settings. Stop with Ctrl+C.
Default: `0.0.0.0:8080`. Use a trusted network; there is no authentication.

## Python SDK

Stop the HTTP service first:

```python
from skreader import Device
from skreader.device import MeasConfig

with Device() as meter:
    reading, info = meter.acquire(MeasConfig())
    print(reading.Illuminance.Lux)
```

Call `acquire()` without arguments to preserve local settings or collect a button measurement already running.

## Build executable

Build on the target OS and architecture with `sekonic` active. Windows example:

```powershell
python -m pip install -e ".[bundle]"
python -m PyInstaller --clean --noconfirm skreader.spec
.\dist\skreader.exe --host 127.0.0.1 --port 8000
```

Distribute `dist/skreader.exe`; libusb is bundled, but a compatible USB driver is still required.
To use another libusb at build time, set `SKREADER_LIBUSB` to its full path.

## Development

Use the existing `sekonic` environment:

```sh
python -m pip install -e ".[dev]"
fastapi dev --port 8000

python -m pytest
python -m mypy skreader
python -m flake8 skreader
python -m black --check skreader
python -m isort --check-only skreader
```

For hardware tests, close other USB clients and set `SKREADER_C7000_TEST=1` or `SKREADER_C800_TEST=1` for
[tests/test_hardware.py](tests/test_hardware.py), or `SKREADER_SERVICE_TEST=1` for
[tests/test_service_hardware.py](tests/test_service_hardware.py).

[MIT license](LICENSE.md). Based on SEKONIC's original C# SDK.
