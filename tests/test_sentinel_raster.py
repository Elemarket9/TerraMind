"""Temporary provider-shaped fixtures prove decoding/replay, not live observations."""

import importlib.util
import tempfile
import unittest
import zipfile
from datetime import datetime, timedelta, timezone
from io import BytesIO
from pathlib import Path

from terramind.goes import load_array
from terramind.sentinel_raster import analyze, decode, replay, validate_metadata
from terramind.vault import IntegrityError, Vault

SCIENCE = all(importlib.util.find_spec(x) is not None for x in ("numpy", "rasterio", "scipy"))


@unittest.skipUnless(SCIENCE, "Install optional Sentinel raster requirements")
class SentinelRasterTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.vault = Vault(Path(self.tmp.name))
        self.counter = 0

    def tif(self, values, dtype="uint16", nodata=None, shift=0, scale=1, offset=0):
        import numpy as np
        import rasterio
        from rasterio.io import MemoryFile

        a = np.array(values, dtype=dtype)
        with MemoryFile() as m:
            with m.open(
                driver="GTiff",
                width=a.shape[1],
                height=a.shape[0],
                count=1,
                dtype=dtype,
                nodata=nodata,
                crs="EPSG:32630",
                transform=rasterio.transform.from_origin(500000 + shift, 1000000, 20, 20),
            ) as ds:
                ds.write(a, 1)
                ds.scales = [scale]
                ds.offsets = [offset]
            return m.read()

    def source(self, raw, provider="Copernicus-CDSE"):
        self.counter += 1
        return self.vault.publish_manifest(
            {
                "schema": "terramind.acquisition.v1",
                "acquisition_id": f"{self.counter:032x}",
                "started_at": "2025-11-01T00:00:00Z",
                "acquired_at": "2025-11-01T00:00:00Z",
                "origin": "local_file",
                "metadata_origin": "operator_supplied",
                "source_uri": "fixture",
                "provider": provider,
                "dataset_version": "fixture",
                "format": "GeoTIFF",
                "rights": "test-only",
                "processing_level": "calibrated fixture",
                "content_type": "application/octet-stream",
                "etag": "",
                "last_modified": "",
                "expected_sha256": None,
                "byte_size": len(raw),
                "sha256": self.vault.put(raw),
            }
        )

    def meta(self, mission=2, day=1):
        begin = datetime(2025, 10, day, 0, 0, tzinfo=timezone.utc)
        metadata = {
            "mission": f"Sentinel-{mission}",
            "platform": f"S{mission}A",
            "product_type": "L2A" if mission == 2 else "RTC",
            "product_id": f"fixture-{mission}-{day}",
            "processing_baseline": "fixture-v1",
            "band": "B05" if mission == 2 else "VV",
            "quantity": "boa_reflectance" if mission == 2 else "gamma0_terrain_linear_power",
            "unit": "1",
            "scale": "0.0001" if mission == 2 else "1",
            "offset": "-0.1" if mission == 2 else "0",
            "start": begin.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "end": (begin + timedelta(seconds=1)).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "calibration_source": "test fixture explicit scale/offset; no actual products",
            "quality_policy": "s2-scl-clear-land-water" if mission == 2 else "s1-binary-valid",
            "quality_source": "test fixture mask",
        }
        if mission == 1:
            metadata["view_geometry"] = "fixture same geometry"
        return metadata

    def s2(self, day, values, flags=None, shift=0):
        raw = self.source(self.tif(values, nodata=0, shift=shift, scale=0.0001, offset=-0.1))
        q = self.source(
            self.tif(flags if flags is not None else [[4, 4], [4, 4]], dtype="uint8", shift=shift)
        )
        return decode(self.vault, raw, self.meta(day=day), q)

    def test_optical_scale_offset_cloud_and_nodata(self):
        import numpy as np

        a = self.s2(1, [[500, 2000], [0, 1000]], [[4, 9], [4, 6]])
        m = self.vault.verify(a)
        arr = m["arrays"]
        self.assertEqual(m["usable_pixels"], 2)
        np.testing.assert_array_equal(
            load_array(self.vault, arr["packed"], np), [[500, 2000], [0, 1000]]
        )
        np.testing.assert_array_equal(
            load_array(self.vault, arr["quality_flags"], np), [[4, 9], [4, 6]]
        )
        np.testing.assert_array_equal(load_array(self.vault, arr["usable"], np), [[1, 0], [0, 1]])
        np.testing.assert_allclose(
            load_array(self.vault, arr["physical"], np), [[-0.05, 0], [0, 0]]
        )
        self.assertEqual(replay(self.vault, a), a)
        self.assertEqual(m["metadata_origin"], "operator_supplied_product_interpretation")

    def test_native_jp2_optical_members_with_explicit_scale_and_nodata(self):
        import numpy as np
        import rasterio
        from rasterio.io import MemoryFile

        def jp2(values, dtype):
            a = np.array(values, dtype=dtype)
            with MemoryFile() as m:
                with m.open(
                    driver="JP2OpenJPEG",
                    width=2,
                    height=2,
                    count=1,
                    dtype=dtype,
                    crs="EPSG:32630",
                    transform=rasterio.transform.from_origin(500000, 1000000, 20, 20),
                    REVERSIBLE="YES",
                    QUALITY=100,
                    CODEC="JP2",
                    GEOJP2="YES",
                    GMLJP2="YES",
                ) as ds:
                    ds.write(a, 1)
                return m.read()

        data = self.source(jp2([[0, 500], [2000, 1000]], "uint16"))
        flags = self.source(jp2([[4, 4], [9, 6]], "uint8"))
        a = decode(self.vault, data, self.meta(), flags)
        record = self.vault.verify(a)
        self.assertEqual(record["native"]["driver"], "JP2OpenJPEG")
        np.testing.assert_array_equal(
            load_array(self.vault, record["arrays"]["usable"], np), [[0, 1], [0, 1]]
        )
        np.testing.assert_allclose(
            load_array(self.vault, record["arrays"]["physical"], np), [[0, -0.05], [0, 0]]
        )
        self.assertEqual(replay(self.vault, a), a)
        with self.assertRaisesRegex(IntegrityError, "only for L2A"):
            decode(self.vault, data, self.meta(1), flags)

    def test_radar_power_no_amplitude_or_mask_guess(self):
        import numpy as np

        data = self.source(self.tif([[0.25, 0.5], [-1, 0.125]], dtype="float32", nodata=-1))
        q = self.source(self.tif([[1, 0], [1, 1]], dtype="uint8"))
        a = decode(self.vault, data, self.meta(1), q)
        m = self.vault.verify(a)
        np.testing.assert_array_equal(
            load_array(self.vault, m["arrays"]["usable"], np), [[1, 0], [0, 1]]
        )
        np.testing.assert_allclose(
            load_array(self.vault, m["arrays"]["physical"], np), [[0.25, 0], [0, 0.125]]
        )
        self.assertEqual(replay(self.vault, a), a)
        with self.assertRaises(IntegrityError):
            decode(self.vault, data, {**self.meta(1), "product_type": "GRD"}, q)
        with self.assertRaises(IntegrityError):
            decode(self.vault, data, self.meta(1), None)

    def test_grid_and_calibration_reject_conflict(self):
        data = self.source(self.tif([[1000, 2000], [3000, 4000]], scale=0.0001, offset=-0.1))
        q = self.source(self.tif([[4, 4], [4, 4]], dtype="uint8", shift=20))
        with self.assertRaisesRegex(IntegrityError, "grid differs"):
            decode(self.vault, data, self.meta(), q)
        q = self.source(self.tif([[4, 4], [4, 4]], dtype="uint8"))
        with self.assertRaisesRegex(IntegrityError, "calibration disagree"):
            decode(self.vault, data, {**self.meta(), "offset": "0"}, q)
        unknown = self.source(self.tif([[4, 15], [4, 4]], dtype="uint8"))
        with self.assertRaisesRegex(IntegrityError, "Unknown Sentinel-2"):
            decode(self.vault, data, self.meta(), unknown)

    def test_zip_exact_member_and_window(self):
        import numpy as np

        bio = BytesIO()
        with zipfile.ZipFile(bio, "w", compression=zipfile.ZIP_DEFLATED) as z:
            z.writestr("product/measurement.tif", self.tif([[1000, 2000], [3000, 4000]]))
            z.writestr("product/SCL.tif", self.tif([[4, 4], [4, 4]], dtype="uint8"))
        ref = self.source(bio.getvalue())
        meta = {
            **self.meta(),
            "member": "product/measurement.tif",
            "quality_member": "product/SCL.tif",
            "window": [1, 1, 1, 1],
        }
        a = decode(self.vault, ref, meta, ref)
        record = self.vault.verify(a)
        self.assertEqual(record["total_pixels"], 1)
        np.testing.assert_allclose(
            load_array(self.vault, record["arrays"]["physical"], np), [[0.3]]
        )
        self.assertEqual(replay(self.vault, a), a)
        with self.assertRaises(IntegrityError):
            decode(self.vault, ref, {**meta, "member": "../measurement.tif"}, ref)
        with self.assertRaises(IntegrityError):
            decode(self.vault, ref, {**meta, "member": "product/no.tif"}, ref)

    def test_history_mask_past_only_and_duplicate_sources(self):
        import numpy as np

        past = [self.s2(d, [[1000, 2000], [3000, d * 100 + 1000]]) for d in (1, 2, 3)]
        target = self.s2(4, [[2000, 2000], [3000, 9000]], [[4, 4], [4, 9]])
        a = analyze(self.vault, target, list(reversed(past)))
        m = self.vault.verify(a)
        self.assertEqual(m["counts"]["candidate_pixels"], 1)
        np.testing.assert_array_equal(
            load_array(self.vault, m["arrays"]["candidate"], np), [[1, 0], [0, 0]]
        )
        self.assertEqual(replay(self.vault, a), a)
        with self.assertRaisesRegex(IntegrityError, "strictly earlier"):
            analyze(self.vault, past[1], [past[0], past[2]], 2)
        shifted = self.s2(5, [[2000, 2000], [3000, 9000]], shift=20)
        with self.assertRaisesRegex(IntegrityError, "comparable"):
            analyze(self.vault, shifted, past)

    def test_public_stac_instant_and_asset_binding(self):
        import json

        from terramind.sentinel_raster import earthsearch_metadata

        def remote(raw, uri, fmt):
            local = self.vault.manifest(self.source(raw, provider="Element84-EarthSearch"))
            return self.vault.publish_manifest(
                {**local, "origin": "https", "source_uri": uri, "format": fmt}
            )

        prefix = "https://sentinel-cogs.s3.us-west-2.amazonaws.com/fixture/"
        band = prefix + "B11.tif"
        scl = prefix + "SCL.tif"
        item = {
            "id": "fixture",
            "collection": "sentinel-2-l2a",
            "properties": {
                "platform": "sentinel-2a",
                "datetime": "2025-10-01T00:00:00Z",
                "s2:product_type": "S2MSI2A",
                "s2:processing_baseline": "05.12",
                "proj:epsg": 32630,
            },
            "assets": {
                "swir16": {
                    "href": band,
                    "proj:shape": [2, 2],
                    "proj:transform": [20, 0, 500000, 0, -20, 1000000],
                    "eo:bands": [{"name": "B11"}],
                    "raster:bands": [{"scale": 0.0001, "offset": -0.1, "nodata": 0}],
                },
                "scl": {
                    "href": scl,
                    "proj:shape": [2, 2],
                    "proj:transform": [20, 0, 500000, 0, -20, 1000000],
                    "raster:bands": [{"nodata": 0}],
                },
            },
        }
        stac = remote(
            json.dumps({"features": [item]}).encode(),
            "https://earth-search.aws.element84.com/v1/search?collections=sentinel-2-l2a",
            "stac-json",
        )
        meta = earthsearch_metadata(self.vault, stac, "fixture", "swir16")
        self.assertEqual(meta["start"], meta["end"])
        a = remote(self.tif([[2000, 3000], [0, 1000]], nodata=0), band, "sentinel-raster")
        b = remote(self.tif([[4, 9], [4, 6]], dtype="uint8", nodata=0), scl, "sentinel-raster")
        result = decode(self.vault, a, meta, b)
        self.assertEqual(self.vault.verify(result)["usable_pixels"], 2)
        self.assertEqual(replay(self.vault, result), result)
        with self.assertRaisesRegex(IntegrityError, "STAC metadata"):
            decode(self.vault, a, {**meta, "offset": "0"}, b)
        with self.assertRaisesRegex(IntegrityError, "STAC band/quality"):
            decode(self.vault, b, meta, a)

    def test_catalogue_bound_assets_reject_wrong_product_and_raw_grd(self):
        import json

        from terramind.sentinel_source import Query, retrieve, search

        uid = "1bc131b8-9534-40c7-9032-20e34986c10a"
        q = Query("s2", "2025-10-01T00:00:00Z", "2025-10-02T00:00:00Z", limit=1)
        name = "S2A_MSIL2A_20251001T000000_fixture.SAFE"
        record = {
            "value": [
                {
                    "Id": uid,
                    "Name": name,
                    "ContentDate": {"Start": "2025-10-01T00:00:00Z", "End": "2025-10-01T00:00:01Z"},
                    "Online": True,
                }
            ]
        }
        page = search(
            self.vault, q, fetcher=lambda url, **kwargs: (json.dumps(record).encode(), {})
        )["page"]
        data = self.tif([[1000, 2000], [3000, 4000]])
        flags = self.tif([[4, 4], [4, 4]], dtype="uint8")
        a = retrieve(
            self.vault,
            q,
            page,
            uid,
            token="fixture",
            member="B05.tif",
            fetcher=lambda url, **kwargs: (data, {}),
        )
        b = retrieve(
            self.vault,
            q,
            page,
            uid,
            token="fixture",
            member="SCL.tif",
            fetcher=lambda url, **kwargs: (flags, {}),
        )
        meta = {**self.meta(), "product_id": name}
        r = decode(self.vault, a, meta, b)
        self.assertEqual(replay(self.vault, r), r)
        with self.assertRaisesRegex(IntegrityError, "product identity mismatch"):
            decode(self.vault, a, {**meta, "product_id": "another"}, b)
        with self.assertRaisesRegex(IntegrityError, "observation time mismatch"):
            decode(self.vault, a, {**self.meta(day=2), "product_id": name}, b)
        # The catalog name proves that these bytes are not from an RTC product;
        # even a crafted operator declaration may not re-label a raw GRD asset.
        q = Query("s1", "2025-10-01T00:00:00Z", "2025-10-02T00:00:00Z", limit=1)
        name = "S1A_IW_GRDH_fixture.SAFE"
        record["value"][0]["Name"] = name
        page = search(
            self.vault, q, fetcher=lambda url, **kwargs: (json.dumps(record).encode(), {})
        )["page"]
        a = retrieve(
            self.vault,
            q,
            page,
            uid,
            token="fixture",
            member="VV.tif",
            fetcher=lambda url, **kwargs: (data, {}),
        )
        b = retrieve(
            self.vault,
            q,
            page,
            uid,
            token="fixture",
            member="mask.tif",
            fetcher=lambda url, **kwargs: (flags, {}),
        )
        with self.assertRaisesRegex(IntegrityError, "processing level"):
            decode(self.vault, a, {**self.meta(1), "product_id": name}, b)

    def test_reject_bad_metadata_or_unbounded_window(self):
        for edit in (
            {"scale": "nan"},
            {"scale": "0"},
            {"unit": "dB"},
            {"window": [0, 0, 50000, 50000]},
            {"quantity": "dn"},
        ):
            with self.assertRaises(IntegrityError):
                validate_metadata({**self.meta(), **edit})

    def test_replay_detects_forged_interpretation(self):
        a = self.s2(1, [[1000, 2000], [3000, 4000]])
        m = self.vault.verify(a)
        m["usable_pixels"] = 0
        forged = self.vault.publish_manifest(m)
        with self.assertRaises(IntegrityError):
            replay(self.vault, forged)


if __name__ == "__main__":
    unittest.main()
