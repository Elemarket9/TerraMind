"""Controlled model competition and holdout leakage regression tests."""

import unittest
import test_astronomy as fixtures

from terramind.astronomy import decode_kepler
from terramind.dream import propose, replay_proposal, challenge, replay_challenge, fit, predict


@unittest.skipUnless(fixtures.SCIENCE, "Optional astronomy dependencies required")
class DreamTests(unittest.TestCase):
    def setUp(self):
        self.h = fixtures.AstronomyTests(methodName="test_native_decode_quality_and_replay")
        self.h.setUp()
        self.addCleanup(self.h.doCleanups)
        self.v = self.h.v

    def curve(self, quarter, start, signal=True):
        return decode_kepler(
            self.v, self.h.acquisition(self.h.fixture(quarter, start, signal=signal), quarter)
        )

    def test_model_competition_and_frozen_challenge(self):
        train = self.curve(2, 100)
        proposal = propose(self.v, train, 0.5, 3.0, 2500)
        p = self.v.verify(proposal)
        self.assertEqual(p["models"][0]["family"], "box")
        self.assertAlmostEqual(p["models"][0]["period"], 1.75, delta=0.005)
        self.assertTrue(
            {"constant", "linear", "harmonic", "box"} <= set(m["family"] for m in p["models"])
        )
        self.assertLess(p["fit_end"], p["validation_start"])
        self.assertEqual(replay_proposal(self.v, proposal), proposal)
        a = self.curve(3, 141)
        report = challenge(self.v, proposal, [a])
        m = self.v.verify(report)
        self.assertEqual(m["verdict"], "survives_registered_checks")
        self.assertTrue(all(len(c["phase_controls"]) == 3 for c in m["checks"]))
        self.assertEqual(replay_challenge(self.v, report), report)
        with self.assertRaises(ValueError):
            challenge(self.v, proposal, [train])
        # Farther holdout exposes phase drift and a better alias; do not
        # silently lower the competing-model threshold.
        drift = self.curve(3, 150)
        self.assertEqual(
            self.v.verify(challenge(self.v, proposal, [drift]))["verdict"], "criteria_not_met"
        )
        b = self.curve(4, 200, signal=False)
        failure = self.v.verify(challenge(self.v, proposal, [b]))
        self.assertNotEqual(failure["verdict"], "survives_registered_checks")

    def test_learn_harmonic_and_linear_alternatives(self):
        import numpy as np

        t = np.arange(1000) * 0.02
        y = 0.04 * np.sin(2 * np.pi * t * 0.8) + 0.02 * np.cos(4 * np.pi * t * 0.8)
        model, mse = fit(t, y, {"family": "harmonic", "frequency": 0.8, "order": 2}, 0.0, 20.0, np)
        self.assertLess(mse, 1e-20)
        self.assertGreater(np.mean((y - predict(t, model, 0.0, 20.0, np, 0.25)) ** 2), 0.0001)
        linear, mse = fit(t, t * 0.002, {"family": "linear"}, 0.0, 20.0, np)
        self.assertLess(mse, 1e-20)
        self.assertIsNone(
            fit(
                t,
                (np.abs((t + 0.5) % 1 - 0.5) < 0.05).astype(float),
                {"family": "box", "period": 1.0, "epoch": 0.0, "duration": 0.1},
                0.0,
                20.0,
                np,
            )
        )

    def test_holdout_cannot_be_training_or_duplicate(self):
        train = self.curve(2, 100)
        p = propose(self.v, train, 0.5, 3.0, 2000)
        h = self.curve(3, 150)
        with self.assertRaises(ValueError):
            challenge(self.v, p, [h, h])
        with self.assertRaises(ValueError):
            propose(self.v, train, 0.5, 3.0, 100)


if __name__ == "__main__":
    unittest.main()
