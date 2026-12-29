"""Fixtures exercise shortlist semantics; they are not astronomical observations."""

from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import unittest

from terramind import eagle_eye_sky as sky
from terramind.vault import Vault, IntegrityError


class SkyTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.v = Vault(Path(tmp.name))
        self.h = "1" * 64
        self.k = "2" * 64
        self.holdouts = ["3" * 64, "4" * 64]

    def test_lower_training_rank_can_survive_and_harmonics_veto(self):
        # Deliberately mocked astronomy result; optional FITS tests cover
        # raw archive replay. Check no rank gets silently skipped.
        hypothesis = {
            "schema": "terramind.dimming-hypothesis.v1",
            "target": 12,
            "candidates": [{"period_days": 2.0}, {"period_days": 3.7}, {"period_days": 4.0}],
        }
        catalog = {
            "schema": "terramind.planet-catalog.v1",
            "target": 12,
            "records": [{"kepoi_name": "K00001.01", "koi_period": 1.0}],
        }
        real_verify = self.v.verify

        def verify(ref):
            if ref == self.h:
                return hypothesis
            if ref == self.k:
                return catalog
            return real_verify(ref)

        def evaluate(*args, candidate_index):
            return {
                "checks": [],
                "verdict": "criteria_not_met"
                if candidate_index == 0
                else "survives_registered_checks",
            }, b""

        with (
            patch.object(self.v, "verify", side_effect=verify),
            patch.object(sky.astronomy, "_evaluate_dimming", side_effect=evaluate) as call,
        ):
            ref = sky.run(self.v, self.h, list(reversed(self.holdouts)), self.k)
            self.assertEqual([c.kwargs["candidate_index"] for c in call.call_args_list], [0, 1, 2])
            result = sky.results(self.v, ref)
            self.assertEqual(
                [c["outcome"] for c in result["candidates"]],
                [
                    "CHALLENGED_OR_INSUFFICIENT",
                    "UNMATCHED_REQUIRES_INDEPENDENT_OBSERVATIONS",
                    "KNOWN_PERIOD_OR_HARMONIC",
                ],
            )
            self.assertFalse(result["independent_instrument_verified"])
            manifest = self.v.manifest(ref)
            payload = b'{"claim":"planet discovered"}'
            manifest["evidence"] = {"sha256": self.v.put(payload), "bytes": len(payload)}
            forged = self.v.publish_manifest(manifest)
            with self.assertRaises(IntegrityError):
                self.v.verify(forged)
            catalog["target"] = 13
            with self.assertRaises(IntegrityError):
                sky.run(self.v, self.h, self.holdouts, self.k)

    def test_missing_catalog_and_insufficient_holdouts(self):
        self.assertEqual(
            sky._outcome("survives_registered_checks", [{"koi_period": None}], 9)[0],
            "CATALOG_INCOMPLETE",
        )
        for holdouts in ([self.holdouts[0]], [self.holdouts[0]] * 2):
            with self.assertRaises(IntegrityError):
                sky.run(self.v, self.h, holdouts, self.k)
