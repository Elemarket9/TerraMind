# BARSACK native Harvester integration

This is an incremental integration of the founder-supplied Harvester v0.2 design.
It keeps the existing Python Vault and NOAA parser rather than creating a second
storage contract. The source SHA-256 helper is reused; the initial transport and
publication path is deliberately narrow and fail-closed. It is **not** the full
v0.2 catalog/SQLite/SDR engine, and Phase 1 is not complete.

## Build

Linux/WSL with a C++20 compiler, make, libcurl >= 7.85 (HTTPS-enabled), and OpenSSL
development headers. For Debian/Ubuntu, install `build-essential libcurl4-openssl-dev
libssl-dev`. The Python pipeline needs Python 3.10+ and no third-party packages.
No server, GPU, credentials, subscription or cloud host is required.

```sh
make -C harvester
python3 -m unittest discover -s tests -v
```

## Run the C++ → Python research pipeline

Select actual station IDs from the official GHCN-Daily station catalog. Example
stations in two different regions:

```sh
python3 -m terramind fetch-ghcn-native JA000047662 BR000083743 --concurrency 2
python3 -m terramind verify SNAPSHOT_SHA256
python3 -m terramind replay SNAPSHOT_SHA256
```

The convenience command fetches the version text, station catalog and station
files through native libcurl, fetches version text again, refuses a changed
version, then uses the existing Python parser. Each resulting snapshot links all
four immutable acquisition manifests. Replay uses archived input bytes only.
NOAA GHCN-Daily values are daily summaries, not unprocessed sensor waveforms.
The version bracketing detects a changed version response; it is not a proof of
atomic publication across every NOAA file.

For other public or authorized direct HTTPS URLs, or a local file already
lawfully obtained, the native binary archives bytes without interpreting them.
Supply real metadata, or explicitly use `unknown` rather than inventing labels:

```sh
harvester/build/terramind_harvester --provider SOURCE --version unknown \
  --format unknown --rights unknown --level unknown \
  --url HTTPS_URL --max-bytes 134217728 --quota-bytes 1073741824

harvester/build/terramind_harvester --provider SOURCE --version unknown \
  --format unknown --rights unknown --level unknown --file PATH
```

The binary emits the SHA-256 of each acquisition manifest on stdout, and errors
on stderr. Success for one input is independent of failures for others; any
failure yields nonzero exit status. Inspect/verify the returned hashes with
`python3 -m terramind manifest HASH` and `python3 -m terramind verify HASH`.
The native input is not a decoded research snapshot until an appropriate
validated parser derives one. Never use a download URL containing private tokens
or credentials: URLs are stored in local metadata. This release does not
automate account-authenticated downloads or follow redirects.

## Correctness boundaries

- C++ libcurl multi with global concurrency configurable 1–16; at most two
  connections per host. All payload bytes stream into local staging; no synthetic
  observations are generated. HTTPS certificates are verified. Only full
  HTTP 200 responses with identity content encoding are accepted; explicit
  partial/redirect/throttling/error responses fail rather than being published.
  No retry storm; an operator may retry after respecting provider restrictions.
- Bounded per-object bytes plus a single shared quota across all in-flight
  native writes, existing Vault files, and acquisition manifests. The quota
  measures logical file bytes, not physical filesystem overhead. It is enforced
  by the Harvester while it holds the Vault writer lock; Python's later decoded
  output has separate parser bounds, not the Harvester's quota.
- POSIX exclusive writer lock shared by Python and C++; file fsync, non-overwriting
  hard-link publication, directory fsync, whole-byte SHA-256 verification,
  optional expected provider checksum and revalidation before deduplication.
  A crash between object and manifest publication can leave an unreferenced
  intact object, never an accepted incomplete object. On restart only abandoned
  native staging parts are removed. Interrupted downloads restart from zero;
  byte-range resume is deliberately not enabled without verified version and
  Content-Range validation.
- Existing paths: `objects/<sha256[:2]>/<sha256[2:]>` and
  `manifests/<sha256[:2]>/<sha256[2:]>`. Acquisition manifests have
  `terramind.acquisition.v1` schema; transform snapshots retain
  `terramind.snapshot.v1`. Each acquisition gets independent metadata and
  identity, even when its bytes deduplicate. Provider, rights, version and
  format fields are explicitly operator-supplied, not automatic assertions.
  ETags and Last-Modified are retained as response metadata. Hashes establish
  integrity and are not proof of source authorship.
- No data files, generated signals, secrets, local Vaults or provider credentials
  are committed to the repository. Real data rights must be checked independently.

## Next evidence-gated work

Durable job queue, verified byte-range restart with per-source validators and
strict Content-Range, source-specific authenticated catalog adapters with
rate limits and paging, richer structured spatial/time provenance, precise
sensor metadata, native Windows support, and independent replication.
Do not enable synthetic SDR capture in the real observation pipeline.
Optional hardware input requires lawful scientific capture, explicit hardware
and observation metadata, and verified samples. No forecasts are made yet.
