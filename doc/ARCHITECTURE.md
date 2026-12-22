# TDPlat measurement and reporting flow

TDPlat's UI coordinates live measurements and report storage. It communicates directly with the
measurement service to acquire readings and separately with `tdplat-api` to save reports.
`tdplat-api` does not call the measurement service.

This flow was documented in c7000proxy with `c7-proxy` as the measurement service.
`skreader` provides the submit/poll/button API for that role, with USB support for C-7000 and C-800.
Configure the UI's measurement-service address for the service used in the deployment.

```mermaid
flowchart LR
    operator[Operator] --> ui[tdplat-ui]
    ui -->|Submit and poll measurements| service[Measurement service: skreader]
    service -->|USB commands| meter[Sekonic C-7000 or C-800]
    meter -->|Readings| service
    service -->|Measurement results| ui
    ui -->|Save reports| api[tdplat-api]
    button[Physical MEASURE button] --> meter
```

## Responsibilities

| Component | Role |
| --- | --- |
| Operator | Prepare the meter and trigger a measurement from the UI or the meter's button |
| `tdplat-ui` | Request and display readings, assemble report content, and submit it for storage |
| Measurement service | Coordinate access to the USB meter and expose temporary measurement results over HTTP |
| Sekonic meter | Acquire the light measurement and provide readings over USB |
| `tdplat-api` | Handle report storage independently of live device acquisition |

## UI-triggered measurement

1. The operator connects and prepares the meter, then requests a measurement in `tdplat-ui`.
2. The UI sends the measurement configuration to the measurement service with `POST /measure`.
3. The service accepts the job and returns a measurement ID. The UI polls `GET /measure/{id}`
   while the job is pending or running.
4. The service acquires readings from the meter over USB and makes the outcome available to the UI.
5. The UI displays a successful reading or reports the measurement failure to the operator.
6. When a report is saved, the UI sends its report content to `tdplat-api` through the separate storage path.

Submitting a measurement and saving a report are separate operations. Receiving a measurement ID
only confirms that acquisition was queued; receiving readings does not save a report.

## Physical-button measurement

1. The operator presses MEASURE on the meter using its current settings.
2. The measurement service detects the button activity, collects the outcome over USB, and buffers it.
3. The UI reads `GET /button-measure` to consume the next buffered outcome and display it.
4. Saving a report follows the same UI-to-`tdplat-api` path as a UI-triggered measurement.

Reading a button outcome consumes it, so clients sharing that endpoint also share its result stream.

## Service and storage boundaries

The measurement service runs on a host with USB access to the meter. The UI needs network access
to that service and to `tdplat-api`; these are separate destinations with separate failure states.
A measurement-service or USB failure affects live acquisition. A report-storage failure must be
handled through the API path even if acquisition succeeded.

Measurement results are temporary and are lost on service restart or expiry. Report storage belongs
to the API path; the service's result cache is not a report archive. Clients should retrieve outcomes
promptly and explicitly save the report content they need to retain.

See the [README](../README.md) for setup commands and SDK usage,
[measure.http](../measure.http) for HTTP request examples, and the
[USB protocol reference](protocol.md) for device commands and response formats.
