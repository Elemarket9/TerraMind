"""Small synthetic NetCDF containers implementing the named provider profiles.

These fixtures verify decoder behaviour, not real satellite measurement quality,
scientific discovery, or coverage of all Sentinel product variants.
"""

import io
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from terramind import sentinel_netcdf as s
from terramind.goes import load_array
from terramind.vault import Vault, digest

try:
    import netCDF4 as nc
    import numpy as np
except ImportError:
    nc = np = None


@unittest.skipIf(nc is None, "Optional requirements-satellite.txt needed")
class SentinelNetCDFTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.vault = Vault(self.root / "vault")

    def acquisition(self, raw, origin="local_file", url=None):
        hash_ = self.vault.put(raw)
        return self.vault.publish_manifest(
            {
                "schema": "terramind.acquisition.v1",
                "acquisition_id": digest(raw)[:32],
                "source_uri": url or "file:///fixture.nc",
                "source_origin": "local",
                "origin": origin,
                "provider": "Copernicus-CDSE",
                "dataset_version": "test-fixture",
                "started_at": "2025-10-01T00:00:00Z",
                "acquired_at": "2025-10-01T00:00:00Z",
                "content_type": "application/x-netcdf",
                "format": "netcdf",
                "processing_level": "L2",
                "rights": "test-only",
                "sha256": hash_,
                "expected_sha256": None,
                "byte_size": len(raw),
                "etag": "",
                "last_modified": "",
                "metadata_origin": "operator_supplied",
            }
        )

    def numeric(
        self, group, name, dims, vals, units=None, dtype="f4", fill=None, scale=None, offset=None
    ):
        var = group.createVariable(name, dtype, dims, fill_value=fill)
        if units is not None:
            var.units = units
        if scale is not None:
            var.scale_factor = scale
        if offset is not None:
            var.add_offset = offset
        var.set_auto_maskandscale(False)
        var[:] = np.asarray(vals)
        return var

    def swath(self, product, platform=None, malformed=False):
        path = self.root / (product + ".nc")
        is_no2 = product == "s5p-no2"
        ds = nc.Dataset(path, "w")
        ds.platform = platform or ("Sentinel-5 Precursor" if is_no2 else "Sentinel-3A")
        ds.processing_level = "L2"
        ds.time_coverage_start = "2025-10-01T00:00:00Z"
        ds.time_coverage_end = "2025-10-01T00:01:00Z"
        group = ds.createGroup("PRODUCT") if is_no2 else ds
        row, col = ("scanline", "ground_pixel") if is_no2 else ("nj", "ni")
        group.createDimension("time", 1)
        group.createDimension(row, 2)
        group.createDimension(col, 3)
        dims = ("time", row, col)
        if is_no2:
            self.numeric(
                group,
                "nitrogendioxide_tropospheric_column",
                dims,
                [[[-0.003, 0.10, -9999], [0.15, 0.17, 0.18]]],
                "mol m-2",
                fill=-9999,
            )
            self.numeric(
                group,
                "qa_value",
                dims,
                [[[90, 75, 90], [80, 101, 99]]],
                "1",
                dtype="i1",
                fill=-127,
                scale=0.01,
            )
            self.numeric(group, "delta_time", ("time", row), [[100, 200]], "milliseconds", "i4")
        else:
            self.numeric(
                group,
                "sea_surface_temperature",
                dims,
                [[[1500, 2000, -32768], [2200, 1800, 3000]]],
                "kelvin" if not malformed else "degree_celsius",
                dtype="i2",
                fill=-32768,
                scale=0.01,
                offset=273.15,
            )
            self.numeric(
                group, "quality_level", dims, [[[5, 4, 5], [5, 5, 5]]], "1", dtype="i1", fill=-127
            )
            self.numeric(group, "sst_dtime", dims, [[[0, 1, 2], [3, 4, 5]]], "seconds", "i2")
        self.numeric(group, "time", ("time",), [500], "seconds since 2010-01-01 00:00:00", "i4")
        gdims = dims if is_no2 else (row, col)
        lat = np.array([[12, 13, 14], [16, 17, 100]], dtype="f4")
        lon = np.array([[0, 3, 4], [10, 11, 12]], dtype="f4")
        if is_no2:
            lat, lon = lat[None, ...], lon[None, ...]
        self.numeric(group, "latitude" if is_no2 else "lat", gdims, lat, "degrees_north")
        self.numeric(group, "longitude" if is_no2 else "lon", gdims, lon, "degrees_east")
        ds.close()
        return path.read_bytes()

    def sla(self, platform="Sentinel-6A", valid=True):
        path = self.root / "sla.nc"
        with nc.Dataset(path, "w") as ds:
            ds.platform = platform
            ds.processing_level = "L2P"
            ds.createDimension("time", 4)
            self.numeric(
                ds,
                "sea_level_anomaly",
                ("time",),
                [1234, -2500, 32767, 7],
                "m",
                dtype="i2",
                fill=32767,
                scale=0.0001,
            )
            flag = self.numeric(
                ds, "validation_flag", ("time",), [0, 1, 0, 127], dtype="i1", fill=127
            )
            flag.flag_meanings = (
                "valid_data_over_ocean rejected_data"
                if valid
                else "rejected_data valid_data_over_ocean"
            )
            flag.flag_values = np.array([0, 1], dtype="i1")
            self.numeric(ds, "latitude", ("time",), [0, 30, 50, 60], "degrees_north")
            self.numeric(ds, "longitude", ("time",), [0, 30, 200, 360], "degrees_east")
            self.numeric(ds, "time", ("time",), [0, 1, 2, 3], "seconds since 2000-01-01 00:00:00")
        return path.read_bytes()

    def p4(self, mission="Sentinel-6A", mode="LR", defect=None):
        path = self.root / "p4.nc"
        with nc.Dataset(path, "w") as ds:
            ds.mission_name = mission
            ds.altimeter_sensor_name = "Poseidon-4" + ("Z" if defect == "sensor" else mission[-1])
            ds.title = f"Altimeter L2 {mode} Short Time Critical"
            ds.product_name = f"S6{mission[-1]}_P4_2__{mode}_STC_TEST.SAFE"
            group = ds.createGroup("data_01")
            group.createDimension("time", 8)
            ku = group.createGroup("ku")
            if defect == "dimension":
                ku.createDimension("time", 8)
            dims = ("time",)
            self.numeric(
                ku,
                "ssha",
                dims,
                [1234, -2500, 60, 70, 80, 2147483647, 90, -5],
                "m" if defect != "units" else "cm",
                "i4",
                2147483647,
                0.0001,
            )
            self.numeric(
                group,
                "latitude",
                dims,
                [0, 30, 50, 60, 25, 0, 100, -1],
                "degrees_north",
                fill=-9999,
            )
            self.numeric(
                group,
                "longitude",
                dims,
                [0, 30, 200, 360, 10, 60, 2, 3],
                "degrees_east",
                fill=-9999,
            )
            self.numeric(
                group,
                "time",
                dims,
                range(8),
                "seconds since 2000-01-01 00:00:00.0",
                "f8",
                fill=None if defect == "fill" else -9999,
            )
            for name, values, meaning in (
                (
                    "surface_classification_flag",
                    [0, 1, 0, 0, 0, 0, 0, 0],
                    "open_ocean land" if defect != "flag" else "land open_ocean",
                ),
                ("rain_flag", [0, 0, 1, 0, 0, 0, 0, 0], "no_rain rain"),
                ("manoeuvre_flag", [0, 0, 0, 1, 0, 0, 0, 0], "no_manoeuvre manoeuvre"),
            ):
                var = self.numeric(group, name, dims, values, dtype="i1", fill=127)
                var.flag_values = np.array([0, 1], dtype="i1")
                var.flag_meanings = meaning
            self.numeric(
                ku, "range_ocean_numval", dims, [20, 20, 20, 20, 0, 20, 20, 20], "1", "i2", 32767
            )
        return path.read_bytes()

    def test_s6_native_p4_ssha_grouped_quality_and_replay(self):
        for mission, mode in (("Sentinel-6A", "LR"), ("Sentinel-6B", "HR")):
            with self.subTest(mission=mission, mode=mode):
                ref = self.acquisition(self.p4(mission, mode))
                m = self.manifest(s.decode(self.vault, ref, "s6-p4-l2-ssha"))
                self.assertEqual(m["platform"], mission)
                self.assertEqual(m["usable_samples"], 2)
                np.testing.assert_array_equal(self.array(m, "usable"), [1, 0, 0, 0, 0, 0, 0, 1])
                self.assertAlmostEqual(self.array(m, "value")[0], 0.1234, places=6)
                self.assertEqual(self.array(m, "value_present")[5], 0)
                self.assertEqual(m["variables"]["value"]["name"], "/data_01/ku/ssha")
                self.assertEqual(m["variables"]["rain"]["name"], "/data_01/rain_flag")
                self.assertEqual(
                    m["variables"]["range_count"]["name"], "/data_01/ku/range_ocean_numval"
                )
                sub = self.manifest(s.decode(self.vault, ref, "s6-p4-l2-ssha", start=6, count=2))
                np.testing.assert_array_equal(self.array(sub, "usable"), [0, 1])

    def test_p4_rejects_incompatible_layout_flags_and_identity(self):
        for defect in ("dimension", "sensor", "units", "fill", "flag"):
            with self.subTest(defect=defect), self.assertRaises((ValueError, s.IntegrityError)):
                s.decode(self.vault, self.acquisition(self.p4(defect=defect)), "s6-p4-l2-ssha")

    def manifest(self, address):
        m = self.vault.verify(address)
        self.assertEqual(s.replay(self.vault, address), address)
        return m

    def array(self, m, key):
        return load_array(self.vault, m["arrays"][key], np)

    def test_s3_sst_preserves_packing_quality_and_geolocation(self):
        ref = self.acquisition(self.swath("s3-slstr-sst"))
        m = self.manifest(s.decode(self.vault, ref, "s3-slstr-sst"))
        self.assertEqual(m["usable_samples"], 3)
        np.testing.assert_array_equal(self.array(m, "usable"), [[1, 0, 0], [1, 1, 0]])
        self.assertAlmostEqual(self.array(m, "value")[0, 0], 288.15, places=4)
        self.assertEqual(self.array(m, "value_packed")[0, 2], -32768)
        self.assertEqual(self.array(m, "value_present")[0, 2], 0)
        self.assertEqual(m["source_origin"], "local_file")
        self.assertIn("retrieval", m["source_kind"])

    def test_tropomi_negative_retrieval_qa_and_row_selection(self):
        ref = self.acquisition(self.swath("s5p-no2"))
        full = self.manifest(s.decode(self.vault, ref, "s5p-no2"))
        np.testing.assert_array_equal(self.array(full, "usable"), [[1, 0, 0], [1, 0, 0]])
        self.assertAlmostEqual(self.array(full, "usable_value")[0, 0], -0.003, places=6)
        subset = self.manifest(s.decode(self.vault, ref, "s5p-no2", start=1, count=1))
        self.assertEqual(subset["selected_rows"], {"start": 1, "count": 1, "native_rows": 2})
        self.assertEqual(subset["total_samples"], 3)
        np.testing.assert_array_equal(self.array(subset, "usable"), [[1, 0, 0]])
        np.testing.assert_array_equal(self.array(subset, "time_offset"), [200])

    def test_l2p_sla_s3_and_s6_quality(self):
        for product, platform in (("s3-l2p-sla", "Sentinel-3B"), ("s6-l2p-sla", "Sentinel-6A")):
            with self.subTest(product=product):
                ref = self.acquisition(self.sla(platform))
                m = self.manifest(s.decode(self.vault, ref, product))
                np.testing.assert_array_equal(self.array(m, "usable"), [1, 0, 0, 0])
                self.assertAlmostEqual(self.array(m, "value")[0], 0.1234, places=6)
                self.assertEqual(m["usable_samples"], 1)

    def test_zip_exact_member_and_replay(self):
        content = self.swath("s3-slstr-sst")
        name = "S3A_product.SEN3/sst.nc"
        archived = io.BytesIO()
        with ZipFile(archived, "w") as z:
            z.writestr(name, content)
            z.writestr("other.nc", "not the selected measurement")
        ref = self.acquisition(archived.getvalue())
        m = self.manifest(s.decode(self.vault, ref, "s3-slstr-sst", member=name))
        self.assertEqual(m["native_sha256"], digest(content))
        self.assertEqual(m["native_bytes"], len(content))
        for member in ("../sst.nc", "missing.nc", "/absolute.nc", None):
            with self.subTest(member=member), self.assertRaises(ValueError):
                s.decode(self.vault, ref, "s3-slstr-sst", member=member)

    def test_wrong_platform_unit_flag_and_source_rejected(self):
        for raw, product in (
            (self.swath("s3-slstr-sst", platform="NOAA-20"), "s3-slstr-sst"),
            (self.swath("s3-slstr-sst", malformed=True), "s3-slstr-sst"),
            (self.sla(valid=False), "s6-l2p-sla"),
        ):
            with self.subTest(product=product), self.assertRaises(ValueError):
                s.decode(self.vault, self.acquisition(raw), product)
        raw = self.swath("s5p-no2")
        bad = self.acquisition(raw, "https", "https://example.org/no2.nc")
        with self.assertRaises(ValueError):
            s.decode(self.vault, bad, "s5p-no2")

    def test_bounds_and_no_implicit_clip(self):
        ref = self.acquisition(self.swath("s5p-no2"))
        for start, count in ((2, None), (1, 2), (-1, 1), (True, 1), (0, 0)):
            with self.subTest(start=start, count=count), self.assertRaises(ValueError):
                s.decode(self.vault, ref, "s5p-no2", start=start, count=count)
        from unittest.mock import patch

        with patch.object(s, "MAX_POINTS", 5), self.assertRaises(ValueError):
            s.decode(self.vault, ref, "s5p-no2")

    def test_cli_decodes_replays_and_rejects_tampered_count(self):
        import subprocess
        import sys

        ref = self.acquisition(self.swath("s5p-no2"))
        command = [sys.executable, "-m", "terramind.sentinel", "--vault", str(self.vault.root)]
        address = subprocess.check_output(
            command + ["decode-netcdf", ref, "s5p-no2", "--start-row", "1", "--count", "1"],
            text=True,
        ).strip()
        self.assertEqual(
            subprocess.check_output(command + ["replay", address], text=True).strip(), address
        )
        m = self.vault.verify(address)
        self.assertEqual(m["usable_samples"], 1)
        m["usable_samples"] = 2
        with self.assertRaisesRegex(ValueError, "sample denominator"):
            self.vault.verify(self.vault.publish_manifest(m))
