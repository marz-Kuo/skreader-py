# Changes in the service branch

- Removed the CLI and its rich-argparse dependency. Installation and development
  dependencies are declared in `pyproject.toml`.
- Fixed PyUSB exception handling, deadline propagation, explicit USB selection,
  initialization failure cleanup and context-manager resource release.
- Added C-7000 firmware 26 configuration readback and extended NE decoding for
  TM-30, SSI and TLCI/TLMF. Missing references retain SDK `---` values.
- Added CRI R15 and corrected under/over spectral array sizes to 401/81.
  Preserved the existing illuminance lower bound and SDK formatting.
- Reject malformed packet identities, missing extended results and non-finite
  payload values. Report acquisition and cleanup failures instead of ignoring them.
- Captured the C-800 firmware 13 ambient NR/NE baseline on Windows using
  PyUSB/libusb-1.0. Enabled its verified ambient and extended reads, with saved
  packet regressions and a separate opt-in live test.
- Check C-800 firmware 13 ambient mode without configuration writes. Reject
  non-default FOV/exposure requests; their read commands returned NAK `1533`.
  Preserve the SDK's 100-lux lower bound and unavailable-reference formatting.
- Expose C-800 firmware 13 CCi from NR offset 168 as a signed numeric string
  with one decimal (`meas.CCi`), with non-finite rejection and a separate
  `has_cci` capability. Other model/firmware pairs return `N/A` for CCi.
  The meter's `0.9G` display matches the captured signed value `-0.9`.

Hardware evidence and qualification limits are in `C7000_QUALIFICATION.md`
and `C800_QUALIFICATION.md`.
The HTTP service portion of the parity plan is still in progress.
