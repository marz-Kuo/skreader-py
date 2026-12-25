# TDPlat measurement and reporting flow

The Angular UI sends camelCase JSON to `tdplat-api`. Django routes requests to the registered
executor and exchanges snake_case JSON with `skreader`. Each executor runs one service for
a USB-connected C-7000 or C-800. Django maps `GET /api/executors/{id}` to `GET /status`.

```mermaid
flowchart LR
    operator[Operator] --> ui[tdplat-ui]
    ui -->|Measurements and reports| api[tdplat-api]
    api -->|Status and measurements| service[Measurement service: skreader]
    service -->|USB commands| meter[Sekonic C-7000 or C-800]
    meter -->|Readings| service
    service -->|Measurement results| api
    api -->|Measurement results| ui
    button[Physical MEASURE button] --> meter
```

## Responsibilities

| Component | Role |
| --- | --- |
| Operator | Prepare the meter and trigger a measurement from the UI or the meter's button |
| `tdplat-ui` | Request and display readings, assemble report content, and submit it for storage |
| Measurement service | Coordinate access to the USB meter and expose temporary measurement results over HTTP |
| Sekonic meter | Acquire the light measurement and provide readings over USB |
| `tdplat-api` | Manage executors and button sessions, forward measurement requests and store reports |

## UI-triggered measurement

1. The operator connects and prepares the meter, then requests a measurement in `tdplat-ui`.
2. The UI submits settings to `POST /api/executors/{id}/measure`. Django forwards them to `POST /measure`.
3. The service returns a job ID. The UI polls `GET /api/executors/{id}/measure/{job_id}`
   through Django while the job is pending or running.
4. The service acquires readings from the meter over USB and makes the outcome available to the UI.
5. The UI displays a successful reading or reports the measurement failure to the operator.
6. When a report is saved, the UI sends its report content to `tdplat-api` through the separate storage path.

Submitting a measurement and saving a report are separate operations. Receiving a measurement ID
only confirms that acquisition was queued; receiving readings does not save a report.

## Physical-button measurement

1. The operator presses MEASURE on the meter using its current settings.
2. The measurement service detects the button activity, collects the outcome over USB, and buffers it.
3. The session owner polls `GET /api/executors/{id}/button-measure` with the `X-Measurement-Session`
   header. Django verifies ownership before calling `GET /button-measure` once per poll.
4. Saving a report follows the same UI-to-`tdplat-api` path as a UI-triggered measurement.

Reading a button outcome consumes it, so clients sharing that endpoint also share its result stream.

## Service and storage boundaries

The measurement service runs on a host with USB access to the meter. Only `tdplat-api` needs
network access to that host.
A measurement-service or USB failure affects live acquisition. A report-storage failure must be
handled through the API path even if acquisition succeeded.

Measurement results are temporary and are lost on service restart or expiry. Report storage belongs
to the API path; the service's result cache is not a report archive. Clients should retrieve outcomes
promptly and explicitly save the report content they need to retain.

See the [README](../README.md) for setup commands and SDK usage,
[measure.http](../measure.http) for HTTP request examples, and the
[USB protocol reference](protocol.md) for device commands and response formats.
