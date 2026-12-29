"""Isolated mathematical fixtures verify discovery mechanics, not real laws."""

from datetime import date, timedelta
from pathlib import Path
import tempfile
import importlib.util
import unittest
import random

from terramind.vault import Vault, digest
from terramind.solar import decode_solar, SOURCES
from terramind.symbolic import (
    generate,
    challenge,
    replay_symbolic,
    replay_challenge,
    expression,
    normalize_tree,
    tree_size,
    pretty,
    model_fit,
    predict,
    features,
)


@unittest.skipUnless(importlib.util.find_spec("numpy") is not None, "Optional NumPy required")
class SymbolicTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.v = Vault(Path(self.tmp.name))

    def acquisition(self, provider, payload):
        return self.v.publish_manifest(
            {
                "schema": "terramind.acquisition.v1",
                "acquisition_id": digest(payload)[:32],
                "started_at": "2026-01-01T00:00:00Z",
                "acquired_at": "2026-01-01T00:00:00Z",
                "origin": "https",
                "metadata_origin": "operator_supplied",
                "source_uri": SOURCES[provider]["url"],
                "provider": provider,
                "dataset_version": "fixture",
                "format": "text",
                "rights": "fixture-only",
                "processing_level": "fixture",
                "content_type": "text/plain",
                "etag": "",
                "last_modified": "",
                "expected_sha256": None,
                "byte_size": len(payload),
                "sha256": self.v.put(payload),
            }
        )

    def inputs(self):
        rng = random.Random(321)
        lo = date(2005, 1, 1)
        hi = date(2013, 1, 1)
        optical = []
        radio = [
            "fluxdate fluxtime fluxjulian fluxcarrington fluxobsflux fluxadjflux fluxursi",
            "-- -- -- -- -- -- --",
        ]
        for i in range((hi - lo).days):
            d = lo + timedelta(days=i)
            x = rng.randrange(0, 101)
            y = 100 + 0.03 * (x - 50) ** 2
            optical.append(f"{d.year};{d.month};{d.day};{d.year}.0;{x};1.0;5;1")
            radio.append(f"{d:%Y%m%d} 200000 2450000 2000 {y:.6f} {y:.6f} {y:.6f}")
        return [
            decode_solar(self.v, self.acquisition(provider, ("\n".join(lines) + "\n").encode()))
            for provider, lines in [("WDC-SILSO", optical), ("NRCan-DRAO", radio)]
        ]

    def test_expression_grammar_safe_and_canonical(self):
        import numpy as np

        x = np.array([[1.0, 0.0, -4.0, 2.0], [2.0, 1.0, 0.0, 3.0]])
        a = ("add", "x1", ("add", "x0", "x7"))
        b = ("add", ("add", "x7", "x1"), "x0")
        self.assertEqual(normalize_tree(a), normalize_tree(b))
        self.assertEqual(tree_size(a), 5)
        self.assertTrue(np.isfinite(expression(("pdiv", "x0", "x1"), x, np)).all())
        self.assertEqual(float(expression(("sroot", "x7"), x, np)[0]), -2.0)
        with self.assertRaises(ValueError):
            expression(("exec", "x0"), x, np)
        with self.assertRaises(ValueError):
            expression(("div", "x0", "x1"), x, np)
        self.assertIn("pdiv", pretty(("pdiv", "x0", "x1")))

    def test_automatically_recovers_quadratic_and_challenges(self):
        a, b = self.inputs()
        p = generate(
            self.v,
            a,
            b,
            "2005-01-01",
            "2008-01-01",
            "2010-01-01",
            max_nodes=5,
            beam=8,
            penalty=0.001,
            minimum=60,
        )
        m = self.v.verify(p)
        self.assertGreater(m["counts"]["tested"], 100)
        self.assertLess(m["models"][0]["selection"]["mae"], 1.0)
        self.assertEqual(replay_symbolic(self.v, p), p)
        report = challenge(self.v, p, "2013-01-01")
        r = self.v.verify(report)
        self.assertEqual(r["verdict"], "survives_registered_checks")
        self.assertGreater(r["report"]["improvement_vs_best_baseline"], 0.8)
        self.assertEqual(replay_challenge(self.v, report), report)
        with self.assertRaises(ValueError):
            challenge(self.v, p, "2009-01-01")

    def test_past_feature_guard_and_insufficient_late_support(self):
        d = date(2020, 1, 10)
        actual = {d - timedelta(days=i): float(i) for i in range(8)}
        x = features(actual, d)
        changed = dict(actual)
        changed[d + timedelta(days=1)] = 1e9
        self.assertEqual(features(changed, d), x)
        del changed[d - timedelta(days=7)]
        self.assertIsNone(features(changed, d))
        a, b = self.inputs()
        p = generate(
            self.v, a, b, "2005-01-01", "2008-01-01", "2010-01-01", max_nodes=3, beam=4, minimum=60
        )
        self.assertEqual(
            self.v.verify(challenge(self.v, p, "2010-03-01"))["verdict"], "insufficient_evidence"
        )


if __name__ == "__main__":
    unittest.main()
