"""Native source-shaped fixtures only; live observations live outside Git."""

import importlib.util
from pathlib import Path
import tempfile
import json
import unittest

from terramind.vault import Vault, canonical, digest, IntegrityError
from terramind.goes import GoesGlmQuery, discover_goes, parse_goes_page, put_array
from terramind.catalog import replay_catalog, entries
from terramind.lightning import (
    decode_glm,
    join_scene,
    replay_lightning,
    earth_scan_angles,
    axis_edges,
    cell,
)

SCIENCE = all(importlib.util.find_spec(n) is not None for n in ("numpy", "netCDF4"))
PROJECTION = {
    "grid_mapping_name": "geostationary",
    "sweep_angle_axis": "x",
    "latitude_of_projection_origin": 0.0,
    "longitude_of_projection_origin": -75.0,
    "semi_major_axis": 6378137.0,
    "semi_minor_axis": 6356752.31414,
    "perspective_point_height": 35786023.0,
}


class LightningCatalogTests(unittest.TestCase):
    def test_catalog_replay_and_product_identity(self):
        with tempfile.TemporaryDirectory() as t:
            v = Vault(Path(t))
            q = GoesGlmQuery(19, "2025-07-19T12:00:00Z", 1)
            key = q.prefix() + "s20252001200000_e20252001200200_c20252001200218.nc"
            raw = (
                f'<ListBucketResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/">'
                f"<Name>noaa-goes19</Name><Prefix>{q.prefix()}</Prefix><IsTruncated>false</IsTruncated>"
                f'<Contents><Key>{key}</Key><Size>42</Size><ETag>"fixture"</ETag></Contents></ListBucketResult>'
            ).encode()
            a = discover_goes(v, q, lambda _: (raw, {"content-type": "application/xml"}))
            self.assertEqual(entries(v, a)[0]["product"], "GLM-L2-LCFA")
            self.assertEqual(replay_catalog(v, a), a)
            with self.assertRaises(ValueError):
                parse_goes_page(raw.replace(b"OR_GLM-L2-LCFA", b"OR_ABI-L1b-RadM1"), q)

    def test_projection_and_no_nearest_outside_grid(self):
        self.assertEqual(earth_scan_angles(0, -75, PROJECTION), (0.0, 0.0))
        self.assertIsNone(earth_scan_angles(0, 105, PROJECTION))
        self.assertGreater(earth_scan_angles(0, -70, PROJECTION)[0], 0)
        self.assertGreater(earth_scan_angles(15, -75, PROJECTION)[1], 0)
        edge = axis_edges([1.0, 0.0, -1.0])
        self.assertEqual(cell(-1.49, edge), 2)
        self.assertEqual(cell(0.0, edge), 1)
        self.assertIsNone(cell(1.5, edge))
        with self.assertRaises(ValueError):
            axis_edges([0.0, 1.0, 0.0])


@unittest.skipUnless(SCIENCE, "Install optional satellite dependencies")
class LightningTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.v = Vault(self.root / "vault")

    def acquisition(self, name, path, payload, version="fixture", etag=""):
        return self.v.publish_manifest(
            {
                "schema": "terramind.acquisition.v1",
                "acquisition_id": digest(payload)[:32],
                "started_at": "2026-01-01T00:00:00Z",
                "acquired_at": "2026-01-01T00:00:00Z",
                "origin": "https",
                "metadata_origin": "operator_supplied",
                "source_uri": "https://noaa-goes19.s3.amazonaws.com/" + path + "/" + name,
                "provider": "NOAA-GOES",
                "dataset_version": version,
                "format": "netCDF4",
                "rights": "fixture-only",
                "processing_level": "test",
                "content_type": "application/octet-stream",
                "etag": etag,
                "last_modified": "",
                "expected_sha256": None,
                "byte_size": len(payload),
                "sha256": self.v.put(payload),
            }
        )

    def glm(self, negative=False, duplicate=False, wrong_time=False, revision=False):
        import numpy as np
        from netCDF4 import Dataset

        name = "OR_GLM-L2-LCFA_G19_s20252001200000_e20252001200200_c20252001200218.nc"
        p = self.root / name
        with Dataset(p, "w", format="NETCDF4") as d:
            d.title = "GLM L2 Lightning Detections: Events, Groups, and Flashes"
            d.dataset_name = name
            d.platform_ID = "G19"
            d.time_coverage_start = "2025-07-19T12:00:00.0Z"
            d.time_coverage_end = "2025-07-19T12:00:20.0Z"
            d.createDimension("number_of_flashes", 6)

            def var(name, kind, units, values):
                v = d.createVariable(name, kind, ("number_of_flashes",))
                v.units = units
                v[:] = values
                return v

            var("flash_id", "i2", "1", [1, 1 if duplicate else 2, 3, 4, 5, 6])
            var("flash_lat", "f8", "degrees_north", [0, 0, 0, 0, 0, 0])
            var("flash_lon", "f8", "degrees_east", [-75, -75, -75, 105, -75, -75])
            units = (
                "seconds since 2025-07-19 12:00:01.000"
                if wrong_time
                else "seconds since 2025-07-19 12:00:00.000"
            )
            var(
                "flash_time_offset_of_first_event",
                "f8",
                units,
                [1, 1, 8, 1, -1 if negative else 3, 2],
            )
            var("flash_time_offset_of_last_event", "f8", units, [2, 2, 9, 2, 3, 2.5])
            var("flash_area", "f8", "m2", [10] * 6)
            var("flash_energy", "f8", "J", [1e-13] * 6)
            q = var("flash_quality_flag", "i2", "1", [0, 3, 0, 0, 0, 0])
            q.flag_meanings = "good_quality_qf degraded_fixture_qf"
            q.flag_values = np.array([0, 3], dtype="i2")
        return self.acquisition(
            name,
            "GLM-L2-LCFA/2025/200/12",
            p.read_bytes(),
            '"old"' if revision else "fixture",
            '"new"' if revision else "",
        )

    def raster(self, masked=False, start="2025-07-19T12:00:00Z", end="2025-07-19T12:00:04Z"):
        import numpy as np

        acq = self.acquisition(
            "abi-fixture.nc", "ABI-L1b-RadM/fixture", b"raster-manifest-test-only"
        )
        inputs = {
            "Rad": np.array([[10, 20], [30, 40]], dtype="i2"),
            "DQF": np.zeros((2, 2), dtype="u1"),
            "x": np.array([0, 1], dtype="i2"),
            "y": np.array([1, 0], dtype="i2"),
            "radiance": np.array([[10.0, 20.0], [30.0, 40.0]]),
            "usable": np.array([[1, 1], [0 if masked else 1, 1]], dtype="u1"),
            "x_radians": np.array([0.0, 0.001]),
            "y_radians": np.array([0.001, 0.0]),
        }
        arrays = {k: put_array(self.v, a, np) for k, a in inputs.items()}
        grid = {
            "platform": "G19",
            "band": 13,
            "unit": "fixture",
            "projection": PROJECTION,
            "x": arrays["x_radians"]["sha256"],
            "y": arrays["y_radians"]["sha256"],
            "shape": [2, 2],
        }
        return self.v.publish_manifest(
            {
                "schema": "terramind.raster.v1",
                "source_acquisition": acq,
                "grid": grid,
                "grid_identity": digest(canonical(grid)),
                "arrays": arrays,
                "start": start,
                "end": end,
            }
        )

    def test_decoder_quality_negative_offset_and_replay(self):
        g = decode_glm(self.v, self.glm(negative=True))
        m = self.v.verify(g)
        self.assertEqual(m["counts"], {"total": 6, "usable": 5, "unusable": 1})
        rows = list(map(json.loads, self.v.get(m["rows"]["sha256"]).splitlines()))
        self.assertEqual(rows[4]["first_utc"], "2025-07-19T11:59:59.000000Z")
        self.assertEqual(replay_lightning(self.v, g), g)
        with self.assertRaises(ValueError):
            decode_glm(self.v, self.glm(wrong_time=True))
        with self.assertRaises(IntegrityError):
            decode_glm(self.v, self.glm(duplicate=True))
        with self.assertRaises(IntegrityError):
            decode_glm(self.v, self.glm(revision=True))

    def test_join_excludes_partial_time_outside_quality_and_limb(self):
        g = decode_glm(self.v, self.glm(negative=True))
        r = self.raster()
        j = join_scene(self.v, [r], [g])
        m = self.v.verify(j)
        self.assertEqual(
            m["counts"],
            dict(
                records=6, unusable=1, outside_time=2, outside_grid=1, masked_radiance=0, matched=2
            ),
        )
        rows = list(map(json.loads, self.v.get(m["rows"]["sha256"]).splitlines()))
        self.assertEqual([x["radiance"] for x in rows], [30.0, 30.0])
        self.assertEqual(replay_lightning(self.v, j), j)
        m2 = self.v.verify(join_scene(self.v, [self.raster(masked=True)], [g]))
        self.assertEqual(m2["counts"]["masked_radiance"], 2)
        self.assertEqual(m2["counts"]["matched"], 0)
        with self.assertRaises(ValueError):
            join_scene(self.v, [r, r], [g])
        with self.assertRaises(ValueError):
            join_scene(self.v, [r, self.raster(end="2025-07-19T12:00:05Z")], [g])
        self.v._path("manifests", g).unlink()
        with self.assertRaises(FileNotFoundError):
            self.v.verify(j)


if __name__ == "__main__":
    unittest.main()
