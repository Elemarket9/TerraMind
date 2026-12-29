# Phase 1: Barsack Foundation

Status: initial local-first implementation, not phase completion. This implementation is a foundation for future scientific discovery; no trained models, forecasts, or discovered laws are claimed.

## Run a local node

Requirements: Python 3.10+ and a local filesystem that supports atomic hard links (e.g. NTFS, ext4, APFS). No database server, GPU, account, payment, third-party package, or cloud deployment is required.

```sh
git clone https://github.com/Elemarket9/TerraMind.git
cd TerraMind
python -m terramind --help
python -m unittest discover -s tests -v
```

NOAA's GHCN-Daily archive supplies station-based daily summaries from around the world. These are not unprocessed instrument signals. TerraMind preserves their original bytes and measurement, quality, and source flags. We do not fill in missing uncertainty, calibration, dates, or unknown units. Source observations are not model labels.

Identify a station ID by consulting the [global station catalog](https://www.ncei.noaa.gov/pub/data/ghcn/daily/ghcnd-stations.txt). Replace STATION_ID below with its actual 11-character value. There is no preset country or region.

```sh
python -m terramind fetch-ghcn STATION_ID
```

An address is printed on success. Substitute the complete output for SNAPSHOT_SHA256.

```sh
python -m terramind verify SNAPSHOT_SHA256
python -m terramind replay SNAPSHOT_SHA256
python -m terramind manifest SNAPSHOT_SHA256
python -m terramind observations SNAPSHOT_SHA256 > observations.jsonl
```

The verification command checks the SHA-256 of the immutable manifest and referenced blobs. Replay independently re-derives observations from the locally archived input bytes and requires the identical manifest address. It does not fetch a newer provider version.

For offline operation with existing station, daily, and version files:

```sh
python -m terramind ingest-ghcn STATION_ID --stations ghcnd-stations.txt --daily STATION_ID.dly --version ghcnd-version.txt
```

The NOAA downloader checks format, size, source host, and dataset version before and after its reads. Downloaded and manually supplied input provenance are distinguished. For manual ingestion source URLs identify expected references, not independently authenticated origin.

## Node storage and future distribution

Default node data are located in .terramind-vault (ignored by Git), with SHA-256 addressed objects and manifests. Each snapshot includes input blob addresses, exact source version text, station metadata, output blob address, transform version and counts for missing values, provider flags, local flagged values, and unknown units. The Vault publishes files atomically without overwriting an existing address and checks integrity on read. The address identifies content, not trusted authorship.

A copy of the vault can be moved to another independent node and verified/replayed offline, subject to dataset rights. No central service is needed for this. Peer discovery, signed provenance attestations, replication protocols, distributed model sharing, and community governance are future work, not claimed features.

The initial implementation limits each source to 32 MiB and output to 128 MiB for ordinary computers; use smaller datasets or partition before ingesting larger records. Do not add raw datasets or local node stores to the public repository. Keep backups; content verification detects corruption but does not recover lost data.

Important: GHCN daily data contain quality-controlled summaries, not raw sensor waveforms; future BARSACK adapters should also support lower-level satellite, ocean, seismic, hydrological, and ecological observations when available. Source quality flags remain visible and suspicious values are not silently rewritten. Negative precipitation/snow quantities are flagged while preserving their original representation. Station catalog coordinates are a metadata snapshot, not proof the historical station never moved.

## Sources and data rights

- [GHCN-Daily source and description](https://www.ncei.noaa.gov/products/land-based-station/global-historical-climatology-network-daily).
- [GHCN-Daily fixed-width format and source flags](https://www.ncei.noaa.gov/pub/data/ghcn/daily/readme.txt).
- [Dataset citation DOI](https://doi.org/10.7289/V5D21VHZ).

Check source terms and country/source-specific rights before redistributing data. Apache-2.0 licenses TerraMind code, not independently provided observations.

## Phase 1 remaining work before gate

- Native acquisition envelope and bounded C++ transport are now available: see [Harvester integration](HARVESTER.md). Richer structured observation envelopes for additional sources remain.
- Satellite imagery, hydrology, ocean and other adapters; retain native coordinate grids, calibration and time resolution.
- Streaming storage for larger data, bounds checking and interruption/recovery tests on supported Windows and Linux filesystems.
- Independent reproducibility, provenance review and data-rights verification.
- Source catalog discovery and operator-selected spatial/time windows, including spatial and temporal validation.

No calendar deadline. Phase 1 completes only when the evidence gate in the charter is satisfied.
