# USB protocol

These notes retain the applicable command and binary-layout information from c7000proxy,
checked against this project's parsers and stored ambient captures. Captures cover C-7000
firmware 26 and C-800 firmware 13; other firmware versions are accepted but are not qualified by these captures.

## Transport and sessions

USB discovery uses vendor ID `0x0A41` and product ID `0x7003`, then identifies the model with `MN`.
Only `C-7000` and `C-800` are accepted. PyUSB uses the active configuration's interface `(0, 0)`,
the first OUT endpoint, and IN endpoint `0x81`. Reads and writes each have a one-second timeout.

Commands are ASCII. For each command, [Device.run_cmd_or_error](../skreader/device.py) writes the
command, reads an acknowledgement, then reads the response payload. The expected acknowledgement
is `06 30` in hexadecimal (`b"\x060"`). Recognized negative acknowledgements are:

| Bytes (hex) | Meaning |
| --- | --- |
| `15 31` | Command error |
| `15 32` | Parameter error |
| `15 33` | Unsupported model |
| `15 34` | Unsupported command |

Invalid acknowledgements and malformed payloads raise command errors. USB failures raise
`TransportError` and release the USB resources. Construct a new `Device` to reconnect when using the SDK directly.

Construction reads model and firmware, then enters remote mode with `RT1`. Closing sends `RT0`
and disposes USB resources even if leaving remote mode fails.

The completion polling loop checks a 30-second deadline between USB transfers. Total acquisition time
also includes configuration and result retrieval. SDK command and timeout errors propagate to the caller.

## Commands used for ambient acquisition

| Command | Purpose |
| --- | --- |
| `MN` | Read model name |
| `FV` | Read firmware version |
| `ST` | Read device status, remote state, button, and ring position |
| `RT1` / `RT0` | Enter / leave remote mode |
| `AGw,<value>` / `AGr` | Set / read field of view on C-7000 |
| `MMw,<value>` / `MMr` | Set / read measuring mode on C-7000 |
| `AMw,<value>` / `AMr` | Set / read exposure time on C-7000 |
| `RM0` | Start measurement |
| `NR` | Read base measurement result |
| `NE` | Read extended measurement result |

C-7000 verifies `AG`, `MM`, and `AM` by readback after applying configuration.
C-800 configuration is neither read nor written over USB; set ambient mode locally.
`AG` uses `0` for 2° and `1` for 10°. `MM` uses `0` for ambient mode.
`AM` uses `0` for auto, `1` for 100 ms, and `2` for 1 s.

`ST` must return five bytes beginning with `ST`. The remaining bytes encode status bits and
button/ring state; decoding lives in `Device.cmd_get_device_info()` in [device.py](../skreader/device.py).
Acquisition requires the ring at LOW, rejects hardware-error and flash-standby states, and waits
for either idle or idle-out-of-range before reading results.

## Result layouts and numeric handling

| Reply | Size | Prefix | Contents |
| --- | --- | --- | --- |
| `NR` | 2380 bytes | `NRB@@` | Illuminance, color metrics, CCi, 15 CRI values, spectra, and PPFD |
| `NE` | 385 bytes | `NEB@@` | TM-30 Rf/Rg and 16 hue bins, SSI, TLCI/TLMF, and reference flags |

Offsets are zero-based decimal byte positions from the start of the file, including the five-byte prefix.
The tables below follow file order. `f32` means a four-byte big-endian IEEE 754 float (`struct` format `>f`);
`f64` means an eight-byte big-endian IEEE 754 double (`>d`). Stride is the distance in bytes between
the starts of consecutive values in a row, including any separators.

### Base result (`NR`)

| Offset(s) | Field(s), in order | Type × count | Stride |
| --- | --- | --- | --- |
| 0 | Prefix `NRB@@` | ASCII × 5 | 1 |
| 50 | Color temperature (Tcp) | f32 × 1 | — |
| 55 | Delta uv | f32 × 1 | — |
| 168 | CCi | f32 × 1 | — |
| 271, 276 | Illuminance: lux, foot-candles | f32 × 2 | 5 |
| 281, 290, 299 | Tristimulus: X, Y, Z | f64 × 3 | 9 |
| 308, 313 | CIE 1931: x, y | f32 × 2 | 5 |
| 328, 333 | CIE 1976: u′, v′ | f32 × 2 | 5 |
| 338 | Dominant wavelength | f32 × 1 | — |
| 343 | Excitation purity | f32 × 1 | — |
| 348 | CRI Ra | f32 × 1 | — |
| 353 + 5 × i | CRI R1–R15 (`i = 0…14`) | f32 × 15 | 5 |
| 428 + 4 × i | Spectrum at 380 + 5 × i nm (`i = 0…80`) | f32 × 81 | 4 |
| 753 + 4 × i | Spectrum at 380 + i nm (`i = 0…400`) | f32 × 401 | 4 |
| 2376 | PPFD | f32 × 1 | — |

In the stored captures, each listed scalar except PPFD has a trailing comma byte (`2C` hex),
including each XYZ and CRI value. Each spectrum has one comma after the entire array, at offsets
752 and 2357; individual spectral samples have no separators. The `NR` parser reads by offset
and does not validate these commas.

Inclusive byte ranges 5–49, 60–167, 173–270, 318–327, and 2358–2375 are not interpreted by the
current parser. Their contents are not assumed to be padding or zero. CIE 1931 z is derived as
`1 - x - y`; peak wavelength is derived from the first maximum in the 1 nm spectrum.

### Extended result (`NE`)

| Offset(s) | Field(s), in order | Type × count | Stride |
| --- | --- | --- | --- |
| 0 | Prefix `NEB@@` | ASCII × 5 | 1 |
| 5, 10 | TM-30 Rf, Rg | f32 × 2 | 5 |
| 15 + 20 × i | Hue bin 1–16: refer_x, refer_y, test_x, test_y (`i = 0…15`) | f32 × 4 per bin | 5 within bin |
| 335, 340 | SSI T, SSI D | f32 × 2 | 5 |
| 345 | SSI 1 reference available | ASCII `0`/`1` × 1 | — |
| 347 | SSI 1 | f32 × 1 | — |
| 352 | SSI 2 reference available | ASCII `0`/`1` × 1 | — |
| 354 | SSI 2 | f32 × 1 | — |
| 359 | TLCI | f32 × 1 | — |
| 364 | TLMF reference available | ASCII `0`/`1` × 1 | — |
| 366 | TLMF | f32 × 1 | — |

Each listed number and reference flag has a trailing comma byte. The parser validates these commas
and ASCII `0`/`1` flags. For hue bin `i`, the four float offsets are `15 + 20*i`, `20 + 20*i`,
`25 + 20*i`, and `30 + 20*i`. Inclusive bytes 371–384 are not interpreted by the current parser.

### Reading the bytes

For example, [c800-f13-ambient-nr.bin](evidence/c800-f13-ambient-nr.bin) contains:

```text
Decimal offset   271  272  273  274  275  276  277  278  279  280
Hex byte          45   11   6A   04   2C   43   58   26   90   2C
Field            [ lux: f32, BE   ]   ,  [ foot-candles: f32 ]   ,
```

Bytes `45 11 6A 04` decode to `2326.6259765625` lux:

```python
from pathlib import Path
import struct

packet = Path("doc/evidence/c800-f13-ambient-nr.bin").read_bytes()
lux = struct.unpack_from(">f", packet, 271)[0]
```

Use the offsets rather than splitting on commas: a binary float can itself contain a `2C` byte.
The file mixes text, floats, doubles, and uninterpreted bytes, so it cannot be read as one flat float array.
Preserve field offsets and byte order when changing [measurement.py](../skreader/measurement.py),
[extended.py](../skreader/extended.py), or [conv.py](../skreader/conv.py).
Both result packets are required for an acquisition; invalid extended results fail the whole readout.

Decoded values must be finite. SDK and JSON readings preserve their decoded precision without
display rounding or range clipping. `lim_flag` is `1` below 100 lux, `2` above 200000 lux, and `0`
otherwise; it does not replace readings. `has_ssi1`, `has_ssi2`, and `has_tlmf` indicate reference
availability while retaining the numeric values present in the packet.

## Binary capture files

Each `.bin` file in [evidence/](evidence/) stores one raw USB response payload from an ambient measurement,
including its five-byte `NRB@@` or `NEB@@` prefix. The acknowledgement is read separately and is not in the file.

| File | Bytes | Description |
| --- | --- | --- |
| `c7000-f26-ambient-nr.bin` | 2380 | C-7000 firmware 26: base metrics and spectra |
| `c7000-f26-ambient-ne.bin` | 385 | C-7000 firmware 26: TM-30, SSI, TLCI/TLMF, and reference flags |
| `c800-f13-ambient-nr.bin` | 2380 | C-800 firmware 13: base metrics and spectra |
| `c800-f13-ambient-ne.bin` | 385 | C-800 firmware 13: TM-30, SSI, TLCI/TLMF, and reference flags |

The filename identifies model, firmware (`f26` or `f13`), measurement mode, and response command.
Pair `nr` and `ne` files with the same model/firmware stem to reconstruct a complete reading.
Tests load these files directly to check parsing without connected hardware:
[test_precision.py](../tests/test_precision.py) compares captured bytes with SDK and JSON values;
[test_extended.py](../tests/test_extended.py) checks extended-layout validation.
Use these captures when reviewing parser changes. Run live-device tests separately as described
in the [development instructions](../README.md#development).
