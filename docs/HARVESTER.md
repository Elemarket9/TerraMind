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
follow redirects. Optional provider credentials for direct HTTPS products are
read only from local environment variables, as documented below.

## Correctness boundaries

- C++ libcurl multi with global concurrency configurable 1–16; at most two
  connections per host. All payload bytes stream into local staging; no synthetic
  observations are generated. HTTPS certificates are verified. Full HTTP 200 responses with identity content encoding are accepted; only
  queued resume mode accepts a separately verified HTTP 206. Redirects,
  throttling and other errors are never published as data.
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
quota enforcement and publication. The durable queue now uses the C++ multi-transfer loop with a shared byte quota,
  configurable global and per-host concurrency, and round-robin scheduling that
  avoids starving jobs for other sources. A HTTP 429/503 stops additional starts
  for the throttled host during that batch. Use the same local Vault across restarts.

```sh
python3 -m terramind queue-add https://www.ncei.noaa.gov/pub/data/ghcn/daily/ghcnd-stations.txt   --provider NOAA-GHCN-Daily --version unknown --format ghcn-native-text   --rights source-terms-review-required --level provider-native-dataset-file
python3 -m terramind queue-status
python3 -m terramind queue-run --quota-bytes 1073741824 --limit 100 --concurrency 4 --per-host 2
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

## NASA Earthdata and Copernicus Data Space catalog adapters

Use bounded time and optional spatial windows, not unlimited catalog crawling.
NASA CMR Search-After and CDSE OData nextLink pagination preserve native catalog
pages and spatial/time metadata. The index deduplicates stable product IDs and
rejects changed revisions and pagination loops. Example windows are illustrative,
not geographical defaults.

```sh
python3 -m terramind discover nasa MOD021KM --start 2024-05-03T00:00:00Z --end 2024-05-04T00:00:00Z --bbox=-5,45,10,55 --limit 5
python3 -m terramind discover copernicus SENTINEL-2 --start 2024-05-03T00:00:00Z --end 2024-05-04T00:00:00Z --bbox=-5,45,10,55 --limit 5
python3 -m terramind catalog-entries CATALOG_SHA256
python3 -m terramind replay-catalog CATALOG_SHA256
python3 -m terramind catalog-queue CATALOG_SHA256 0 --rights REVIEWED_TERMS --format NATIVE_FORMAT --level UNKNOWN --max-bytes 536870912
python3 -m terramind queue-run
```

The catalog index contains metadata, not actual satellite measurements. An
operator chooses a direct candidate and supplies actual rights/format metadata
rather than guessing. The NASA token, if required, is supplied locally as
`TERRAMIND_NASA_TOKEN` together with the exact authorized HTTPS authority
`TERRAMIND_NASA_TOKEN_HOST`. The CDSE product endpoint requires
`TERRAMIND_CDSE_TOKEN`. The C++ worker attaches a token only to the exact
configured/official authority; it never stores token values in the queue,
logs, Vault, command arguments, or repository. Redirects are refused, including
credential-bearing ones. Some provider product access requires validated
redirect/authentication workflow support; real authorized payload tests await
operator-issued credentials. Do not transfer tokens through chat or commit them.

Official API references: [NASA CMR Search](https://cmr.earthdata.nasa.gov/search/site/docs/search/api.html),
[CDSE OData](https://documentation.dataspace.copernicus.eu/APIs/OData.html),
[CDSE token generation](https://documentation.dataspace.copernicus.eu/APIs/Token.html).

## First Barsack pattern algorithm

```sh
python3 -m terramind analyze SNAPSHOT_SHA256 --window 90 --min-history 20 --threshold 4
python3 -m terramind analysis-results ANALYSIS_SHA256
python3 -m terramind replay-analysis ANALYSIS_SHA256
```

The rolling median/MAD algorithm scores each eligible observation using only
previous observations of that station/element/unit, then updates the bounded
window. Missing, unknown-unit and flagged values remain in the input Vault,
not silently imputed. Zero dispersion is explicitly distinguished instead of
dividing by zero. Results are candidate deviations, not proven discoveries,
scientific laws, causal relations or forecasts; evaluation still needs
seasonality-aware controls and independent holdouts.

## Next evidence-gated work

Public NOAA GOES catalog, native decoding and temporal/spatial pattern memory are implemented: [satellite guide](SATELLITE.md). Verified account-authorized NASA/CDSE downloads, more native format decoders,
richer structured spatial/time provenance, calibrated anomaly evaluation, precise
sensor metadata, native Windows support, and independent replication.
Do not enable synthetic SDR capture in the real observation pipeline.
Optional hardware input requires lawful scientific capture, explicit hardware
and observation metadata, and verified samples. No forecasts are made yet.
