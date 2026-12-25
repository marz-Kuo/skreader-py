"""Serialize instrument work and retain SDK measurement results."""

import copy
import logging
import threading
import time
import uuid
from collections import deque
from dataclasses import dataclass
from enum import Enum
from typing import Any, Optional

from skreader import Device
from skreader.const import SKF_STATUS_BUTTON, SKF_STATUS_DEVICE
from skreader.device import (
    CommandError,
    DeviceInfo,
    DeviceNotFoundError,
    MeasConfig,
    TransportError,
    USBEndpointNotFoundError,
)
from skreader.measurement import MeasurementResult

EXPECTED_ERRORS = (
    CommandError,
    DeviceNotFoundError,
    USBEndpointNotFoundError,
    TimeoutError,
    ValueError,
)
LOG = logging.getLogger(__name__)


@dataclass(frozen=True)
class Job:
    id: str
    cfg: MeasConfig


class QueueFullError(Exception):
    pass


class JobState(Enum):
    PENDING = "pending"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


@dataclass(frozen=True)
class Outcome:
    state: JobState
    measurement: Optional[MeasurementResult] = None
    model: Optional[str] = None
    firmware: Optional[int] = None
    info: Optional[DeviceInfo] = None
    error: Optional[str] = None
    finished_at: Optional[int] = None


class DeviceManager:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._lifecycle_lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._instrument: Optional[Device] = None
        self._queue: deque[Job] = deque()
        self._results: dict[str, Outcome] = {}
        self._buttons: deque[Outcome] = deque()
        self._button_running = False
        self._has_pressed = False
        self._connected = False
        self._last_error: Optional[str] = None

    def start(self) -> None:
        with self._lifecycle_lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._stop.clear()
            self._thread = threading.Thread(
                target=self._run, name="sekonic-device"
            )
            try:
                self._thread.start()
            except Exception:
                self._thread = None
                self._record_error("device worker failed to start")
                raise

    def stop(self) -> None:
        with self._lifecycle_lock:
            self._stop.set()
            if self._thread is not None:
                self._thread.join(timeout=37)
                if self._thread.is_alive():
                    self._record_error(
                        "Device worker did not stop within budget"
                    )
                    raise RuntimeError(
                        "Device worker did not stop within budget"
                    )

    def submit(self, cfg: MeasConfig) -> str:
        with self._lock:
            if not self._connected:
                raise DeviceNotFoundError("device not connected")
            if len(self._queue) >= 32:
                raise QueueFullError("measurement queue full")
            job = Job(str(uuid.uuid4()), cfg)
            self._results[job.id] = Outcome(JobState.PENDING)
            self._queue.append(job)
            print(f"[service] Measurement queued: {job.id}", flush=True)
            return job.id

    def result(self, job_id: str) -> Outcome:
        with self._lock:
            outcome = self._results.get(job_id)
            if outcome is None:
                raise KeyError(job_id)
            return copy.deepcopy(outcome)

    def button_result(self) -> Outcome:
        with self._lock:
            if self._buttons:
                return copy.deepcopy(self._buttons.popleft())
            if self._button_running:
                return Outcome(JobState.RUNNING)
            return Outcome(JobState.PENDING)

    def status(self) -> dict[str, Any]:
        with self._lock:
            instrument = self._instrument
            ring = instrument.ring if instrument is not None else None
            return {
                "connected": self._connected,
                "model": (
                    instrument.model_name if instrument is not None else None
                ),
                "firmware": (
                    instrument.fw_version if instrument is not None else None
                ),
                "ring": ring.name if ring is not None else None,
                "measuring": instrument is not None and instrument.is_measuring,
                "last_error": self._last_error,
            }

    def _expire(self) -> None:
        cutoff = int(time.time() * 1000) - 180_000
        self._results = {
            job_id: outcome
            for job_id, outcome in self._results.items()
            if outcome.finished_at is None or outcome.finished_at > cutoff
        }
        while self._buttons:
            finished = self._buttons[0].finished_at
            if finished is None or finished > cutoff:
                break
            self._buttons.popleft()

    def _record_error(self, message: str) -> None:
        with self._lock:
            has_changed = self._last_error != message
            self._last_error = message
        if has_changed:
            LOG.error("%s", message)

    def _connect(self) -> bool:
        try:
            instrument = Device()
        except EXPECTED_ERRORS as exc:
            self._record_error(str(exc) or type(exc).__name__)
            self._disconnect()
            return False
        with self._lock:
            self._instrument = instrument
            self._connected = True
        print(
            f"[service] Device connected: {instrument.model_name}, "
            f"firmware {instrument.fw_version}",
            flush=True,
        )
        return True

    def _disconnect(self) -> None:
        with self._lock:
            was_connected = self._connected
            self._connected = False
            self._has_pressed = False
            instrument = self._instrument
            self._instrument = None
        if was_connected:
            print("[service] Device disconnected", flush=True)
        if instrument is not None:
            try:
                instrument.close()
            except Exception as exc:
                LOG.exception("Device cleanup failed")
                self._record_error(f"Device cleanup failed: {exc}")

    def _execute(self, cfg: Optional[MeasConfig], info: DeviceInfo) -> Outcome:
        try:
            instrument = self._instrument
            if instrument is None:
                raise TransportError("device not connected")
            meas, finished = instrument.acquire(cfg, info)
            return Outcome(
                JobState.SUCCEEDED,
                measurement=meas,
                model=instrument.model_name,
                firmware=instrument.fw_version,
                info=finished,
                finished_at=int(time.time() * 1000),
            )
        except EXPECTED_ERRORS as exc:
            self._record_error(str(exc))
            if isinstance(exc, (TransportError, TimeoutError)):
                self._disconnect()
            return Outcome(
                JobState.FAILED,
                error=str(exc),
                finished_at=int(time.time() * 1000),
            )
        except Exception:
            # Publish the active job once before surfacing worker failure.
            LOG.exception("Unexpected acquisition failure")
            raise

    def _button(self, info: DeviceInfo) -> bool:
        is_pressed = info.button == SKF_STATUS_BUTTON.MEASURING
        is_new_press = is_pressed and not self._has_pressed
        self._has_pressed = is_pressed
        if not is_new_press:
            return is_pressed
        with self._lock:
            self._button_running = True
        print("[service] Button measurement started", flush=True)
        try:
            outcome = self._execute(None, info)
        except Exception:
            with self._lock:
                self._buttons.append(
                    Outcome(
                        JobState.FAILED,
                        error="device worker failed",
                        finished_at=int(time.time() * 1000),
                    )
                )
            raise
        else:
            with self._lock:
                self._buttons.append(outcome)
            print(
                f"[service] Button measurement {outcome.state.value}",
                flush=True,
            )
        finally:
            with self._lock:
                self._button_running = False
        return True

    def _run(self) -> None:
        job = None
        print("[service] Device worker started", flush=True)
        try:
            while not self._stop.is_set():
                job = None
                with self._lock:
                    self._expire()
                if self._instrument is None and not self._connect():
                    self._stop.wait(1)
                    continue
                try:
                    instrument = self._instrument
                    if instrument is None:
                        raise TransportError("device not connected")
                    info = instrument.cmd_get_device_info()
                    if self._button(info):
                        continue
                    if info.status == SKF_STATUS_DEVICE.BUSY_MEASURING:
                        continue
                    with self._lock:
                        if not self._queue:
                            continue
                        job = self._queue.popleft()
                        self._results[job.id] = Outcome(JobState.RUNNING)
                    print(
                        f"[service] Measurement started: {job.id}", flush=True
                    )
                    outcome = self._execute(job.cfg, info)
                    with self._lock:
                        self._results[job.id] = outcome
                    print(
                        f"[service] Measurement {outcome.state.value}: "
                        f"{job.id}",
                        flush=True,
                    )
                except EXPECTED_ERRORS as exc:
                    self._record_error(str(exc))
                    self._disconnect()
                finally:
                    self._stop.wait(0.1)
        except Exception:
            LOG.exception("Device worker failed")
            self._record_error("device worker failed")
            with self._lock:
                outcome = Outcome(
                    JobState.FAILED,
                    error="device worker failed",
                    finished_at=int(time.time() * 1000),
                )
                if job is not None:
                    self._results[job.id] = outcome
                while self._queue:
                    job = self._queue.popleft()
                    self._results[job.id] = outcome
        finally:
            self._disconnect()
            print("[service] Device worker stopped", flush=True)
