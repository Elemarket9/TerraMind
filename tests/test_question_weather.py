"""Test the handoff on source-shaped fixtures, not scientific observations."""

import calendar
import tempfile
import unittest
from pathlib import Path

from terramind import question_weather as q, ghcn
from terramind.vault import Vault, IntegrityError, canonical, digest
from test_foundation import STATION, META, VERSION, daily


QUESTION = f"What is the association between maximum temperature and precipitation at {STATION} from 2015 to 2020?"


class WeatherQuestionTests(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.vault = Vault(Path(d.name))

    def fixture(self, raw, *, wrong_url=False, changed_version=False):
        data = {
            "version": VERSION,
            "stations": META,
            "daily": raw,
            "version_after": VERSION if not changed_version else b"changed",
        }
        urls = {
            "version": "ghcnd-version.txt",
            "stations": "ghcnd-stations.txt",
            "daily": f"all/{STATION}.dly" if not wrong_url else "all/WRONG.dly",
            "version_after": "ghcnd-version.txt",
        }
        refs = {}
        for i, (name, payload) in enumerate(data.items()):
            t = f"2026-01-01T00:00:0{i}Z"
            refs[name] = self.vault.publish_manifest(
                {
                    "schema": "terramind.acquisition.v1",
                    "acquisition_id": f"{i:032x}",
                    "started_at": t,
                    "acquired_at": t,
                    "origin": "https",
                    "metadata_origin": "operator_supplied",
                    "source_uri": ghcn.BASE + urls[name],
                    "provider": "test_fixture",
                    "dataset_version": "fixture",
                    "format": "fixture",
                    "rights": "fixture-only",
                    "processing_level": "test-only",
                    "content_type": "text/plain",
                    "etag": "",
                    "last_modified": "",
                    "expected_sha256": None,
                    "byte_size": len(payload),
                    "sha256": self.vault.put(payload),
                }
            )
        return {STATION: refs}

    def series(self):
        lines = []
        for year in range(2010, 2021):
            for month in range(1, 13):
                for element in ("TMAX", "PRCP"):
                    cells = []
                    for day in range(1, 32):
                        if day > calendar.monthrange(year, month)[1]:
                            cells.append("-9999   ")
                        else:
                            val = (day * day + year * day + month) % 123 + 1
                            cells.append(f"{val:5d}  A")
                    lines.append(f"{STATION}{year}{month:02d}{element}" + "".join(cells))
        return ("\n".join(lines) + "\n").encode()

    def test_question_parses_fields_and_dates_without_answer_keywords(self):
        p = q.plan_value(QUESTION)
        self.assertEqual([s["element"] for s in p["streams"]], ["TMAX", "PRCP"])
        cross = q.plan_value(
            f"Compare rainfall at {STATION} and USW00014739 from 1995 to 2020".replace(
                "1995", "1997"
            )
        )
        self.assertEqual([s["element"] for s in cross["streams"]], ["PRCP", "PRCP"])
        self.assertEqual(len({s["station"] for s in cross["streams"]}), 2)
        for bad in (
            f"Compare rainfall and PRCP at {STATION} from 2015 to 2020",
            f"Compare TMAX and PRCP at {STATION} from 2018 to 2020",
            f"Compare TMAX and PRCP at {STATION} from 1990 to 2020",
            "Does rain cause disease?",
            f"Compare TMAX and PRCP at {STATION} from 2015 to 2020 and hack",
        ):
            with self.assertRaises(ValueError):
                q.plan_value(bad)

    def test_partition_keeps_exact_rows_and_rejects_duplicate_or_wrong_station(self):
        before = daily("TMAX", year=2009)
        permitted = daily("TMAX", year=2015)
        unrelated = daily("SNOW", year=2015)
        self.assertEqual(
            q.partition(before + permitted + unrelated, STATION, {"TMAX"}, 2010, 2020), permitted
        )
        for raw in (
            permitted + permitted,
            permitted.replace(STATION.encode(), b"USW00014739"),
            permitted[:-5],
        ):
            with self.assertRaises(IntegrityError):
                q.partition(raw, STATION, {"TMAX"}, 2010, 2020)

    def test_archive_replay_refuses_source_forgery_and_missing_field(self):
        ref = q.freeze(self.vault, QUESTION)
        with self.assertRaises(ValueError):
            q.analyze(self.vault, ref, self.fixture(daily(year=2015), wrong_url=True))
        with self.assertRaises(ValueError):
            q.analyze(self.vault, ref, self.fixture(daily(year=2015), changed_version=True))
        report_ref, report = q.analyze(self.vault, ref, self.fixture(daily(year=2015)))
        self.assertEqual(report["state"], "INSUFFICIENT_MEASUREMENTS")
        self.assertIsNone(report["analysis"])
        self.assertEqual(q.replay(self.vault, report_ref), report)
        # Reusing a prior source cannot silently substitute another station.
        other = q.freeze(self.vault, QUESTION.replace(STATION, "USW00014739"))
        with self.assertRaises(IntegrityError):
            q.reuse(self.vault, other, report_ref)
        repeated_ref, repeated = q.reuse(self.vault, ref, report_ref)
        self.assertEqual((repeated_ref, repeated), (report_ref, report))
        forged = {**report, "scientific_discovery": "PROVEN"}
        with self.assertRaises(IntegrityError):
            q.replay(self.vault, self.vault.put(canonical(forged)))

    def test_full_question_to_challenge_and_offline_replay(self):
        plan = q.freeze(self.vault, QUESTION)
        # All dates are complete; fixture data are not evidence of a real phenomenon.
        report_ref, report = q.analyze(self.vault, plan, self.fixture(self.series()))
        self.assertEqual(report["state"], "OBSERVATIONAL_SCREEN_COMPLETED")
        self.assertEqual(report["scientific_discovery"], "NOT_ESTABLISHED")
        summary = q.result_summary(self.vault, report)
        self.assertEqual(len(summary["association"]), 1)
        self.assertEqual(len(summary["coverage"]), 2)
        self.assertEqual(q.replay(self.vault, report_ref), report)
        for ref in report["snapshots"].values():
            snap = self.vault.verify(ref)
            self.assertEqual(snap["origin"], "local_input")
            self.assertEqual(
                digest(self.vault.get(snap["inputs"]["daily"]["sha256"])),
                snap["inputs"]["daily"]["sha256"],
            )
