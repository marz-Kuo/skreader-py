"""Serialize all instrument work and retain proxy-compatible outcomes."""

import copy
import logging
import threading
import time
import uuid
from collections import deque
from dataclasses import dataclass
from typing import Any, Callable, Optional

from skreader.const import SKF_STATUS_BUTTON, SKF_STATUS_DEVICE
from skreader.device import (
    CommandError,
    DeviceInfo,
    DeviceNotFoundError,
    TransportError,
    USBEndpointNotFoundError,
)

from .codec import NO_DEVICE, NO_RESULT, RequestConfig, envelope
from .instrument import Instrument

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
    cfg: RequestConfig


@dataclass(frozen=True)
class Outcome:
    response: dict[str, Any]
    finished_at: Optional[float] = None


class DeviceManager:
    def __init__(
        self,
        factory: Callable[[], Instrument] = Instrument,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._factory = factory
        self._clock = clock
        self._lock = threading.Lock()
        self._lifecycle_lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._instrument: Optional[Instrument] = None
        self._queue: deque[Job] = deque()
        self._results: dict[str, Outcome] = {}
        self._buttons: deque[Outcome] = deque()
        self._button_running = False
        self._has_pressed = False
        self._connected = False
        self._state = "stopped"
        self._metadata: dict[str, Any] = {}
        self._last_error: Optional[str] = None

    def start(self) -> None:
        with self._lifecycle_lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._stop.clear()
            with self._lock:
                self._state = "starting"
            self._thread = threading.Thread(
                target=self._run, name="sekonic-device"
            )
            try:
                self._thread.start()
            except Exception:
                self._thread = None
                self._record_error("device worker failed to start")
                with self._lock:
                    self._state = "failed"
                raise

    def stop(self) -> None:
        with self._lifecycle_lock:
            self._stop.set()
            with self._lock:
                if self._state != "failed":
                    self._state = "stopping"
                self._fail_pending("service shutting down")
            if self._thread is not None:
                self._thread.join(timeout=37)
                if self._thread.is_alive():
                    self._record_error(
                        "Device worker did not stop within budget"
                    )
                    raise RuntimeError(
                        "Device worker did not stop within budget"
                    )
            with self._lock:
                if self._state != "failed":
                    self._state = "stopped"

    def submit(self, cfg: RequestConfig) -> dict[str, Any]:
        with self._lock:
            if not self._connected or self._stop.is_set():
                return envelope(NO_DEVICE, "device not connected")
            if len(self._queue) >= 32:
                return envelope(4, "measurement queue full")
            job = Job(str(uuid.uuid4()), cfg)
            self._results[job.id] = Outcome(envelope(1, "measurement pending"))
            self._queue.append(job)
            return envelope(0, "ok", {"id": job.id})

    def result(self, job_id: str) -> dict[str, Any]:
        with self._lock:
            self._expire()
            outcome = self._results.get(job_id)
            if outcome is None:
                return envelope(3, "unknown measure id")
            return copy.deepcopy(outcome.response)

    def button_result(self) -> dict[str, Any]:
        with self._lock:
            self._expire()
            if self._buttons:
                return copy.deepcopy(self._buttons.popleft().response)
            if self._button_running:
                return envelope(2, "button measurement running")
            return envelope(1, "waiting for button measurement")

    def status(self) -> dict[str, Any]:
        with self._lock:
            return {
                "state": self._state,
                "workerAlive": self._thread is not None
                and self._thread.is_alive(),
                "connected": self._connected,
                "model": self._metadata.get("model"),
                "firmware": self._metadata.get("firmware"),
                "capabilities": copy.deepcopy(
                    self._metadata.get("capabilities", {})
                ),
                "pending": len(self._queue),
                "buttonRunning": self._button_running,
                "lastError": self._last_error,
            }

    def _expire(self) -> None:
        cutoff = self._clock() - 180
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

    def _fail_pending(self, message: str) -> None:
        while self._queue:
            job = self._queue.popleft()
            self._results[job.id] = Outcome(
                envelope(NO_RESULT, message), self._clock()
            )

    def _record_error(self, message: str) -> None:
        with self._lock:
            has_changed = self._last_error != message
            self._last_error = message
        if has_changed:
            LOG.error("%s", message)

    def _connect(self) -> bool:
        try:
            self._instrument = self._factory()
            metadata = self._instrument.connect()
        except EXPECTED_ERRORS as exc:
            self._record_error(str(exc))
            self._disconnect()
            return False
        with self._lock:
            self._connected = True
            self._metadata = metadata
            self._state = "connected"
        LOG.info("Device connected: %s", metadata)
        return True

    def _disconnect(self) -> None:
        with self._lock:
            was_connected = self._connected
            self._connected = False
            self._metadata = {}
            self._has_pressed = False
            if self._state not in ("stopping", "failed"):
                self._state = "disconnected"
        instrument = self._instrument
        self._instrument = None
        if was_connected:
            LOG.info("Device disconnected")
        if instrument is not None:
            try:
                instrument.close()
            except Exception as exc:
                LOG.exception("Device cleanup failed")
                self._record_error(f"Device cleanup failed: {exc}")

    def _execute(
        self, cfg: Optional[RequestConfig], info: DeviceInfo
    ) -> Outcome:
        assert self._instrument is not None
        try:
            payload = self._instrument.acquire(cfg, info)
            response = envelope(0, "ok", payload)
        except EXPECTED_ERRORS as exc:
            self._record_error(str(exc))
            response = envelope(NO_RESULT, str(exc))
            if isinstance(exc, (TransportError, TimeoutError)):
                self._disconnect()
        except Exception:
            # Publish the active job once before surfacing worker failure.
            LOG.exception("Unexpected acquisition failure")
            raise
        return Outcome(response, self._clock())

    def _button(self, info: DeviceInfo) -> bool:
        is_pressed = info.button == SKF_STATUS_BUTTON.MEASURING
        is_new_press = is_pressed and not self._has_pressed
        self._has_pressed = is_pressed
        if not is_new_press:
            return is_pressed
        with self._lock:
            if self._stop.is_set():
                return True
            self._button_running = True
        try:
            outcome = self._execute(None, info)
        except Exception:
            with self._lock:
                self._buttons.append(
                    Outcome(
                        envelope(NO_RESULT, "device worker failed"),
                        self._clock(),
                    )
                )
            raise
        else:
            with self._lock:
                self._buttons.append(outcome)
        finally:
            with self._lock:
                self._button_running = False
        return True

    def _tick(self) -> None:
        assert self._instrument is not None
        info = self._instrument.poll()
        if self._button(info):
            return
        if info.status == SKF_STATUS_DEVICE.BUSY_MEASURING:
            return
        with self._lock:
            self._expire()
            if not self._queue or self._stop.is_set():
                return
            job = self._queue.popleft()
            self._results[job.id] = Outcome(envelope(2, "measurement running"))
        try:
            outcome = self._execute(job.cfg, info)
        except Exception:
            with self._lock:
                self._results[job.id] = Outcome(
                    envelope(NO_RESULT, "device worker failed"), self._clock()
                )
            raise
        with self._lock:
            self._results[job.id] = outcome

    def _run(self) -> None:
        try:
            while not self._stop.is_set():
                with self._lock:
                    self._expire()
                if self._instrument is None and not self._connect():
                    self._stop.wait(1)
                    continue
                if self._stop.is_set():
                    break
                try:
                    self._tick()
                except EXPECTED_ERRORS as exc:
                    self._record_error(str(exc))
                    self._disconnect()
                self._stop.wait(0.1)
        except Exception:
            LOG.exception("Device worker failed")
            self._record_error("device worker failed")
            with self._lock:
                self._state = "failed"
                self._fail_pending("device worker failed")
        finally:
            self._disconnect()
