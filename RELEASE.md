# modbus-interop Releases

## How a release is made

1. Write the notes of the version below and set `interop_version` in `versions.yaml` to it, in the same change. `make validate` (and CI) fails when RELEASE.md has no notes for `interop_version`.
2. `make ci` on the commit to release.
3. Run the `Release` workflow on `main` from the Actions tab and pick the bump (`patch` by default, `minor` or `major`) that gives `vX.Y.Z`, or push the tag `vX.Y.Z` yourself. The release workflow runs one job on an amd64 runner and one on an arm64 runner: each validates (including the notes of the tag), builds every image natively, runs the smoke and cross-stack self-tests on those images and pushes exactly them to GHCR as `<image>:vX.Y.Z-amd64` and `-arm64`. A last job joins the two into the multi-arch `<image>:vX.Y.Z` and creates the GitHub release with `manifest.json` (upstream pins and the digests of the multi-arch images) and `checksums.txt`.
4. Consumers pin the digests from `manifest.json`.

The notes are the body of the GitHub release, followed by the image digests:
everything after the heading `## vX.Y.Z` up to the next line that is exactly
`---` (`scripts/release-notes.sh vX.Y.Z` prints it). This is the format of
every otfabric repository and the rule of the shared release workflow, so:
one section per version, newest first, each ending with a `---` line, and no
`---` line inside a section.

Tags are immutable. A fix is a new version.

The `modbus-interop-otfabric` image is not part of these releases. It has its own
manual workflow and no releases (`own/go-modbus/README.md`).

---

## v0.5.0

**Date:** 2026-12-24

**Previous release:** v0.4.2

## Summary

The PyModbus and digitalpetri/modbus references move to releases that changed their interfaces, and their adapters are ported. The PyModbus server now answers a wrong quantity as the specification asks. The contract (1.2), the fixtures and the exit codes are unchanged.

## Changes

### Changed

- **PyModbus 3.16.1 to 3.17.0.** The adapter is ported to the new PDU layer: one class per function for the request and the response, registered with `DefinePDU.add`. What changes for a consumer of the `pymodbus` image:
  - The server answers a quantity of 0 or above the maximum with exception 3, and declares `serverQuantityCheck`; before, it answered `80 01`. The `serverQuantityCheck` cases now run against it.
  - It answers FC05 with a value other than `0000` and `FF00`, and FC15 with more than 1968 coils, with exception 3; before, it served them.
  - It serves FC20 for an odd number of registers, and answers every request of several in one TCP segment.
  - A request whose length does not fit its function is answered with the function code of the request plus `0x80` and exception 1; before, `80 01`.
- **digitalpetri/modbus 2.1.6 to 2.2.0.** The adapter follows the byte values of FC06 and the new exceptions: a lost connection is `connection-lost` from the library itself, and a request whose address range runs past 65535 ends in `failed`, because the library no longer sends it. The server answers FC06 with a value that is not two bytes with exception 3. Netty 4.1.139.Final, netty-channel-fsm 1.0.4, slf4j 2.0.20.
- `debian:trixie-slim` and `golang:1.27.2-trixie` are pinned to their current digests.
- `own/go-modbus` (not in this release) builds against go-modbus v1.35.1 locally; the image takes the latest go-modbus release, as before.

### Documentation

- `docs/COMPATIBILITY.md` and the READMEs of both adapters: the findings about both libraries, measured again.

---
## v0.4.2

**Date:** 2026-11-16

**Previous release:** v0.4.1

## Summary

The release refuses a digest list that misses a published image, and `scripts/check-versions.sh` compares every pin with the adapter's own entry in `versions.yaml`. The images, the contract (1.2) and the exit codes are unchanged.

## Changes

### Fixed

- **The release could publish a `manifest.json` with fewer images than `ADAPTERS`.** The step "Digests of the multi-arch images" ran `make -s digests | tee digests.txt` without `pipefail`, so a failed `make digests` did not stop it, and `scripts/release-manifest.py` accepted any list that was not empty. The step now runs with `shell: bash` (`-eo pipefail`), and `release-manifest.py` refuses a list that does not name each adapter of `ADAPTERS` in the Makefile exactly once.
- **`scripts/check-versions.sh` accepted a `FROM <image>:<tag> AS <stage>` line without a digest**, an upstream version or revision that belongs to another implementation, and did not read `own/*/Dockerfile`. Now every `FROM` names an image by a digest argument the Dockerfile declares (or a literal digest that `versions.yaml` lists) or an earlier stage; `ARG UPSTREAM_VERSION`, `UPSTREAM_SHA`, `UPSTREAM_SOURCE_SHA256` and the bundled package versions (`CJSON_VERSION`, `GXX_VERSION`) must be in the adapter's entry under `implementations`; the `wheel_sha256`, `crate_sha256` and `tarball_integrity` of an entry must be in the adapter's lock file; and the digests of the own Dockerfile are checked like the adapters'.

### Changed

- CI, the release and own-stack workflows and the Makefile's container fallbacks install `jsonschema==4.26.0`; before, the latest jsonschema.
- CI runs the unit tests of the scripts (`make unittests`).

### Documentation

- README: the isolation sentence names its exception, `own/`.
- SECURITY.md names all nine upstream stacks, and npm with `package-lock.json` among the sources and lock files.
- CONTRIBUTING.md: the Release row of "When CI runs" says what `release.yml` runs; moving a pin names the source hash, `package-lock.json` and the adapter's entry in `versions.yaml`.

### Testing

- `scripts/test_check_versions.py` and `scripts/test_release_manifest.py`, run by `make unittests` (and so by `make validate` and CI).

---

## v0.4.1

**Date:** 2026-11-09

**Previous release:** v0.4.0

## Summary

j2mod declares `serverFileRecord` false, and the self-tests read two FC20 sub-requests at once.

## Changes

### Fixed

- **`j2mod` declared `serverFileRecord` although j2mod 3.4.0 answers the second of two FC20 sub-requests with the wrong records** (FIXTURES.md rule 10; Modbus Application Protocol V1.1b3, 6.14): `140e0600010000000206000200000002` is answered `140c0506000b0506000100020000`, not `140c0506000b01a4050600010002`. The go-modbus interop suite found it. The server still answers FC20 and FC21 (`serverFunctions`), but the pairings that need `serverFileRecord` now skip the j2mod server.

### Added

- **Self-test** `values.fc20.two-sub-requests`: an FC20 with two sub-requests, sent with `raw`, must return the records of both from the fixture.

---

## v0.4.0

**Date:** 2026-11-08

**Previous release:** v0.3.3

## Summary

Contract 1.2: four more reference stacks (j2mod, jsmodbus, modbus-esp8266 and modbus4j), Modbus over UDP and RTU framing over TCP, and five features for behaviour that a stack of the matrix gets wrong.

## Changes

### Added

- **Adapters**, each with a `server` and a `client`: `j2mod` (j2mod 3.4.0, Java), `jsmodbus` (jsmodbus 5.0.0, JavaScript), `modbusesp` (modbus-esp8266 4.1.1, C++, compiled for Linux against an Arduino-core layer with no Modbus logic) and `modbus4j` (modbus4j 3.1.0, Java). Every pin is the latest stable upstream release.
- **`modbus4j` is GPL-3.0-or-later and is not published**: `make image-modbus4j` builds it from the pinned source archive, and the self-tests include it on every machine that builds it. Its adapter is GPL-3.0-or-later too (REQUIREMENTS R8.1, R8.3). It is not in `manifest.json`.
- **`--transport`** on `server` and `client`: `tcp` (the default), `udp` and `rtu-over-tcp`, and the capability field `transports` ([docs/CONTAINER_CONTRACT.md](docs/CONTAINER_CONTRACT.md#transports)). j2mod and modbus4j have all three in both roles, jsmodbus and modbus-esp8266 have `tcp` and `rtu-over-tcp`; the five stacks of 1.0 declare `tcp` only. [tests/transport-cases.tsv](tests/transport-cases.tsv) and value checks run every pairing over each transport both sides declare.
- **Features** `serverIllegalFunction`, `serverRejectedWriteUnchanged`, `serverHighestAddress`, `serverLargestRegisterWrites` and `clientLargestRegisterWrites` ([docs/CAPABILITIES.md](docs/CAPABILITIES.md)). Every adapter declares them; a pairing that lacks one skips the cases, recorded as unsupported.
- **Self-tests**: a refused FC15 and FC16 must leave the device unchanged (`values.rejected-write.unchanged`).

### Changed

- The out-of-range FC15 and FC16 cases run against a fresh server each, so that a stack that writes part of a refused request cannot change what later read-only cases see.
- The raw FC65 cases need `serverIllegalFunction`; the reads that end at address 65535 need `serverHighestAddress`; the largest FC16 and FC23 writes, and their server events, need `clientLargestRegisterWrites` and `serverLargestRegisterWrites`.
- CI and release jobs have longer time limits for the larger matrix.

### Upstream notes

- j2mod closes the connection on an unknown function code over TCP (`IllegalFunctionRequest` skips the MBAP length), and checks no CRC on RTU.
- jsmodbus never answers a request it cannot decode and stalls the connection; FC16 with 121 to 123 registers is broken in both roles.
- modbus-esp8266 cannot serve address 65535 (an off-by-one in `addReg`), and its FC20 server and client disagree with the specification on the byte count.
- modbus4j writes the in-range part of a refused FC15 or FC16, and does not answer an unknown function code over RTU.
- Details, with PDUs and specification sections: [docs/COMPATIBILITY.md](docs/COMPATIBILITY.md#findings).

---

## v0.3.3

**Date:** 2026-11-01
**Previous release:** v0.3.2

### Changed

- New base image digests for `debian:trixie-slim`, `eclipse-temurin:25.0.4.1_1-jre-noble` and `python:3.14.8-slim-trixie`. The upstream versions of the references are unchanged.

---

## v0.3.2

**Date:** 2026-11-01
**Previous release:** v0.3.1

### Changed

- Policy 1.2: build output in `bin/` and `release/`, and shared CI at v3.3.0.

---

## v0.3.1

**Date:** 2026-10-31
**Previous release:** v0.3.0

### Changed

- Policy 1.2: build output in `bin/` and `release/`, and shared CI at v3.3.0.

---

## v0.3.0

**Date:** 2026-10-30

**Previous release:** v0.2.0

## Summary

Self-test results as the organisation's interop-result-v1.

## Changes

### Added

- **`reports/results.json`** ([interop-result-v1](schemas/interop-result-v1.schema.json)): `scripts/interop.sh` writes it when `REPORT_DIR` is set, with stable scenario IDs (a new column of `tests/cases.tsv`) and the digests of the images. Only `pass` counts as passing; a run with no pass, or with a waiver that no longer reproduces, fails. Existing reports keep their shape.
- **`tests/known-bugs.tsv`** has a fifth column, the evidence URL of the waiver.

---

## v0.2.0

**Date:** 2026-10-14

## Summary

Contract 1.1: Diagnostics (FC08 Return Query Data), Report Server ID (FC17), Read and Write File Record (FC20, FC21) and Read FIFO Queue (FC24) as client operations and server behaviour, on the stacks that have them, and PyModbus 3.16.1.

## Changes

### Added

- **Client operations** `diagnostics`, `report-server-id`, `read-file-record`, `write-file-record` and `read-fifo-queue`, with the response fields `subFunction`, `file` and `record` ([docs/CONTAINER_CONTRACT.md](docs/CONTAINER_CONTRACT.md)).
- **Features** `serverDiagnostics`, `serverReportServerId`, `serverFileRecord`, `serverFifoQueue`, `clientDiagnostics`, `clientReportServerId`, `clientReadFileRecord`, `clientWriteFileRecord`, `clientFifoQueue`, and `clientRawAnyResponse`: whether `raw` can receive the normal response of any function code (libmodbus frames responses by function code and cannot) ([docs/CAPABILITIES.md](docs/CAPABILITIES.md)).
- **Fixture fields** `reportServerId`, `fileRecords` and `fifoQueues`, and the behaviour of the device for these functions ([docs/FIXTURES.md](docs/FIXTURES.md)). The baseline fixture has server ID 42, two files and three FIFO queues.
- **Self-tests**: cases for every new operation, raw PDUs for FC08, FC20 and FC24, values compared with the fixture, and an FC21 write read back with FC20 on another connection.

### Changed

- **PyModbus 3.15.0 → 3.16.1.** 3.16.1 fixes the client's FC17 decoding, which took the run indicator into the server ID.

### Support per stack

See the capability matrix in [docs/COMPATIBILITY.md](docs/COMPATIBILITY.md). PyModbus serves and sends all five functions; the other stacks only what their library offers typed (FC17 in libmodbus's client and in tokio-modbus, FC08 in the NModbus server, FC21 in the NModbus client). digitalpetri/modbus 2.1.6 has none of them. Every other server answers them with exception 1, and `raw` reaches them from every client.

---

## v0.1.0

**Date:** 2026-10-10

## Summary

First release: five independent Modbus TCP reference implementations, each as
a server and a client behind one container contract, serving one
deterministic device.

## Changes

### Added

- **Adapters**, each with a `server` and a `client`: `libmodbus` (libmodbus v3.2.0, C), `pymodbus` (PyModbus 3.15.0, Python), `digitalpetri` (digitalpetri/modbus 2.1.6, Java), `nmodbus` (NModbus 3.0.83, C#) and `tokiomodbus` (tokio-modbus 0.17.0, Rust). Every pin is the latest stable upstream release.
- **Container contract 1.0** ([docs/CONTAINER_CONTRACT.md](docs/CONTAINER_CONTRACT.md)): `server`, `client <operation>`, `print-capabilities`, `print-fixture`, `version`; one JSON result document per client run, JSON Lines events from the server, fixed exit codes, readiness by file. Port 1502, user 10001.
- **Client operations**: the four reads, single and multiple writes of coils and registers, mask write (FC22), read/write multiple (FC23), Read Device Identification (FC43/14) and `raw` for any request PDU.
- **Baseline fixture** ([docs/FIXTURES.md](docs/FIXTURES.md)): coils 0..1999, discrete inputs 1000..2999, holding registers 0..255, input registers 65280..65535, seven device identification objects, with the device behaviour every server follows.
- **Capability documents** ([docs/CAPABILITIES.md](docs/CAPABILITIES.md)) and JSON Schemas for them, for client results and for fixtures.
- **Self-tests**: a contract smoke test per adapter and the cross-stack self-test, every client against every server over [tests/cases.tsv](tests/cases.tsv), in which all pairings must return the same result.
- **Upstream candidates** workflow: weekly, compares every pin with the latest upstream release, self-tests a newer one as a candidate, and opens an issue while a pin is behind.
- **Release workflow**: native linux/amd64 and linux/arm64 images, joined into multi-arch tags, with `manifest.json` and checksums.

### Upstream notes

[docs/COMPATIBILITY.md](docs/COMPATIBILITY.md) has the capability matrix and the findings. The ones a consumer will notice:

- FC22 is missing from NModbus; FC43 from libmodbus, digitalpetri/modbus and the NModbus server. Those cases are skipped for them.
- The PyModbus server answers an invalid read quantity, and as shipped any unknown function code, with function code `0x80` and exception 1. It declares `serverQuantityCheck` false.
- As shipped, digitalpetri/modbus and NModbus close the connection on an unknown function code and stay silent for another unit identifier; the adapters answer with exceptions 1 and 11 through the libraries' extension points.
- The tokio-modbus server panics in its decoder on an FC15 request whose byte count is too small.

### Not in this release

- Modbus RTU, ASCII, UDP and TLS: Modbus TCP only.
- Self-test cases that need a misbehaving peer (`clientUnitIdCheck`, `invalid-response`, `connection-lost`, requests split over TCP segments).
- Cases for invalid writes (FC05 value, FC15/FC16 quantity and byte count): the stacks differ too much as shipped; their behaviour is recorded in the compatibility document.

---
