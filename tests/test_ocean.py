from contextlib import redirect_stdout
from io import StringIO
from terramind.__main__ import main
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from terramind.ocean import parse, summarize, replay
from terramind.vault import Vault, IntegrityError, digest
from terramind.peer import manifest_dependencies, replay_peer

HEAD = "#YY MM DD hh mm WTMP ATMP\n#yr mo dy hr mn degC degC\n"
ROWS = "2026 12 28 10 00 18.0 14.0\n2026 12 28 10 10 MM 14.0\n2026 12 28 10 20 19.0 14.0\n"
TS = "2026-12-29T10:54:00Z"


class OceanTests(unittest.TestCase):
    def test_parse_exact_missing_and_flags(self):
        m = parse((HEAD + ROWS + "2026 12 28 10 30 999.0 14.0\n").encode("ascii"))
        self.assertEqual(m["counts"], {"rows": 4, "eligible": 2, "missing": 1, "flagged": 1})
        self.assertEqual(
            m["temperature_degC"], {"minimum": "18.0", "maximum": "19.0", "mean": "18.500"}
        )
        with self.assertRaises(IntegrityError):
            parse((HEAD + ROWS + "2026 12 28 10 20 19.0 14.0\n").encode())
        with self.assertRaises(IntegrityError):
            parse((HEAD.replace("mo dy hr mn degC", "mo dy hr mn ft") + ROWS).encode())
        with self.assertRaises(IntegrityError):
            parse((HEAD + ROWS + "2026 12 28 10 30 NaN 14.0\n").encode())

    def test_bound_native_source_and_replay(self):
        with TemporaryDirectory() as td:
            v = Vault(Path(td))
            data = (HEAD + ROWS).encode()
            acq = {
                "schema": "terramind.acquisition.v1",
                "acquisition_id": digest(data)[:32],
                "started_at": TS,
                "acquired_at": TS,
                "origin": "https",
                "metadata_origin": "operator_supplied",
                "source_uri": "https://www.ndbc.noaa.gov/data/realtime2/46042.txt",
                "provider": "NOAA-NDBC",
                "dataset_version": "fixture",
                "format": "text",
                "rights": "fixture-only",
                "processing_level": "fixture",
                "content_type": "text/plain",
                "etag": "",
                "last_modified": "",
                "expected_sha256": None,
                "byte_size": len(data),
                "sha256": v.put(data),
            }
            a = v.publish_manifest(acq)
            s = summarize(v, a)
            m = v.verify(s)
            self.assertEqual(m["station"], "46042")
            self.assertEqual(manifest_dependencies(m), [a])
            self.assertEqual(replay(v, s), s)
            self.assertEqual(replay_peer(v, s), s)
            with redirect_stdout(StringIO()) as output:
                self.assertEqual(main(["--vault", td, "ocean-replay", s]), 0)
            self.assertIn(s, output.getvalue())
            fake = deepcopy(m)
            fake["result"]["counts"]["eligible"] = 9
            with self.assertRaises(IntegrityError):
                v.verify(v.publish_manifest(fake))
            acq["source_uri"] = "https://example.org/data/realtime2/46042.txt"
            with self.assertRaises(IntegrityError):
                summarize(v, v.publish_manifest(acq))
