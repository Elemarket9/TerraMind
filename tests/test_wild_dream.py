"""Wide hypothesis search and cold gates on controlled fixtures."""

import unittest
import test_astronomy as fixtures

from terramind.astronomy import decode_kepler


@unittest.skipUnless(fixtures.SCIENCE, "Optional astronomy dependencies required")
class WildDreamTests(unittest.TestCase):
    def setUp(self):
        self.h = fixtures.AstronomyTests(methodName="test_native_decode_quality_and_replay")
        self.h.setUp()
        self.addCleanup(self.h.doCleanups)
        self.v = self.h.v

    def curve(self, quarter, start):
        return decode_kepler(self.v, self.h.acquisition(self.h.fixture(quarter, start), quarter))

    def test_nested_and_invalid_operations(self):
        import numpy as np
        from terramind.wild_dream import (
            array,
            operation_paths,
            has_ordered_chain,
            speculation_docket,
        )

        x = np.array([-2.0, 0.0, 2.0])
        expr = ("log", ("exp", ("sin", "t")))
        self.assertTrue(np.allclose(array(expr, {"t": x}), np.sin(x)))
        self.assertTrue(has_ordered_chain(list(operation_paths(expr)), ({"log"}, {"exp"}, {"sin"})))
        self.assertTrue(np.isnan(array(("log", "t"), {"t": x})[:2]).all())
        self.assertTrue(np.isnan(array(("div", "t", "t"), {"t": x})[1]))
        self.assertTrue(np.isfinite(array(("pdiv", "t", "t"), {"t": x})).all())
        self.assertTrue(all(r["status"] == "speculation_not_tested" for r in speculation_docket()))
        with self.assertRaises(ValueError):
            array(("exec", "t"), {"t": x})

    def test_every_candidate_screened_and_holdout_replayed(self):
        from terramind.wild_dream import (
            propose,
            screen,
            confirm,
            replay_wild,
            replay_screen,
            replay_confirm,
        )
        import json

        train = self.curve(2, 100)
        p = propose(
            self.v,
            train,
            count=100,
            seed=1729,
            max_terms=10,
            max_depth=5,
            min_period=0.5,
            max_period=3.0,
        )
        m = self.v.verify(p)
        self.assertEqual(m["counts"]["proposed"], 100)
        self.assertEqual(m["counts"]["fitted"] + m["counts"]["invalid_domain_or_rank"], 100)
        trace = [json.loads(x) for x in self.v.get(m["trace"]["sha256"]).splitlines()]
        self.assertEqual(len(set(json.dumps(x["trees"], sort_keys=True) for x in trace)), 100)
        self.assertEqual(m["counts"]["max_terms_observed"], 10)
        self.assertEqual(replay_wild(self.v, p), p)
        s = screen(self.v, p)
        c = self.v.verify(s)["counts"]
        self.assertEqual(
            sum(
                c[k] for k in ("invalid_fit", "outside_domain", "baseline_failed", "screen_passed")
            ),
            100,
        )
        self.assertLessEqual(c["shortlisted"], 3)
        self.assertEqual(replay_screen(self.v, s), s)
        with self.assertRaises(ValueError):
            confirm(self.v, s, [train])
        later = self.curve(3, 150)
        r = confirm(self.v, s, [later])
        rm = self.v.verify(r)
        self.assertLessEqual(len(rm["surviving_indices"]), c["shortlisted"])
        self.assertEqual(replay_confirm(self.v, r), r)


if __name__ == "__main__":
    unittest.main()
