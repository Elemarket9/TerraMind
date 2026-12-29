# BARSACK native Harvester integration

This is an incremental integration of the founder-supplied Harvester v0.2 design.
It keeps the existing Python Vault and NOAA parser rather than creating a second
storage contract. The source SHA-256 helper is reused; the initial transport and
publication path is deliberately narrow and fail-closed. It is **not** the full
v0.2 catalog/SDR engine, and Phase 1 is not complete.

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
  transient staging parts are removed. Durable queued acquisitions preserve
  separately verified partial prefixes; ordinary direct batches restart from zero.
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

## Durable acquisition queue and verified range resume

The Python standard-library SQLite scheduler is an orchestration layer only:
the C++ executable performs all payload transfer, prefix checkpointing, hashing,
quota enforcement and publication. One durable job runs at a time in this first
queue release; independent direct HTTPS batches still use native multi-transfer
concurrency. Use the same local Vault across restarts.

```sh
python3 -m terramind queue-add https://www.ncei.noaa.gov/pub/data/ghcn/daily/ghcnd-stations.txt   --provider NOAA-GHCN-Daily --version unknown --format ghcn-native-text   --rights source-terms-review-required --level provider-native-dataset-file
python3 -m terramind queue-status
python3 -m terramind queue-run --quota-bytes 1073741824 --limit 100
python3 -m terramind queue-retry JOB_ID
python3 -m terramind queue-run
```

- Jobs and their request checksums persist in the local Vault database using
  SQLite WAL and FULL synchronous transactions. Duplicate enqueue returns the
  same job ID unless `--repeat` explicitly requests a new acquisition.
  A verified, committed acquisition is reconciled after a crash between native
  publication and scheduler commit. The lock is inherited by the native child,
  preventing racing workers even if the original scheduler process dies.
- A resumable acquisition checkpoint binds an immutable request fingerprint,
  strong ETag, complete declared length, durable prefix size and prefix SHA-256.
  Checkpoints are atomically replaced and synced roughly every MiB; the final
  complete payload is rehashed from disk. After an interruption, uncommitted
  tail bytes are truncated and the saved prefix is verified. Invalid prefixes
  restart from zero rather than being silently trusted.
- Resume sends Range and If-Range only with a strong validated ETag and known
  complete length. HTTP 206 must match the saved ETag, exact Content-Range and
  remaining Content-Length. If a server returns a full 200 instead or indicates
  416, the partial is discarded and a fresh full request is attempted once.
  Weak/missing validators, unknown-length responses and unverified checkpoints
  never cause partial concatenation. A provider-supplied expected SHA-256 is
  checked when supplied.
- Interrupted RUNNING jobs recover on the next `queue-run`. A normal network
  failure or rate limit becomes FAILED and requires explicit `queue-retry`
  after respecting the provider's limits. There is no unattended retry storm.
  Queue status is readable during work.
- The scheduler does not claim provider authenticity from hashes: TLS, provider
  metadata and version validators are evidence with the usual trust boundary.
  Queue DB and checkpoints are local operational state, not public observations.
  Quotas are native acquisition logical-file-byte limits; queue management and
  subsequent decoded output can grow separately.

## Next evidence-gated work

Parallel durable scheduling with per-source rate limits, source-specific
authenticated catalog adapters with paging, richer structured spatial/time
provenance, precise
sensor metadata, native Windows support, and independent replication.
Do not enable synthetic SDR capture in the real observation pipeline.
Optional hardware input requires lawful scientific capture, explicit hardware
and observation metadata, and verified samples. No forecasts are made yet.
