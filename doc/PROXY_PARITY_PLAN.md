# Python service parity plan

The SDK fixes, codec, device manager and FastAPI routes are implemented.
See the [README](../README.md) for setup and usage.

## Scope

Let the existing client switch to this service by changing its base URL.
Preserve the synchronous SDK and Python 3.9 support, with changes focused on API integration and required fixes.
The Python SDK uses PyUSB/libusb independently of the C++ SDK and `SkCommIo.dll`.
Reuse verified Python SDK behavior rather than C++ internals, parsing or DLL error codes.

- One process, one selected instrument and one device worker; FastAPI with Uvicorn.
- Ambient measurements only, enabled by verified model/firmware capabilities.
- Ignore `measuringMethod`; each accepted API job produces one terminal outcome.
- Allow additional Python result fields alongside the client fields.
- No flash acquisition, multi-device routing, durable storage, authentication or streaming.

## Remaining work

- [ ] Run the live HTTP check on C-7000 firmware 26 with current supported settings.
- [ ] Verify physical-button service operation on both models: LOW/HIGH ring, held/repeated presses,
  already-running local acquisitions and acquisitions completed before the next poll.
- [ ] Run sustained queue/button traffic; check priority, one outcome per observed press and FIFO consumption.
- [ ] Unplug/replug during setup, acquisition and readout. Confirm active failure without replay,
  retained pending work, capability revalidation and remote release after recovery/shutdown.
- [ ] Switch the consuming client to this URL and verify submission, polling, button consumption,
  errors and report fields.
- [ ] Test selected SSI/TLMF references, positive CCi labeling and low-light behavior.
  Preserve the SDK's 100-lux lower bound until device evidence supports a change.
- [ ] Execute on a Python 3.9 runtime and test additional OS/model/firmware combinations before adding support.
  Verify C-800-U independently; it does not inherit C-800 rules.

## Rules for further changes

Only the device worker may access USB. Keep I/O outside state locks, use monotonic deadlines/expiry,
and report worker/cleanup failures while preserving the original acquisition error.
Never replay a failed active acquisition or expire pending/running jobs.

Keep HTTP integers, SDK enums and USB encodings separate. A failed configuration must prevent acquisition
and invalidate cached settings. Button acquisition must preserve local settings and reject flash.
Do not send model-specific writes to untested devices or interpret a timeout as an unsupported feature.

Preserve working SDK formatting/calculations; convert sentinels at the HTTP boundary.
Validate packet identity, length, offsets, flags and finite values. Do not derive unavailable metrics.
Record parser corrections with regression fixtures.

Run pytest, MyPy, Flake8, Black and isort after relevant code changes; keep hardware tests opt-in.
