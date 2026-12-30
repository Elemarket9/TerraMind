"""Coverage claims are replayed; all generated test data are fixtures only."""

from datetime import datetime, timedelta
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from terramind import coverage, eagle_eye, ocean, online_research, service, worlds
from terramind.vault import IntegrityError, Vault, canonical


class CoverageTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.v = Vault(Path(tmp.name))

    def report(self, refs=()):
        p = coverage.freeze(self.v, refs)
        r = coverage.run(self.v, p)
        self.assertEqual(coverage.run(self.v, p), r)
        return r, coverage.results(self.v, r)

    def test_empty_inventory_is_not_observation_coverage(self):
        self.assertTrue({m.DOMAIN for m in worlds.registry().values()} <= set(coverage.DOMAINS_V1))
        ref, report = self.report()
        self.assertEqual(report["selected_artifacts"], 0)
        self.assertEqual(report["entries"], [])
        self.assertTrue(all("NO_SELECTED_EVIDENCE" in d["gaps"] for d in report["domains"]))
        math = next(d for d in report["domains"] if d["domain"] == "MATH_UNIVERSE")
        self.assertIn("NO_SELECTED_FORMAL_CHALLENGE", math["gaps"])
        self.assertNotIn("NO_SELECTED_EMPIRICAL_EVIDENCE", math["gaps"])
        m = self.v.manifest(ref)
        plan = self.v.manifest(m["plan"])
        plan["domains"].pop()
        with self.assertRaises(IntegrityError):
            self.v.publish_manifest(plan)

    def test_simulation_and_metadata_never_promoted_to_empirical(self):
        campaign = worlds.generate(self.v, "physics.harmonic-oscillator.v1", seed=7)
        result = worlds.challenge(self.v, campaign)
        direct = self.v.manifest(result)["reports"][0]
        plan = online_research.freeze(self.v, ["PHYSICS"], ["crossref"], 1)
        checkpoint = list(
            online_research.advance(
                self.v,
                plan,
                fetcher=lambda *_: (
                    canonical({"status": "ok", "message": {"items": []}}),
                    {"content-type": "application/json"},
                ),
            )
        )[-1]
        _, data = self.report([result, direct, checkpoint])
        self.assertEqual(data["selected_artifacts"], len(self.v.manifest(result)["reports"]) + 1)
        physics = next(d for d in data["domains"] if d["domain"] == "PHYSICS")
        self.assertEqual(set(physics["lanes"]), {"SIMULATION", "METADATA"})
        self.assertIn("NO_SELECTED_EMPIRICAL_EVIDENCE", physics["gaps"])
        self.assertEqual(
            data["independent_scientific_replication"], "NOT_ESTABLISHED_BY_THIS_LEDGER"
        )

    def test_failed_provider_is_preserved_and_prioritized(self):
        p = online_research.freeze(self.v, ["OCEAN"], ["crossref"], 1)

        def fail(*_):
            raise online_research.FetchError("http-403", False)

        cp = list(online_research.advance(self.v, p, fetcher=fail))[-1]
        _, report = self.report([cp])
        self.assertEqual(report["entries"][0]["outcome"], "FAILED")
        self.assertEqual(report["investigation_queue"][0]["gap"], "SOURCE_ACQUISITION_FAILED")

    def buoy(self):
        raw = "#YY MM DD hh mm WTMP ATMP\n#yr mo dy hr mn degC degC\n"
        for i in range(360):
            if i in (250, 251):
                continue
            t = datetime(2024, 1, 1) + timedelta(hours=i)
            raw += f"{t:%Y %m %d %H %M} {20 + i % 3} 14.0\n"
        return ocean.acquire(
            self.v, "46042", fetcher=lambda *_: (raw.encode(), {"content-type": "text/plain"})
        )

    def test_eagle_eye_gaps_and_authentic_report_binding(self):
        source = self.buoy()
        eye = eagle_eye.run(self.v, eagle_eye.freeze(self.v, [source]))
        ref, report = self.report([source, eye])
        screened = next(e for e in report["entries"] if e["ref"] == eye)
        self.assertEqual(screened["details"]["missing"], 2)
        self.assertGreater(screened["details"]["unassessed_holdout"], 0)
        self.assertEqual(screened["details"]["expected"], 360)
        ocean_report = next(d for d in report["domains"] if d["domain"] == "OCEAN")
        self.assertIn("MISSING_OR_UNASSESSED_TICKS", ocean_report["gaps"])
        altered = self.v.manifest(ref)
        raw = canonical({**report, "independent_scientific_replication": "CONFIRMED"})
        altered["evidence"] = {"sha256": self.v.put(raw), "bytes": len(raw)}
        with self.assertRaises(IntegrityError):
            coverage.results(self.v, self.v.publish_manifest(altered))

    def test_unsupported_or_forged_inputs_fail_closed(self):
        p = coverage.freeze(self.v)
        with self.assertRaises(IntegrityError):
            coverage.freeze(self.v, [p])
        c = worlds.generate(self.v, "physics.harmonic-oscillator.v1", seed=1)
        ref = self.v.manifest(worlds.challenge(self.v, c))["reports"][0]
        forged = self.v.manifest(ref)
        forged["metrics"]["period_s"] = 123.0
        bad = self.v.publish_manifest(forged)
        with self.assertRaises(IntegrityError):
            coverage.run(self.v, coverage.freeze(self.v, [bad]))

    def test_offline_cli_and_latest_selection(self):
        cfg = service.Config(
            models=("math.rational-polynomial-identity.v1",),
            local_batch=1,
            online_batch=2,
            biology=False,
            empirical=False,
            reserve=1024**2,
        )
        actual = online_research.advance

        def advance(vault, root, limit, attempts, timeout, byte_limit):
            return actual(
                vault,
                root,
                limit,
                attempts,
                timeout,
                byte_limit,
                fetcher=lambda job, *_: (
                    canonical(
                        {"status": "ok", "message": {"items": []}}
                        if job["provider"] == "crossref"
                        else {"data": []}
                    ),
                    {"content-type": "application/json"},
                ),
            )

        with patch.object(online_research, "advance", side_effect=advance):
            with service.state(self.v) as db:
                self.assertEqual(service.tick(self.v, db, cfg, now=1000), "COMPLETE")
        result = subprocess.check_output(
            [sys.executable, "-m", "terramind.service", "--vault", str(self.v.root), "--coverage"],
            text=True,
        )
        result = json.loads(result)
        self.assertEqual(
            coverage.results(self.v, result["report"])["selected_artifacts"],
            result["selected_artifacts"],
        )
        math = next(d for d in result["domains"] if d["domain"] == "MATH_UNIVERSE")
        self.assertIn("FIRST_PRINCIPLES", math["lanes"])
        self.assertNotIn("NO_SELECTED_FORMAL_CHALLENGE", math["gaps"])
        replay = subprocess.check_output(
            [
                sys.executable,
                "-m",
                "terramind.private_node",
                "--vault",
                str(self.v.root),
                "coverage-replay",
                result["report"],
            ],
            text=True,
        )
        self.assertIn(result["report"], replay)

    def test_provider_date_edges_and_all_missing_stay_visible(self):
        from terramind import solar
        from terramind.vault import digest

        def source(rows):
            raw = ("\n".join(rows) + "\n").encode()
            a = self.v.publish_manifest(
                {
                    "schema": "terramind.acquisition.v1",
                    "acquisition_id": digest(raw)[:32],
                    "started_at": "2024-01-05T00:00:00Z",
                    "acquired_at": "2024-01-05T00:00:00Z",
                    "origin": "https",
                    "metadata_origin": "operator_supplied",
                    "source_uri": solar.SOURCES["WDC-SILSO"]["url"],
                    "provider": "WDC-SILSO",
                    "dataset_version": "fixture",
                    "format": "text",
                    "rights": "fixture-only",
                    "processing_level": "fixture",
                    "content_type": "text/plain",
                    "etag": "",
                    "last_modified": "",
                    "expected_sha256": None,
                    "byte_size": len(raw),
                    "sha256": self.v.put(raw),
                }
            )
            return solar.decode_solar(self.v, a)

        first = "2024;1;1;2024.0;-1;-1;0;0"
        middle = "2024;1;2;2024.0;12;1;4;1"
        last = "2024;1;3;2024.0;-1;-1;0;0"
        _, report = self.report([source([first, middle, last])])
        details = report["entries"][0]["details"]
        self.assertEqual((details["expected"], details["eligible"], details["missing"]), (3, 1, 2))
        _, report = self.report([source([first, last])])
        self.assertEqual(report["entries"][0]["outcome"], "NO_USABLE_OBSERVATIONS")
        self.assertEqual(report["entries"][0]["details"]["missing"], 3)
