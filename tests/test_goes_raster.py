"""Isolated fixtures validate decoding and scientific data limits, not discoveries."""

from datetime import datetime, timezone, timedelta
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

from terramind.catalog import entries, replay_catalog
from terramind.goes import GoesQuery, discover_goes, parse_goes_page, decode_goes, replay_raster
from terramind.vault import Vault, IntegrityError
from terramind.raster_patterns import analyze_raster, replay_raster_analysis, components

SCIENCE = all(importlib.util.find_spec(n) is not None for n in ("numpy", "netCDF4", "scipy"))


class GoesCatalogTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.vault = Vault(Path(self.tmp.name))
        self.q = GoesQuery(19, "2025-07-19T12:00:00Z", "M1", 13, 6, 2, 1, 2)

    def xml(self, n, token=None, wrong=False):
        prefix = self.q.prefix()
        key = prefix + f"s2025200120{n}258_e2025200120{n}329_c2025200120{n}384.nc"
        return (
            f'<ListBucketResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/">'
            f"<Name>noaa-goes19</Name><Prefix>{prefix}</Prefix><IsTruncated>{'true' if token else 'false'}</IsTruncated>"
            f'<Contents><Key>{key if not wrong else "other.nc"}</Key><Size>42</Size><ETag>"fixture"</ETag></Contents>'
            + (f"<NextContinuationToken>{token}</NextContinuationToken>" if token else "")
            + "</ListBucketResult>"
        ).encode()

    def test_paginated_goes_catalog_replay(self):
        calls = []

        def fetch(url):
            calls.append(url)
            return (self.xml(1, "token") if len(calls) == 1 else self.xml(2)), {
                "content-type": "application/xml"
            }

        address = discover_goes(self.vault, self.q, fetch)
        self.assertEqual(len(entries(self.vault, address)), 2)
        self.assertIn("continuation-token=token", calls[1])
        self.assertEqual(replay_catalog(self.vault, address), address)

    def test_reject_wrong_prefix_and_entities(self):
        for raw in (self.xml(1, wrong=True), b'<!DOCTYPE x [<!ENTITY y "x">]><x>&y;</x>'):
            with self.assertRaises(ValueError):
                parse_goes_page(raw, self.q)


@unittest.skipUnless(SCIENCE, "Install optional requirements-satellite.txt for native raster tests")
class GoesRasterTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.vault = Vault(self.root / "vault")

    def fixture(self, minute, raw_values, quality=None, x_shift=0):
        import numpy as np
        from netCDF4 import Dataset

        minute = int(minute)
        name = f"OR_ABI-L1b-RadM1-M6C13_G19_s202520012{minute:02d}0258_e202520012{minute:02d}0329_c202520012{minute:02d}0384.nc"
        p = self.root / name
        with Dataset(p, "w", format="NETCDF4") as d:
            d.title = "ABI L1b Radiances"
            d.dataset_name = name
            d.platform_ID = "G19"
            d.time_coverage_start = f"2025-07-19T12:{minute:02d}:02.5Z"
            d.time_coverage_end = f"2025-07-19T12:{minute:02d}:03.2Z"
            d.createDimension("y", 2)
            d.createDimension("x", 2)
            d.createDimension("band", 1)
            rad = d.createVariable("Rad", "i2", ("y", "x"), fill_value=4095)
            rad.units = "mW m-2 sr-1 (cm-1)-1"
            rad.scale_factor = np.float32(0.5)
            rad.add_offset = np.float32(-1)
            rad.valid_range = np.array([0, 4094], dtype="i2")
            rad.setncattr("_Unsigned", "true")
            rad.set_auto_maskandscale(False)
            rad[:] = np.array(raw_values, dtype="i2")
            dqf = d.createVariable("DQF", "i1", ("y", "x"), fill_value=-1)
            dqf.flag_values = np.array([0, 1, 2, 3, 4], dtype="i1")
            dqf.flag_meanings = "good_pixel_qf conditionally_usable_pixel_qf out_of_range_pixel_qf no_value_pixel_qf focal_plane_temperature_threshold_exceeded_qf"
            dqf.setncattr("_Unsigned", "true")
            dqf[:] = np.array(quality if quality is not None else [[0, 0], [0, 0]], dtype="i1")
            x = d.createVariable("x", "i2", ("x",))
            x.units = "rad"
            x.scale_factor = np.float32(0.01)
            x.add_offset = np.float32(x_shift)
            x.set_auto_maskandscale(False)
            x[:] = [1, 2]
            y = d.createVariable("y", "i2", ("y",))
            y.units = "rad"
            y.scale_factor = np.float32(-0.01)
            y.add_offset = np.float32(0.1)
            y.set_auto_maskandscale(False)
            y[:] = [1, 2]
            band = d.createVariable("band_id", "i1", ("band",))
            band[:] = [13]
            projection = d.createVariable("goes_imager_projection", "i4")
            projection.grid_mapping_name = "geostationary"
        payload = p.read_bytes()
        # This provider-shaped fixture is confined to the temporary test Vault.
        a = self.vault.publish_manifest(
            {
                "schema": "terramind.acquisition.v1",
                "acquisition_id": f"{minute + 1:032x}",
                "started_at": "2026-01-01T00:00:00Z",
                "acquired_at": "2026-01-01T00:00:00Z",
                "origin": "https",
                "metadata_origin": "operator_supplied",
                "source_uri": "https://noaa-goes19.s3.amazonaws.com/ABI-L1b-RadM/fixture/" + name,
                "provider": "NOAA-GOES",
                "dataset_version": "fixture",
                "format": "netCDF4",
                "rights": "test-only",
                "processing_level": "L1b-Radiance",
                "content_type": "application/octet-stream",
                "etag": "",
                "last_modified": "",
                "expected_sha256": None,
                "byte_size": len(payload),
                "sha256": self.vault.put(payload),
            }
        )
        return decode_goes(self.vault, a)

    def test_native_mask_scale_raw_quality_and_replay(self):
        import numpy as np
        from terramind.goes import load_array

        address = self.fixture(0, [[10, 20], [4095, 30]], [[0, 1], [0, 0]])
        m = self.vault.verify(address)
        arr = m["arrays"]
        self.assertTrue(
            np.array_equal(load_array(self.vault, arr["Rad"], np), [[10, 20], [4095, 30]])
        )
        self.assertTrue(np.array_equal(load_array(self.vault, arr["DQF"], np), [[0, 1], [0, 0]]))
        self.assertTrue(np.array_equal(load_array(self.vault, arr["usable"], np), [[1, 0], [0, 1]]))
        self.assertTrue(
            np.array_equal(load_array(self.vault, arr["radiance"], np), [[4, 0], [0, 14]])
        )
        self.assertEqual(m["usable_pixels"], 2)
        self.assertEqual(replay_raster(self.vault, address), address)

    def test_past_only_temporal_analysis_and_masks(self):
        import numpy as np
        from terramind.goes import load_array

        history = [self.fixture(i, [[10, 10], [10, 10]]) for i in (0, 1, 2)]
        target = self.fixture(3, [[20, 10], [10, 100]], [[0, 0], [0, 1]])
        a = analyze_raster(self.vault, target, list(reversed(history)), 3, "4")
        m = self.vault.verify(a)
        self.assertTrue(
            np.array_equal(load_array(self.vault, m["arrays"]["candidate"], np), [[1, 0], [0, 0]])
        )
        self.assertEqual(m["counts"]["eligible_pixels"], 3)
        self.assertEqual(m["counts"]["zero_dispersion_candidates"], 1)
        self.assertEqual(m["groups"]["component_count"], 1)
        self.assertEqual(replay_raster_analysis(self.vault, a), a)
        with self.assertRaisesRegex(ValueError, "strictly earlier"):
            analyze_raster(self.vault, history[1], [history[0], history[2]], 2)
        shifted = self.fixture(4, [[10, 10], [10, 10]], x_shift=1)
        with self.assertRaisesRegex(ValueError, "differ"):
            analyze_raster(self.vault, shifted, history, 3)

    def test_native_four_neighbor_components(self):
        import numpy as np

        result, _ = components(np.array([[1, 0], [0, 1]], dtype="u1"), np)
        self.assertEqual(result["component_count"], 2)
        self.assertEqual([r["pixels"] for r in result["largest_components"]], [1, 1])


if __name__ == "__main__":
    unittest.main()
