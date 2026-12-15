"""Monitor the physical MEASURE button: python -m examples.monitor_button."""

import sys
import time

from skreader.const import (
    SKF_STATUS_BUTTON,
    SKF_STATUS_DEVICE,
    SKF_STATUS_RING,
)
from skreader.device import (
    CommandError,
    Device,
    DeviceNotFoundError,
    USBEndpointNotFoundError,
)
from skreader.measurement import MeasurementResult

POLL_INTERVAL_SEC = 0.1
MEASUREMENT_TIMEOUT_SEC = 20.0
READY_STATUSES = (
    SKF_STATUS_DEVICE.IDLE,
    SKF_STATUS_DEVICE.IDLE_OUT_MEAS,
)


def wait_for_result(device: Device) -> MeasurementResult:
    deadline = time.monotonic() + MEASUREMENT_TIMEOUT_SEC
    while time.monotonic() < deadline:
        time.sleep(POLL_INTERVAL_SEC)
        info = device.cmd_get_device_info()
        if info.status in READY_STATUSES:
            return device.cmd_get_measuring_result()
        if info.status != SKF_STATUS_DEVICE.BUSY_MEASURING:
            raise CommandError(f"Measurement interrupted: {info.status.name}")
    raise TimeoutError("Timed out waiting for measurement result")


def print_result(meas: MeasurementResult) -> None:
    print(f"LUX: {meas.Illuminance.Lux}")
    print(f"CCT: {meas.ColorTemperature.Tcp}")
    print(f"CCT DeltaUv: {meas.ColorTemperature.Delta_uv}")
    print(f"RA: {meas.ColorRenditionIndexes.Ra}")
    print(f"R9: {meas.ColorRenditionIndexes.Ri[8]}")
    print(f"x: {meas.CIE1931.x}, y: {meas.CIE1931.y}", flush=True)
    print()


def monitor_button(device: Device) -> None:
    has_pressed = False
    while True:
        info = device.cmd_get_device_info()
        if info.status == SKF_STATUS_DEVICE.ERROR_HW:
            raise CommandError("Device reported a hardware error")
        if info.status == SKF_STATUS_DEVICE.BUSY_FLASH_STANDBY:
            raise CommandError("Only ambient measurements are supported")

        is_pressed = info.button == SKF_STATUS_BUTTON.MEASURING
        if not is_pressed:
            has_pressed = False
        elif not has_pressed:
            has_pressed = True
            if info.ring != SKF_STATUS_RING.LOW:
                raise CommandError(
                    "Set the device ring to LOW before measuring"
                )
            if info.status in READY_STATUSES:
                device.cmd_start_measuring()
            elif info.status != SKF_STATUS_DEVICE.BUSY_MEASURING:
                raise CommandError(f"Device is not ready: {info.status.name}")

            # A local acquisition may already be running when we see the press.
            print("MEASURE pressed. Waiting for result...", flush=True)
            print_result(wait_for_result(device))

        time.sleep(POLL_INTERVAL_SEC)


def main() -> None:
    device = Device()
    try:
        device.cmd_set_remote_mode_on()
        print("Monitoring MEASURE. Press Ctrl+C to stop.", flush=True)
        monitor_button(device)
    finally:
        try:
            device.cmd_set_remote_mode_off()
        finally:
            device.close()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nMonitoring stopped.")
        sys.exit(130)
    except (
        CommandError,
        DeviceNotFoundError,
        USBEndpointNotFoundError,
        TimeoutError,
    ) as exc:
        print(f"Sekonic error: {exc}", file=sys.stderr)
        sys.exit(1)
