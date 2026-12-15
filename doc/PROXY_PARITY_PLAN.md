# Python service parity plan

Status: partially implemented; see [CHANGELOG.md](CHANGELOG.md).
C-7000 firmware 26 and C-800 firmware 13 protocol baselines are recorded in
[C7000_QUALIFICATION.md](C7000_QUALIFICATION.md) and
[C800_QUALIFICATION.md](C800_QUALIFICATION.md). Service integration is pending.

## Goal

Let the existing client switch to the Python service by changing its base URL.
Support ambient measurements on C-7000, C-800, C-800-U, and C-700 according to verified capabilities.

C-7000/C-800 hardware is connected to this machine and available for verification.
Prioritize these models and record the detected identity, firmware, and USB backend during testing.

- Preserve the synchronous SDK and Python 3.9 support.
- Reuse the original code with minimal changes, limited to required fixes and API integration.
  Avoid unrelated refactoring, renaming, or moving working code.
- Remove the existing CLI from this branch; it remains available on `main`.
- Use PyUSB/libusb with one selected instrument, one process, and one device worker.
- Include FastAPI and Uvicorn as required dependencies.
- Exclude flash, multi-device routing, durable storage, authentication, and streaming.
- Ignore the API's `measuringMethod` field; each API job must produce one terminal result.

The Python SDK is independent and communicates through PyUSB/libusb. The C++ SDK uses `SkCommIo.dll`;
its implementation, internal types, command sequences, parsing rules, and errors are not alignment targets.
Build on the existing Python SDK and verified device behavior.

Compatibility applies to the HTTP API used by the existing client. Refer to the proxy's
[requests](../../c7000proxy/measure.http), [handlers](../../c7000proxy/handler/measure_handler.cpp),
[JSON codec](../../c7000proxy/device/json_codec.h), and
[manager](../../c7000proxy/device/device_manager.cpp) for the external contract and service defaults.

## What is already verified

Physical MEASURE button monitoring works through
[`examples/monitor_button.py`](../examples/monitor_button.py):

- Enter remote mode and poll every 100 ms.
- Latch each press until release and require the LOW ring position.
- Start from `IDLE` or `IDLE_OUT_MEAS`; wait without restarting if already `BUSY_MEASURING`.
- Read the result when ready, preserving the device's settings.
- Reject hardware errors and flash standby; attempt remote release and USB cleanup on exit.

Reuse this flow. Worker integration, the button result queue, and failure recovery remain pending.
Record the tested model, firmware, OS, and USB backend. HIGH-ring behavior, completed-before-poll
events, and coverage across other models still need qualification. The example's 20-second polling
deadline does not bound blocking USB calls.

## Work remaining

### 0. Remove unused code

- After recording the SDK test baseline, remove code the new API project does not use, including the
  existing CLI module and command entry point. Remove dependencies, tests, and documentation specific
  to the removed features.
- Check imports and callers before deleting shared code. Keep the SDK, USB/protocol code, useful test
  fixtures, and the verified `examples/monitor_button.py` flow.
- Keep cleanup focused on unused code; preserve the structure and behavior of retained code.

### 1. Fix transport and lifecycle

- Catch actual PyUSB exceptions, preserve their causes, and distinguish transport, command, and payload errors.
- Use a monotonic deadline and pass the remaining time into USB reads and writes.
  The service's 30-second execution budget includes setup, configuration, acquisition, and result reads.
- Clear device handles and cached state after disconnect; mark connected only after initialization succeeds.
- Always release USB resources, including when remote release fails. Report cleanup failures while preserving
  the original acquisition error.
- Add context-manager cleanup.

### 2. Complete configuration and model rules

- Treat `measuringMethod` as an ignored field: do not require or validate it, add it to `MeasConfig`,
  or write it to the device. Continuous-mode support is outside scope.
- Reuse Python's configuration commands. Add readback or missing controls only where needed to honor
  API requests and verified on the device. A failed configuration must prevent acquisition and
  invalidate cached settings.
- Keep HTTP integers, Python enums, and USB encodings separate. Validate the four required configuration
  fields as integers, rejecting booleans and invalid ranges; ignore `measuringMethod` and unknown fields.
- Reject flash requests and existing flash configuration during monitoring without changing device settings.
- For unsupported controls, accept documented default placeholders (`fieldOfView=0`, `exposureTime=0`);
  reject non-default requests with the field and model in the error.
- Retain and validate `shutterSpeed`; only apply it if verified ambient operation requires it.
  Avoid inheriting the SDK's 1/125-second default. Check the duplicate 1/4 and 1/8-second codes if relevant.
- If ambient mode cannot be read or set reliably, reject the request.

Track capabilities by actual model and firmware. C-800/C-700 currently skip configuration writes;
this does not prove those commands are unsupported. C-800 firmware 13 now checks
ambient mode with MMr and rejects non-default FOV/exposure requests; AGr/AMr
returned NAK. C-7000 firmware 26 readback and NE, and C-800 firmware 13 NR/NE,
have baseline evidence; broader settings and firmware qualification remain pending.
Verify C-800-U before sharing C-800 rules.
Do not send model-specific writes to unknown models or treat a timeout as evidence of an unsupported feature.
Clear cached capabilities on reconnect. Select explicitly or fail clearly when multiple instruments match.

### 3. Verify Python parsing and add API result conversion

- Verify and parse CRI R15; Python currently parses only 14 values.
- Fix under/over spectra to contain 401 and 81 samples rather than 400 and 80.
- Verify Python's ambient lux lower bound against device evidence; do not change it to match the C++ SDK.
- Add extended decoding for TM-30, SSI, and TLCI/TLMF only where required by the client and supported
  by verified device payloads. Validate packet identity, length, offsets, and availability flags.
- Add a compatibility serializer for the full proxy schema, numeric output, and legacy state strings.
  Keep formatted SDK values; map `Under`, `Over`, `N/A`, `---`, and unavailable metrics to zero at the boundary.
  Preserve fixed array sizes and expose unavailable capabilities separately through device metadata.
- Report actual firmware. Reject malformed/non-finite readings and stale results using the Python SDK's
  verified validity rules. Do not derive unavailable extended metrics.

Use Python fixtures and captured device payloads to check parsing and numeric behavior.
Preserve working Python calculations and formatting; convert values to the required HTTP shape at the
API boundary. Record parser corrections with regression fixtures and release notes.

### 4. Add the device manager

Only one worker may connect, configure, poll, acquire, or close the service's device.
HTTP handlers validate requests and access manager state. Share acquisition code with the synchronous SDK.

- Publish each pending result and queue entry atomically; keep accepted settings immutable.
- Use short lock scopes and perform USB I/O outside locks.
- Preserve proxy capacity, timing, retention, status transitions, and button priority.
  Use monotonic time for deadlines/expiry and wall time for response timestamps.
- Never expire pending/running jobs. Remove expired terminal results during cleanup and reads.
- On disconnect, fail the active job once, retain pending jobs, and reject new submissions until reconnected.
  Recheck capabilities before resuming pending work; never replay the failed active acquisition.
- Reuse the verified button flow without overwriting settings or double-starting measurements.
  Check buttons before queued API work, without interrupting a running acquisition.
- Buffer button successes and errors in arrival order, consume each once, and return buffered outcomes
  before reporting acquisition state. Reset button state on disconnect/recovery; preserve proxy expiry
  behavior without silently dropping fresh outcomes.
- Make start/stop idempotent. Shutdown rejects new work, fails pending jobs, finishes bounded cleanup,
  joins the worker, and releases the device. Worker failures must be visible.

### 5. Add the FastAPI server

- Add `skreader/service/` for the manager, compatibility codec, routes, and startup.
  Keep capability, error, and extended-parsing helpers in the SDK where shared.
- Use FastAPI for the API and Uvicorn to run it. Declare both as required dependencies with versions
  compatible with Python 3.9.
- Preserve compatibility response envelopes, including validation failures. Map Python errors to the
  documented HTTP outcomes at the API boundary; do not reproduce C++ SDK error handling or DLL codes.
  Log unexpected causes and use a documented generic failure.
- Start the API server directly with Uvicorn.
- Add `GET /status` for service/worker state, device connection, model, firmware, capabilities, and last error.
  Use cached state without USB calls from the request handler. Keep existing measurement response shapes unchanged.
- Tie device-worker startup/shutdown to FastAPI's lifespan, including cleanup on port-binding failure.
  Run Uvicorn with one worker; document auto-reload and competing USB ownership.
- Document installation, model capabilities, driver/backend setup for each qualified OS, in-memory result
  loss, and trusted-network deployment. Log transitions and failures without logging every poll or spectrum.
  Add explicit cross-origin settings only if the client requires them.

## Implementation order

| Step | Done when |
| --- | --- |
| Capture evidence | Python SDK baseline, HTTP fixtures, device payloads, and tested device details are saved |
| Remove unused code | Unused code and related dependencies are removed; retained SDK imports and tests pass |
| Fix transport | Disconnect, timeout, and cleanup paths release resources within bounds |
| Finish acquisition | Settings, model rules, base/extended parsing, and bounded acquisition pass checks |
| Add manager and buttons | Queue, reconnect, expiry, shutdown, and one outcome per press are verified |
| Add FastAPI server | Existing requests work through Uvicorn with the connected instrument |
| Qualify release | The consuming client passes on each advertised model/firmware/OS combination |

Start with the SDK test baseline, remove unused code, then fix transport.
Track hardware qualification separately from software completion.

## Verification and release

- **Contract:** compare exact envelopes, errors, fields, types, and fixed array sizes against saved fixtures.
  Cover invalid input, unsupported settings, flash rejection, unknown IDs, and expired results.
  Confirm that absent or arbitrary `measuringMethod` values do not affect validation or device commands.
- **Parsing:** validate Python results against captured device payloads; cover low light, under/over,
  CCT limits, availability flags, rounding, malformed packets, NAK, and NaN/Infinity.
- **Concurrency:** check queue capacity, fast completion races, serialized USB access, expiry, and single
  consumption of button outcomes. Use a controllable clock rather than long sleeps.
- **Recovery:** disconnect during setup/acquisition/readout; verify pending-job resumption, no active-job replay,
  cleanup errors, worker failure, bind failure, and shutdown in every state.
- **Hardware:** use the connected C-7000/C-800 instruments to test supported settings, LOW/HIGH ring positions,
  held/repeated presses, local acquisition transitions, unplug/replug, and remote release.
  Run a sustained queue/button session. Qualify C-700 and C-800-U when available.
- **Client:** switch the actual client to the Python service and check submission, polling, button consumption,
  errors, and report fields. Check HTTP compatibility without requiring Python/C++ SDK equivalence.
- **Repository:** run pytest and configured Flake8, MyPy, Black, and isort checks after relevant changes.
  Keep hardware tests opt-in; preserve Python version support and verify installation with all required dependencies.

Release when the client's ambient API workflows pass using the independent Python SDK.
Verify advertised metrics and button behavior; document unavailable features and the ignored `measuringMethod` field.
Advertise only verified subsets for other models.
Publish the capability matrix, OS setup, known differences, request examples, and migration instructions.
