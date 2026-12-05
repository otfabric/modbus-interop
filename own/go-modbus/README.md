# modbus-interop-otfabric

[go-modbus](https://github.com/otfabric/go-modbus), OT Fabric's own Modbus
stack, behind the [container contract](../../docs/CONTAINER_CONTRACT.md), so
that other stacks can test against it. Anything that uses a
`modbus-interop-<adapter>` image can use this one in its place. Unlike those, it
is not a reference: its tags are go-modbus versions, and no harness release or
`manifest.json` contains it.

**For testing only.** It runs an unauthenticated Modbus server. Do not expose it
to a network you do not control. Old images stay available, so check
[go-modbus advisories](https://github.com/otfabric/go-modbus/security/advisories)
for the version you pull.

**Not an independent implementation.** The image declares
`upstream.independentEngine: false`, and `results.json` records
`independent: false`. A result against it says nothing independent about
go-modbus when OT Fabric produces it. A result you publish, naming the
implementation and version, is independent evidence, and we would like to hear
about it.

## Use

```sh
docker run -d --name go-modbus -p 127.0.0.1:1502:1502 ghcr.io/otfabric/modbus-interop-otfabric:<tag> server
until docker exec go-modbus test -f /run/modbus-interop/ready; do sleep 0.1; done
```

`<tag>` is a go-modbus version such as `v1.11.1`, or `latest`, the newest one
published. A rebuild of a version replaces its tag, so pin the digest if you need
an exact build. The digest is in the summary of the
[workflow run](https://github.com/otfabric/modbus-interop/actions/workflows/own-go-modbus.yml),
and `docker run --rm <image> version` prints the versions.

| | |
|---|---|
| Upstream | go-modbus, the latest release when the image was built |
| Licence | MIT; every module's licence is in the image under `/licenses` |
| Adapter name | `otfabric` (the name in documents, as the schema allows) |
| Language | Go |
| Protocol engine | OT Fabric's own |

## Why it is apart from the other adapters

`REQUIREMENTS.md` R1: nothing under `adapters/`, `scripts/`, `tests/` or the
top-level `Makefile` knows a library under test, and CI enforces that. This
directory and `.github/workflows/own-go-modbus.yml` are the one exception. The
scripts take the image through `ADAPTER_IMAGE_otfabric`.

No release loop can form (`otfabric/engineering` ADR-0012). This image is built
by hand, from the latest go-modbus release, and nothing is committed: this
repository has no pin of go-modbus to bump. No release or required check of
go-modbus needs the image, and go-modbus commits no pin of it. It is not in a
harness release or `manifest.json`.

## Publishing

Run the **Own stack (go-modbus)** workflow by hand, from `main`. It finds the
latest go-modbus release and the latest harness release, and prints them. It
builds the image, runs the smoke test and the cross-stack self-test on both
architectures, then publishes `:<go-modbus version>` and `:latest`. Run from a
branch, it stops before publishing. Nothing runs it automatically, so after a
go-modbus release the image stays on the old version until someone does.

```sh
make -f own/go-modbus/Makefile image smoke interop    # from the repository root
```

## What it cannot do

Declared `false`, because the public API of go-modbus does not offer it and the
adapter does not encode protocol itself:

- `clientRaw`, `clientRawAnyResponse`: no way to send an arbitrary PDU.

Declared `false`, because the adapter does not implement it:

- `connectionEvents`: go-modbus reports a server connection opening and closing
  (`ConnectionLifecycleMetrics` since v1.18.0; `ServerConnectionMetrics`, with a
  `ConnectionID` per connection, since v1.22.0), but the adapter sets no
  `ServerConfig.Metrics` and prints no `connection-opened` or
  `connection-closed`. Nothing here exercises these hooks.

`requestEvents` is declared `true`, with one limit: the handlers print the
events, so a request the library answers by itself prints none. That is a
quantity out of range (exception 3) and a function code without a handler
(exception 1).

`clientUnitIdCheck` has no case in `tests/cases.tsv`, since no reference server
answers with a wrong unit identifier. `main_test.go` checks it against a scripted
peer.

`--connect-timeout-ms` and `--timeout-ms` accept up to 3600000 (1 h), but
go-modbus caps both at its `MaxTimeout` of 10 minutes. It caps `Timeout` since
v1.32.0 and `DialTimeout` since v1.33.0. Above 600000, the client ends with
exit 1 and error code `failed`, carrying go-modbus's configuration error,
before it connects. Images of earlier go-modbus versions accepted these values.
The harness passes at most 5000. `TestTimeoutsAboveTheModbusCap` covers both
flags.
