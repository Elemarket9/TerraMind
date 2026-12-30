"""Spec-shaped synthetic EOFs: parser behavior, not measured spacecraft data."""

import gzip
import unittest
from copy import deepcopy
from datetime import datetime
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile, ZipInfo

from terramind import sentinel_pod as pod
from terramind.vault import IntegrityError, Vault, digest

NAME = "S1A_OPER_AUX_POEORB_FIXTURE_20250103T000000_V20250101T000000_20250101T000020"


def fixture():
    rows = []
    for second in (0, 10, 20):
        quality = "NOMINAL" if second != 10 else "DEGRADED-GAP"
        stamp = f"2025-01-01T00:00:{second:02d}.000000"
        tai_stamp = f"2025-01-01T00:00:{second + 37:02d}.000000"
        # Intentionally synthetic, illustrative components (not orbital data).
        rows.append(
            f"""<OSV><TAI>TAI={tai_stamp}</TAI><UTC>UTC={stamp}</UTC>
<UT1>UT1={stamp}</UT1><Absolute_Orbit>+00001</Absolute_Orbit>
<X unit="m">1.0</X><Y unit="m">2.0</Y><Z unit="m">3.0</Z>
<VX unit="m/s">1.0</VX><VY unit="m/s">2.0</VY><VZ unit="m/s">3.0</VZ>
<Quality>{quality}</Quality></OSV>"""
        )
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<Earth_Explorer_File><Earth_Explorer_Header><Fixed_Header>
<File_Name>{NAME}</File_Name><File_Description>Synthetic fixture</File_Description>
<Notes></Notes><Mission>Sentinel-1A</Mission><File_Class>OPER</File_Class>
<File_Type>AUX_POEORB</File_Type><Validity_Period>
<Validity_Start>UTC=2025-01-01T00:00:00</Validity_Start>
<Validity_Stop>UTC=2025-01-01T00:00:20</Validity_Stop>
</Validity_Period><File_Version>0001</File_Version>
<Source><System>FIXTURE</System><Creator>FIXTURE</Creator>
<Creator_Version>1.0</Creator_Version><Creation_Date>UTC=2025-01-03T00:00:00</Creation_Date>
</Source></Fixed_Header><Variable_Header><Ref_Frame>EARTH_FIXED</Ref_Frame>
<Time_Reference>UTC</Time_Reference></Variable_Header>
</Earth_Explorer_Header><Data_Block type="xml"><List_of_OSVs count="3">
{"".join(rows)}
</List_of_OSVs></Data_Block></Earth_Explorer_File>""".encode()


def archive(items):
    sink = BytesIO()
    with ZipFile(sink, "w") as z:
        for name, data in items:
            z.writestr(name, data)
    return sink.getvalue()


def sp3_fixture(mode="P"):
    def epoch(seconds):
        return f"2025  1  1  0  0 {seconds:11.8f}"

    head = f"#d{mode}{epoch(0)} {3:7d} ORBIT IGS20 FIT TEST"
    stamp = datetime(2025, 1, 1)
    week, sow = divmod(int((stamp - datetime(1980, 1, 6)).total_seconds()), 604800)
    mjd = (stamp - datetime(1858, 11, 17)).days
    second = f"## {week:4d} {sow:15.8f} {10:14.8f} {mjd:5d} {0:15.13f}"
    lines = [
        head,
        second,
        "+    1   L40" + "  0" * 16,
        *(["+        " + "  0" * 17] * 4),
        *(["++       " + "  0" * 17] * 5),
        "%c L  cc GPS ccc cccc cccc cccc cccc ccccc ccccc ccccc ccccc",
        "%c cc cc ccc ccc cccc cccc cccc cccc ccccc ccccc ccccc ccccc",
        "%f 0.0 0.0",
        "%i 0 0",
        "/* SYNTHETIC",
        "/*",
        "/*",
        "/*",
    ]
    for seconds in (0, 10, 20):
        lines.append("*  " + epoch(seconds))
        lines.append("PL40" + "".join(f"{x:14.6f}" for x in (1, 2, 3, 999999.999999)))
        if mode == "V":
            lines.append("VL40" + "".join(f"{x:14.6f}" for x in (1, 2, 3, 999999.999999)))
    lines.append("EOF")
    return ("\n".join(lines) + "\n").encode()


class SentinelPODTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.v = Vault(Path(tmp.name))

    def acquire(
        self, raw, fmt="sentinel-pod-xml", origin="local_file", url=None, provider=pod.PROVIDER
    ):
        return self.v.publish_manifest(
            {
                "schema": "terramind.acquisition.v1",
                "acquisition_id": digest(raw)[:32],
                "started_at": "2025-01-04T00:00:00Z",
                "acquired_at": "2025-01-04T00:00:00Z",
                "origin": origin,
                "metadata_origin": "operator_supplied",
                "source_uri": url or f"/synthetic/{NAME}.EOF",
                "provider": provider,
                "dataset_version": "fixture",
                "format": fmt,
                "rights": "fixture",
                "processing_level": "synthetic test bytes",
                "content_type": "application/xml",
                "etag": "",
                "last_modified": "",
                "expected_sha256": None,
                "byte_size": len(raw),
                "sha256": self.v.put(raw),
            }
        )

    def test_summary_replay_and_source(self):
        raw = fixture()
        source = self.acquire(raw)
        ref = pod.decode(self.v, source)
        m = self.v.verify(ref)
        self.assertEqual(m["source_acquisition"], source)
        self.assertEqual(m["xml_sha256"], digest(raw))
        self.assertEqual(m["metadata"]["sample_count"], 3)
        self.assertEqual(m["metadata"]["nominal_count"], 2)
        self.assertEqual(m["metadata"]["quality_counts"], {"DEGRADED-GAP": 1, "NOMINAL": 2})
        self.assertEqual(m["metadata"]["min_interval_us"], 10_000_000)
        self.assertTrue(m["metadata"]["regular_complete_coverage"])
        self.assertNotIn("rows", m)
        self.assertNotIn("vectors", m)
        self.assertEqual(pod.replay(self.v, ref), ref)

    def test_zip_selected_eof_no_extraction(self):
        member = f"orbit/{NAME}.EOF"
        ref = self.acquire(archive([(member, fixture())]), "sentinel-product-zip")
        decoded = pod.decode(self.v, ref, member=member)
        record = self.v.verify(decoded)
        self.assertEqual(record["member"], member)
        self.assertEqual(record["xml_sha256"], digest(fixture()))
        self.assertEqual(pod.replay(self.v, decoded), decoded)
        self.assertFalse((self.v.root / "orbit").exists())
        with self.assertRaises(IntegrityError):
            pod.decode(self.v, ref)
        with self.assertRaises(IntegrityError):
            pod.decode(self.v, ref, member="missing.EOF")

    def test_archive_rejects_unsafe_entries(self):
        member = f"{NAME}.EOF"
        link = ZipInfo("link")
        link.create_system = 3
        link.external_attr = 0o120777 << 16
        for entries in (
            [(member, fixture()), ("../evil", b"x")],
            [(member, fixture()), ("/absolute", b"x")],
            [(member, fixture()), (link, b"../elsewhere")],
            [("wrong.EOF", fixture())],
        ):
            with self.subTest(entries=entries[0][0]), self.assertRaises(IntegrityError):
                pod.decode(
                    self.v,
                    self.acquire(archive(entries), "sentinel-product-zip"),
                    member=member,
                )
        wrong_name = "wrong.EOF"
        with self.assertRaises(IntegrityError):
            pod.decode(
                self.v,
                self.acquire(archive([(wrong_name, fixture())]), "sentinel-product-zip"),
                member=wrong_name,
            )

    def test_rejects_bad_xml_time_frame_units_quality_counts(self):
        raw = fixture()
        cases = [
            (b"<Ref_Frame>EARTH_FIXED</Ref_Frame>", b"<Ref_Frame>INERTIAL</Ref_Frame>"),
            (b"<Time_Reference>UTC</Time_Reference>", b"<Time_Reference>TAI</Time_Reference>"),
            (b'<X unit="m">', b'<X unit="km">'),
            (b'<VX unit="m/s">', b'<VX unit="m">'),
            (b'<X unit="m">1.0', b'<X unit="m">NaN'),
            (b"<Quality>NOMINAL</Quality>", b"<Quality>UNKNOWN</Quality>"),
            (b'<List_of_OSVs count="3">', b'<List_of_OSVs count="4">'),
            (b"UTC=2025-01-01T00:00:10.000000", b"UTC=2025-01-01T00:00:00.000000"),
            (b"UTC=2025-01-01T00:00:20.000000", b"UTC=2025-01-01T00:00:30.000000"),
            (b"<Mission>Sentinel-1A", b"<Mission>Not-Sentinel"),
            (b"<File_Type>AUX_POEORB", b"<File_Type>AUX_PREORB"),
            (b"UTC=2025-01-03T00:00:00", b"UTC=2025-01-01T00:00:00"),
            (b"UTC=2025-01-03T00:00:00", b"UTC=2025-01-05T00:00:00"),
            (
                b"<Quality>NOMINAL</Quality>",
                b"<Quality>NOMINAL</Quality><Quality>NOMINAL</Quality>",
            ),
            (b'<X unit="m">1.0</X>', b'<X unit="m"><Nested>1</Nested></X>'),
        ]
        for old, new in cases:
            with self.subTest(old=old):
                self.assertNotEqual(old, new)
                self.assertIn(old, raw)
                with self.assertRaises(IntegrityError):
                    pod.decode(self.v, self.acquire(raw.replace(old, new, 1)))

    def test_xml_entities_and_nonutf8_rejected(self):
        raw = fixture()
        for bad in (
            raw.replace(
                b"<Earth_Explorer_File>",
                b'<!DOCTYPE Earth_Explorer_File [<!ENTITY ext SYSTEM "file:///etc/passwd">]><Earth_Explorer_File>',
            ),
            raw.decode().encode("utf-16"),
            raw.replace(b"<Notes></Notes>", b"<Notes>" + b"<n>" * 9 + b"</n>" * 9 + b"</Notes>"),
        ):
            with self.assertRaises(IntegrityError):
                pod.decode(self.v, self.acquire(bad))

    def test_acquisition_origin_provider_and_size(self):
        raw = fixture()
        endpoint = "https://download.dataspace.copernicus.eu/odata/v1/Products(12345678-1234-1234-1234-123456789012)/$value"
        source = self.acquire(raw, origin="https", url=endpoint)
        pod.decode(self.v, source)
        for url in (
            endpoint.replace("download.dataspace.copernicus.eu", "example.invalid"),
            endpoint + "?token=not-allowed",
            endpoint.replace(
                "download.dataspace.copernicus.eu", "download.dataspace.copernicus.eu@other.invalid"
            ),
        ):
            with self.assertRaises(IntegrityError):
                pod.decode(self.v, self.acquire(raw, origin="https", url=url))
        with self.assertRaises(IntegrityError):
            pod.decode(self.v, self.acquire(raw, provider="Unknown"))
        with self.assertRaises(IntegrityError):
            pod.decode(self.v, self.acquire(b"x" * (pod.MAX_INPUT + 1)))

    def test_forged_aggregate_rejected_even_if_structurally_valid(self):
        ref = pod.decode(self.v, self.acquire(fixture()))
        forged = deepcopy(self.v.manifest(ref))
        forged["metadata"]["nominal_count"] = 3
        forged["metadata"]["quality_counts"] = {"NOMINAL": 3}
        new = self.v.publish_manifest(forged)
        with self.assertRaises(IntegrityError):
            self.v.verify(new)
        with self.assertRaises(IntegrityError):
            pod.replay(self.v, new)

    def test_irregular_coverage_not_promoted(self):
        raw = fixture()
        raw = raw.replace(b"TAI=2025-01-01T00:00:47.000000", b"TAI=2025-01-01T00:00:45.000000")
        for scale in (b"UTC", b"UT1"):
            raw = raw.replace(
                scale + b"=2025-01-01T00:00:10.000000", scale + b"=2025-01-01T00:00:08.000000"
            )
        record = self.v.verify(pod.decode(self.v, self.acquire(raw)))
        self.assertFalse(record["metadata"]["regular_complete_coverage"])
        self.assertEqual(record["metadata"]["min_interval_us"], 8_000_000)
        self.assertEqual(record["metadata"]["max_interval_us"], 12_000_000)

    def test_sp3_historical_single_civilian_spacecraft_metadata(self):
        raw = sp3_fixture("V")
        ref = self.acquire(raw, "sentinel-pod-sp3")
        decoded = pod.decode(self.v, ref)
        m = self.v.verify(decoded)
        self.assertEqual(m["algorithm"], pod.ALGORITHM_SP3)
        self.assertEqual(m["sp3_sha256"], digest(raw))
        self.assertEqual(m["metadata"]["mission"], "Sentinel-6A")
        self.assertEqual(m["metadata"]["sample_count"], 3)
        self.assertEqual(m["metadata"]["missing_clock_count"], 3)
        self.assertEqual(m["metadata"]["interval_us"], 10_000_000)
        self.assertEqual(m["metadata"]["position_unit"], "km")
        self.assertEqual(m["metadata"]["velocity_unit"], "dm/s")
        self.assertEqual(m["metadata"]["time_reference"], "GPS")
        self.assertNotIn("positions", m["metadata"])
        self.assertEqual(pod.replay(self.v, decoded), decoded)
        for member in ("orbit.sp3", "orbit.sp3.gz"):
            compressed = gzip.compress(raw) if member.endswith(".gz") else raw
            ref = self.acquire(archive([(member, compressed)]), "sentinel-product-zip")
            m = self.v.verify(pod.decode(self.v, ref, member=member))
            self.assertEqual(m["sp3_sha256"], digest(raw))
        ref = self.acquire(gzip.compress(raw), "sentinel-pod-sp3-gzip")
        self.assertEqual(self.v.verify(pod.decode(self.v, ref))["sp3_sha256"], digest(raw))

    def test_sp3_reject_wrong_spacecraft_frame_time_cadence_and_prediction(self):
        raw = sp3_fixture()
        p = next(line for line in raw.splitlines() if line.startswith(b"PL40"))
        for bad in (
            raw.replace(b"L40", b"L99"),
            raw.replace(b"IGS20", b"OTHER"),
            raw.replace(b"GPS", b"UNK"),
            raw.replace(b"FIT TEST", b"BCT TEST"),
            raw.replace(b"10.00000000", b"11.00000000", 1),
            raw.replace(p, p.ljust(79) + b"P", 1),
            raw.replace(b"EOF", b"EOF\nEOF"),
            raw.replace(b"2025  1  1", b"2025  1  4"),
        ):
            with self.assertRaises(IntegrityError):
                pod.decode(self.v, self.acquire(bad, "sentinel-pod-sp3"))

    def test_sp3_forged_metadata_rejected(self):
        ref = pod.decode(self.v, self.acquire(sp3_fixture(), "sentinel-pod-sp3"))
        new = deepcopy(self.v.manifest(ref))
        new["metadata"]["missing_clock_count"] = 0
        forged = self.v.publish_manifest(new)
        with self.assertRaises(IntegrityError):
            self.v.verify(forged)


if __name__ == "__main__":
    unittest.main()
