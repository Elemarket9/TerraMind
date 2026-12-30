# Sentinel scientific acquisition and replay

TerraMind now has an independent **Sentinel catalogue worker**, not a satellite
control system. It samples bounded daily public Copernicus OData pages; each
mission or orbit-calibration lane has independent persisted progress and retry
state. A provider-wide rate limit pauses Sentinel requests only, not DREAM.
Partial pages are expressly marked `more: true`; no claim of global exhaustiveness.
The dedicated volume is separate from DREAM, research and sky-watch. No
credentials are needed for catalogue metadata. Real product bytes are different
from catalogue records; they must be acquired under the provider's access terms.

## Mission coverage

| Mission | Scientific purpose | Current decoder scope |
|---|---|---|
| Sentinel-1 | radar/environmental changes | calibrated terrain-corrected linear gamma0 GeoTIFF and binary valid raster, not raw GRD/SLC processing |
| Sentinel-2 | land/vegetation | native georeferenced L2A JP2 or calibrated BOA GeoTIFF with matching SCL clear-land/water mask; explicit scale and offset, no implicit resampling |
| Sentinel-3 | oceans | documented SLSTR GHRSST SST and along-track L2P sea-level anomaly profiles |
| Sentinel-5P | atmosphere | documented TROPOMI NO2 retrieval with QA and geolocation |
| Sentinel-6 | oceans | documented EUMETSAT/CLS L2P SLA profile; not arbitrary native grouped P4 HR/LR products |
| Precise orbit metadata | scientific image calibration | bounded Earth Explorer EOF orbit quality/coverage checks; separate historical Sentinel-6A SP3-d L40 profile (not S6B or arbitrary SP3) |

S2 precise orbit archive availability is provider-dependent. Copernicus states
AUX_POEORB is currently unavailable; a zero catalogue page is not a missing
satellite. See the official [Sentinel-2 product documentation](https://documentation.dataspace.copernicus.eu/Data/SentinelMissions/Sentinel2.html).
The POD readers summarize metadata only; no tracking/pass prediction, targeting,
control or command capability.

## Usage

Install optional scientific decoders for Python 3.12:

```sh
python -m pip install -r requirements-sentinel.txt
python -m pip install .
terramind-sentinel-watch --vault ./sentinel-vault --once
terramind-sentinel-watch --vault ./sentinel-vault --status
terramind-sentinel --vault ./sentinel-vault catalog --lane s2 --start 2026-12-26T00:00:00Z --end 2026-12-27T00:00:00Z
```

All command paths accept `--help`. Optional catalogue `--family` narrows to S1 GRD/RTC, S2 MSIL2A/MSIL1C, S3 SL_2_WST/SR_2_WAT/OL_2_WFR, S5P L2__NO2/L2__O3/L2__CO, or S6 P4_2/MW_2. Not all listed product families have native decoders; discovery is not decoding. Catalogue replay requires the identical
lane/date/page-size spec and the returned acquisition address. Use the declared
metadata query and selected canonical product UUID; `download` requires an
operator-provided **CDSE_ACCESS_TOKEN** environment variable from a free
Copernicus account. Do not put credentials into the code, URL, or command line.
Large products need an exact provider member path or a previously authorized
calibrated local export. Downloads are size-bounded and explicit; no system
automatically downloads every product. Unsupported raw products fail closed.

```sh
terramind-sentinel --vault ./sentinel-vault catalog-replay --lane s2 --start 2026-12-26T00:00:00Z --end 2026-12-27T00:00:00Z PAGE
terramind-sentinel --vault ./sentinel-vault download --lane s2 --start 2026-12-26T00:00:00Z --end 2026-12-27T00:00:00Z PAGE PRODUCT_ID --member PRODUCT.SAFE/EXACT_MEMBER.tif
terramind-sentinel --vault ./sentinel-vault decode-netcdf ACQUISITION s5p-no2 --count 100
terramind-sentinel --vault ./sentinel-vault decode-pod ACQUISITION
terramind-sentinel --vault ./sentinel-vault decode-raster ACQUISITION --metadata calibration.json --quality-acquisition QUALITY_ACQUISITION
terramind-sentinel --vault ./sentinel-vault analyze-raster TARGET HISTORY1 HISTORY2 HISTORY3
terramind-sentinel --vault ./sentinel-vault replay MANIFEST
```

The raster metadata schema requires mission, platform, product_type, product_id,
processing_baseline, band, quantity, unit, scale, offset, start/end, calibration_source,
quality_policy and quality_source; for radar also view_geometry. Optional member,
quality_member and window select exact bounded native source pixels. Read
`sentinel_raster.validate_metadata` for precise contract. It is operator-declared
calibration provenance, not a substitute for calibration performed by ESA or
an approved processor. Different grids, incompatible acquisition geometry or
overlapping temporal windows cannot be silently compared.

Raster EAGLE EYE screening uses past-only median/MAD on matched grids, with
quality masks and contiguous candidate areas. CHALLENGER independently replays
inputs and derived evidence; these are exploratory candidate changes, not a
hazard warning or validated physical cause. NetCDF and orbit readers preserve
units, metadata, masks and typed evidence; no unsupported cross-domain inference.

## Evidence boundaries and access

Actual Copernicus catalogues were queried for all five science missions and
separate POD lanes. Nine requests succeeded: three records per science mission and three per S1/S3/S6 POD lane; S2 POD returned zero. Eight nonempty pages were truncated by the deliberate three-record bound. This proves metadata availability only. Deterministic
synthetic product fixtures exercise the decoders; authenticated production
downloads and physical calibration remain to be verified with valid CDSE access.
Sentinel product evidence is local-only pending source-rights review;
no token, target coordinates or private evidence are included in code releases.
Sources: [CDSE OData](https://documentation.dataspace.copernicus.eu/APIs/OData.html),
[token generation](https://documentation.dataspace.copernicus.eu/APIs/Token.html),
[Sentinel mission documentation](https://documentation.dataspace.copernicus.eu/Data.html).
