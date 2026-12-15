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

Hardware evidence and qualification limits are in `C7000_QUALIFICATION.md`.
The HTTP service portion of the parity plan is still in progress.
