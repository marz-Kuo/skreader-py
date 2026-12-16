"""One-file HTTP service, including its native USB backend."""

import os
import shutil
import sys
from pathlib import Path

from usb.backend.libusb1 import get_backend


def usb_binaries():
    libusb_path = os.environ.get("SKREADER_LIBUSB")
    if not libusb_path and sys.platform == "win32":
        conda_dll = Path(sys.prefix) / "Library" / "bin" / "libusb-1.0.dll"
        if conda_dll.is_file():
            libusb_path = str(conda_dll)
        else:
            libusb_path = shutil.which("libusb-1.0.dll")
        if not libusb_path:
            raise SystemExit(
                "libusb-1.0.dll not found. Set SKREADER_LIBUSB to its full path."
            )
    if libusb_path:
        library = Path(libusb_path).resolve()
        if not library.is_file():
            raise SystemExit(f"libusb library not found: {library}")
        backend = get_backend(find_library=lambda name: str(library))
        binaries = [(str(library), ".")]
    else:
        backend = get_backend()
        binaries = []
    if backend is None:
        raise SystemExit(
            "Cannot load libusb 1.0; check its architecture and dependencies."
        )
    return binaries


# The standard USB hook can locate libraries without probing a connected meter.
os.environ["PYINSTALLER_USB_HOOK_SKIP_PYUSB_DISCOVERY"] = "1"
project_dir = Path(SPECPATH)
analysis = Analysis(
    [str(project_dir / "main.py")],
    pathex=[str(project_dir)],
    binaries=usb_binaries(),
    datas=[(str(project_dir / "LICENSE.md"), ".")],
    # Uvicorn selects these modules by import strings at runtime.
    hiddenimports=[
        "uvicorn.logging",
        "uvicorn.loops.asyncio",
        "uvicorn.protocols.http.h11_impl",
        "uvicorn.lifespan.on",
    ],
)
archive = PYZ(analysis.pure)
executable = EXE(
    archive,
    analysis.scripts,
    analysis.binaries,
    analysis.datas,
    [],
    name="skreader",
    icon=str(project_dir / "assets" / "skreader.ico"),
    console=True,
    upx=False,
)
