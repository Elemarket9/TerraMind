# Barsack native satellite observations and pattern memory

This pipeline uses real, publicly accessible [NOAA GOES-R ABI Level 1b radiance
products](https://www.ncei.noaa.gov/access/metadata/landing-page/bin/iso?id=gov.noaa.ncdc%3AC01501)
from the [NOAA Open Data Dissemination archive](https://registry.opendata.aws/noaa-goes/).
GOES is one additional public source, not the project's geographic boundary.
It covers the instrument's native observation footprint; TerraMind's global
roadmap still requires other platforms and modalities.

ABI L1b is calibrated, geolocated instrument radiance, not raw L0 detector
packets. The raw provider NetCDF product is preserved unmodified. No generated
images or test signals enter the observation pipeline.

## Local setup

The Harvester is built as before. Satellite decoding/analysis uses optional
numerical dependencies tested with Python 3.12. The original NOAA station
pipeline remains standard-library-only. Use an independent virtual environment:

```sh
make -C harvester
python3 -m venv .venv-satellite
. .venv-satellite/bin/activate
python -m pip install -r requirements-satellite.txt
python -m unittest discover -s tests -v
```

No inference server, GPU, paid cloud host, account or API credentials are needed
for this public NOAA source. The files originate from an external data archive;
all data and research computation remain local to the operator's node.

## Discover, acquire, decode and replay

Select any supported satellite/UTC hour/scene/channel/mode with available source
data. Example is a GOES-19 Mesoscale-1 channel-13 window, not a built-in region:

```sh
python -m terramind discover-goes 19 --hour 2025-07-19T12:00:00Z --sector M1 --band 13 --limit 6 --page-size 2
python -m terramind catalog-entries CATALOG_SHA256
python -m terramind replay-catalog CATALOG_SHA256
python -m terramind catalog-queue CATALOG_SHA256 0 --rights NOAA-open-data-review-required --format netCDF4 --level L1b-Radiance --max-bytes 10485760
python -m terramind queue-run --concurrency 4 --per-host 2
python -m terramind queue-status
python -m terramind decode-goes ACQUISITION_SHA256
python -m terramind verify RASTER_SHA256
python -m terramind replay-raster RASTER_SHA256
```

The S3 XML catalog is bounded, archived and replayable. Continuation tokens,
object prefix, satellite/channel, listed size and ETag are validated/retained.
The durable C++ Harvester downloads selected public products and verifies
transfer completeness; where the version was taken from the catalog ETag the
decoder rejects a mismatching acquisition ETag. Neither ETag nor self-computed
SHA-256 is claimed as a provider signature.

The NetCDF decoder opens a verified public NOAA native acquisition, checks the
product name/platform, interval, native array shape and projection, and preserves:

- Exact packed Rad, DQF and x/y arrays in explicitly typed little-endian C-order
  immutable blobs, alongside their original metadata, scale and offset.
- Library-decoded calibrated radiance, native x/y scan-angle axes, quality mask,
  band, source timestamps, projection and supplied calibration coefficients.
- Provider-defined good-pixel flags; masked, out-of-range, nonfinite or flagged
  measurements are excluded from derived comparisons, not deleted from the
  original. A derived unusable numeric placeholder is meaningful only with
  the mask, and is never treated as an observed zero.

Independent replay derives precisely the same manifest from archived data with
the same decoder/library versions. A SHA-256 grid identity binds platform,
band, units, projection, full coordinate bytes and dimensions. This initial
decoder bounds native inputs to 128 MiB and raster dimensions to four million
pixels; larger full-disk imagery requires verified tiled decoding before use.
Do not feed arbitrary untrusted HDF/NetCDF files to the native library; the
current decoder is scoped to verified public GOES acquisitions. Source trust,
data rights and independent reproducibility remain separate considerations.

## Spatial-temporal learning: two additional working methods

Acquire and decode consecutive frames of the same aligned scene. Pass the most
recent raster and a list of 2–16 strictly earlier, non-overlapping history frames:

```sh
python -m terramind analyze-raster TARGET_RASTER_SHA256 --history PAST_SHA256_A PAST_SHA256_B PAST_SHA256_C --min-history 3 --threshold 4
python -m terramind manifest ANALYSIS_SHA256
python -m terramind replay-raster-analysis ANALYSIS_SHA256
```

1. **Past-only per-pixel median/MAD.** Compute a robust temporal baseline from
   eligible earlier radiances for each exact native pixel; retain support count,
   reference median/MAD, signed deviation and candidate/eligibility masks.
   Bounded tiled processing excludes unavailable or invalid samples.
2. **Four-neighbor connected components.** Group candidate pixels by native
   adjacency and record group sizes and bounding boxes. This is a spatial
   pattern candidate, not a geographic area estimate or a physical diagnosis.

Missing/invalid quality flags, inadequate history, grid mismatch, overlapping
times and future leakage are detected. No automatic resampling. A zero
dispersion baseline is identified explicitly, not divided by zero. All
operational inputs, arrays, parameters and dependency versions are recorded.

These are exploratory methods, not forecasts, climate conclusions, proven
anomalies or emergency warnings. A five-minute history is deliberately a
software proof, not a scientifically established time scale. Independent
temporal/geographic evaluation, sensor effects, motion, physical context,
seasonality and multiple-testing calibration must precede discovery claims.
