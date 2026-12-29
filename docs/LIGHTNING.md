# Heterogeneous observation streams: ABI radiance and GLM lightning

TerraMind now reads native products from **two different instruments** on
GOES-R satellites. The ABI Level 1b radiance and GLM Level 2 LCFA products are
measurement-derived, not unprocessed raw detector signals; original NetCDF
files are archived unchanged in the Vault. GLM LCFA records groups, flashes,
and events; this increment decodes the provider's flash-level summaries,
not a replacement lightning classification or a ground-strike detector.

Sources: [NOAA GLM L2 product metadata](https://www.ncei.noaa.gov/access/metadata/landing-page/bin/iso?id=gov.noaa.ncdc%3AC01527),
[NOAA ABI/GLM archive information](https://www.ncei.noaa.gov/products/goes-terrestrial-weather-abi-glm),
and [GLM gridded product description](https://vlab.noaa.gov/documents/3553989/3560833/GLM_Gridded_Product_Description.pdf/42e30c9f-da53-c51d-f3a6-66a5579314c6).
The latter explains why centroids are not the same as flash extent or
a fully corrected ABI footprint.

## Local workflow

Use the existing Harvester and optional satellite dependencies. No API
credential or inference server is necessary for the public NOAA bucket.

```sh
python -m terramind discover-glm 19 --hour 2025-07-19T12:00:00Z --limit 18 --page-size 6
python -m terramind replay-catalog CATALOG
python -m terramind catalog-entries CATALOG
python -m terramind catalog-queue CATALOG 0 --rights NOAA-open-data-review-required --format netCDF4 --level L2-LCFA --max-bytes 10485760
python -m terramind queue-run --concurrency 4 --per-host 2
python -m terramind decode-glm ACQUISITION_SHA256
python -m terramind replay-lightning GLM_ADDRESS
python -m terramind join-scene --rasters ABI_A ABI_B --lightning GLM_A GLM_B
python -m terramind manifest SCENE_CONTEXT_ADDRESS
python -m terramind replay-lightning SCENE_CONTEXT_ADDRESS
```

Flash decoding validates public source authority, product identity, filename
coverage, explicit time units and provider flags, and preserves local flash ID,
first/last event times (including valid pre-product negative offsets), centroid,
area, energy and quality exclusions. Product-local IDs are not globally unique.
Original bytes and metadata remain immutable; masked fields are null, never
fabricated zero measurements. Files with no usable records are valid evidence of
limited coverage, not proof of no lightning.

## Conservative join

- Bound the number and sizes of input products and require same platform, same
  ABI native grid and band, unique product references and nonoverlapping file
  coverage within each stream.
- Use only good-quality GLM records whose **whole flash interval** falls within
  an ABI scene's recorded scan bounds. Intervals crossing scan boundaries are
  excluded, not forced toward the nearest scene.
- Forward-project the nominal GLM latitude/longitude onto the ABI geostationary
  sweep-x ellipsoid, reject points outside the visible Earth or pixel edges,
  and locate the containing native cell even on descending axes. Preserve actual
  flash time, source references, source-local ID, centroid, energy and area, and
  sample calibrated ABI radiance only where its native quality mask is good.
- Retain counts of rejected inputs and matching records. No filling outside
  the measured bounds or creating ground-strike or absence-of-lightning labels.

This is **scene context**, not exact simultaneity at each pixel: ABI scans take
time and GLM centroids can represent broad areas and have cloud-height/parallax
effects. The simple nominal ellipsoid transform does not correct for cloud
height or reconstruct flash footprints. The two instruments share a platform
and provider, and the selected scenes are not a random sample of global weather.
A model needs independently calibrated footprints, per-pixel acquisition times,
coverage, spatial and temporal holdouts and independent replication before
causal or predictive claims. Unmatched records are not negative labels.

## Independent geometry check

The mathematical forward projection was compared against PROJ (pyproj 3.7.2,
used for independent validation only, not a required runtime dependency) on
all 4,611 usable flash centroids from the archived real GLM sample.
Maximum absolute scan-angle difference: 9.53e-15 radians. This tests the
nominal ellipsoid geometry, not the intrinsic geolocation of the sensor.
