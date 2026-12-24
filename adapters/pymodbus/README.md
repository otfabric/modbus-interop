# pymodbus adapter

Modbus TCP reference server and client built on
[PyModbus](https://github.com/pymodbus-dev/pymodbus), behind the
[container contract](../../docs/CONTAINER_CONTRACT.md).

| | |
|---|---|
| Upstream | PyModbus (Python), its own protocol engine |
| Version | 3.17.0, released 2026-12-23 (git tag `v3.17.0`, commit `99a96d2a1f093d9e25f05f8ec2f9e98c68cf9d71`) |
| Artifact | `pymodbus-3.17.0-py3-none-any.whl` from PyPI, `sha256:92f26f6e7b3a1322b37e15c0a824e5a5d3eb193a146ca7314c354b3ac777e090` |
| Licence | BSD-3-Clause |
| Base image | `python:3.14.8-slim-trixie`, pinned by digest in the [Dockerfile](Dockerfile) |
| Other dependencies | none: PyModbus needs only the Python standard library for TCP, and so does the adapter |

The adapter code is MIT. `/licenses` in the image holds the licence of
PyModbus, of Python and of this repository.

## Build

`requirements.txt` pins the wheel by hash and the build installs it with
`--require-hashes`. `UPSTREAM_VERSION` must equal that pin for a release
build. A candidate build (`make candidate-pymodbus CANDIDATE_VERSION=x.y.z`)
overrides it: the hash of another release cannot be known in advance, so the
wheel of that version is installed without hash checking, and the sha256 of
what was downloaded is what `print-capabilities` reports as
`upstream.revision`. The build fails if the installed version is not the
requested one.

Set `MODBUS_INTEROP_LOG_LEVEL=DEBUG` to see PyModbus' frame log on stderr.

## How PyModbus is used

**Server** (`modbus_interop/server.py`): `ModbusTcpServer` (asyncio) with one
`SimDevice` for the fixture's unit identifier, built from four separate
`SimData` blocks (coils, discrete inputs, holding registers, input
registers), and a `ModbusControlBlock` with the `ModbusDeviceIdentification`
of the fixture for FC43/14. Framing, decoding, the datastore and every response
are the library's. The adapter uses these extension points:

- `DefinePDU.add`, the registry of PDU classes: for each function the device
  serves, a class derived from the stock one (PyModbus 3.17 has one class per
  function for the request and the response). Its `build_response` wraps the
  stock handler with the unit identifier rule and the exact bounds of the bit
  tables for reads. For FC08, FC17, FC20, FC21 and FC24, whose stock handlers
  answer from built-in counters or with dummy data, the derived class answers
  from the fixture; the library encodes the response. File records and FIFO
  queues are kept by the adapter: the PyModbus datastore has no such tables.
  For every other function code 1..127 a class that answers exception 1. The
  registry is global, so the diagnostics sub-functions other than 0 are taken
  out of it; PyModbus answers a sub-function it has no class for with
  exception 1.
- `SimDevice(action=...)`: the exact bounds of the coil table for FC05 and
  FC15.
- A `ModbusTcpServer` subclass that overrides `callback_new_connection` to
  give each connection its own `trace_connect` callback: the stock callback
  has no access to the peer address. `trace_pdu` prints the
  `request` event of every answered request, and `trace_packet` tells the
  function code of one the library answers without decoding it.

**Client** (`modbus_interop/client.py`): `AsyncModbusTcpClient` with
`retries=0` and `reconnect_delay=0`, so that one request is one request and a
lost connection stays lost; the per-function methods (`read_coils`, ...,
`mask_write_register`, `readwrite_registers`, `read_device_information`,
`diag_query_data`, `report_device_id`, `read_file_record`,
`write_file_record`, `read_fifo_queue`); for a diagnostics sub-function
other than 0, or Return Query Data without data, a class derived from the
library's `PDUdiagnostic`, and for `raw` a `ModbusPdu` subclass; both are
registered with `DefinePDU.add` and sent with `client.execute()`.
`--repeat` reuses the connection. The adapter checks what the library does
not: that the response has the function code of the request, the number of
bits or registers asked for, the echo of a write (FC21 included) and of
Return Query Data, the sub-function of an FC08 response, and for FC24 the
byte count and the limit of 31 against the frame PyModbus decoded.

Errors: `ExceptionResponse` -> `exception`; a failed `connect()` ->
`connect-failed`; `ConnectionException` or a connection that ends while the
request is pending -> `connection-lost`; `ModbusIOException` ("no response")
-> `timeout`, or `invalid-response` when bytes did arrive after the request
(PyModbus silently drops a frame with another unit or transaction identifier
and closes the connection on a frame it cannot decode; both end as "no
response").

## What it cannot do

Every feature is `true`. Limits that no feature covers:

- `clientUnitIdCheck` is `true`, with a hole: for a request with unit
  identifier 0 PyModbus accepts a response with any unit identifier.
- A request whose length does not fit its function (`03 00`, or `03 0000 0001
  0000`) is answered with exception 1, not 3. Its `request` event, and that of
  a request refused with exception 3 while it is decoded, has `unitId`,
  `function` and `exception` only.
- FC20 and FC21: the request decoders drop the reference type, so a
  sub-request with a reference type other than 6 is served as if it were 6,
  and the FC21 echo carries 6: `15 09 05 0002 0000 0001 ABCD` -> `15 09 06
  0002 0000 0001 ABCD`.
- Client, `report-server-id`: PyModbus takes the last byte as a boolean run
  indicator and everything before it as the identifier. `data` is the
  identifier followed by `FF` or `00`, so a run indicator other than 0x00 or
  0xFF is reported as `00`.

## Where PyModbus 3.17.0 differs from the fixture rules, and what the adapter does

Verified against the installed package; requests and responses are PDUs in
hex.

| Behaviour of the library | Fixture rule | Adapter |
|--------------------------|--------------|---------|
| Unit identifier 0 is served by the first device when no device 0 is defined: `03 0000 0001` to unit 0 -> `03 02 0000`. (Any other unknown unit identifier is answered with exception 11, as the fixture rule asks.) | exception 11 | the PDU classes check the unit identifier |
| FC07, FC11, FC12 are served by stock classes | exception 1 | the same classes replace them |
| FC08 answers sub-functions 1..21 from built-in counters (`08 0002 0000` -> `08 0002 0000`), and Return Query Data without data with exception 1 | sub-function 0 echoes, any other is exception 1 | only sub-function 0 stays in the registry, with a class that accepts every length |
| FC17 answers the identity objects joined by `-` (`Pymodbus-PM-3.17.0` without any) and run indicator 0xFF | `serverId` and `runIndicator` of the fixture, exception 1 without `reportServerId` | the response is built from the fixture |
| FC20 answers every sub-request with the record `SERVER DUMMY RECORD.`; FC21 echoes and writes nothing; FC24 answers the queue `0, 1, 2, 3` for every address | the fixture's files and queues, exception 2 for a missing file, records past the end or an unknown queue | the responses are built from the fixture; FC21 checks every sub-request, then writes |
| A bit block is stored in 16-bit registers and padded to register boundaries; the padding can be read and written. With discrete inputs 1000..2999, `02 03E0 0008` (992..999) -> `02 01 00` | exception 2 | bounds check in the PDU classes (reads) and in the `SimDevice` action (writes) |
| The four lists of a `SimDevice` cannot be empty and a bit list takes only bit blocks, so "no coil table" cannot be expressed | exception 2 for a table the fixture does not have | a placeholder bit that the bounds check never lets through |
| FC43/14 always reports conformity level 0x83 | the level of the highest category that has objects, +0x80 | the `conformity` attribute is set |
| FC23 writes, then reads: with a valid write range and an invalid read range the answer is exception 2 and the registers are changed | nothing is written | the registers are put back through the datastore interface |

Left as the library does it (not covered by a fixture rule or a self-test):

- The client does not check the number of values in a response, the echo of a
  write, or the limit of 31 of an FC24 response.
- The client closes the connection when it receives a frame it cannot
  decode, for example an FC24 response whose byte count does not fit.
