"""Model-relative scientific verification and combined-branch regression tests."""

from copy import deepcopy
from contextlib import redirect_stdout
from io import StringIO
import math
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from terramind import (
    cosmology_world as cos,
    marine_ecosystem_world as marine,
    quantum_world as quantum,
    relativity_world as rel,
    worlds,
    research_portfolio as portfolio,
)
from terramind.__main__ import main
from terramind.vault import Vault, IntegrityError

TS = "2026-12-29T11:00:00+00:00"


class DedicatedUniverseTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.v = Vault(Path(tmp.name))

    def assess(self, model, parameters, protocol, kind):
        w = worlds.definition(model.MODEL, parameters, protocol, {"kind": kind}, TS)
        return self.v.verify(worlds.challenge(self.v, worlds.create(self.v, w)))

    def test_all_four_models_in_portfolio_and_replay(self):
        selected = [m.MODEL for m in (cos, marine, quantum, rel)]
        plan = portfolio.freeze(self.v, selected, [42], TS)
        checkpoints = list(portfolio.advance(self.v, plan, 4))
        self.assertEqual(len(checkpoints), 4)
        result = portfolio.status(self.v, checkpoints[-1])
        self.assertTrue(result["complete"])
        self.assertEqual(
            sum(j["verdict_counts"]["SIMULATION_SUPPORTED"] for j in result["jobs"]), 21
        )
        self.assertEqual(portfolio.replay(self.v, checkpoints[-1]), checkpoints[-1])

    def test_schwarzschild_limit_and_unresolved_coarse_protocol(self):
        r = self.assess(rel, rel.defaults(), rel.protocol(), "geometry_agreement")
        self.assertGreater(
            r["metrics"]["proper_radial_distance"], r["metrics"]["coordinate_distance"]
        )
        self.assertAlmostEqual(r["metrics"]["inner_clock_ratio"], math.sqrt(1 - 1 / 1.5))
        self.assertEqual(r["verdict"], "SIMULATION_SUPPORTED")
        bad = self.assess(
            rel,
            {"inner_radius": 1.05, "outer_radius": 40.0},
            {"intervals": 16, "relative_tolerance": 1e-10},
            "geometry_agreement",
        )
        self.assertEqual(bad["verdict"], "INCONCLUSIVE")
        with self.assertRaises(IntegrityError):
            self.assess(
                rel,
                {"inner_radius": 1.0, "outer_radius": 3.0},
                rel.protocol(),
                "geometry_agreement",
            )

    def test_quantum_exact_rotation_and_coarse_time_exclusion(self):
        r = self.assess(
            quantum,
            {"coupling": 1.0, "detuning": 0.0, "duration": math.pi / 2},
            quantum.protocol(),
            "unitary_agreement",
        )
        self.assertAlmostEqual(r["metrics"]["terminal_excited_probability"], 1.0, places=6)
        self.assertLess(r["metrics"]["refinements"][-1]["maximum_norm_drift"], 1e-10)
        self.assertEqual(r["verdict"], "SIMULATION_SUPPORTED")
        bad = self.assess(
            quantum,
            {"coupling": 3.0, "detuning": 3.0, "duration": 10.0},
            {"steps": 16, "state_tolerance": 1e-9, "invariant_tolerance": 1e-10},
            "unitary_agreement",
        )
        self.assertEqual(bad["verdict"], "INCONCLUSIVE")

    def test_matter_only_cosmology_reduces_to_known_solution(self):
        r = self.assess(
            cos,
            {"matter_fraction": 1.0, "initial_scale": 1.0, "duration": 1.0},
            cos.protocol(),
            "expansion_agreement",
        )
        self.assertAlmostEqual(r["metrics"]["terminal_scale_factor"], 2.5 ** (2 / 3), places=6)
        self.assertEqual(r["verdict"], "SIMULATION_SUPPORTED")
        with self.assertRaises(IntegrityError):
            self.assess(
                cos,
                {"matter_fraction": 1.1, "initial_scale": 1.0, "duration": 1.0},
                cos.protocol(),
                "expansion_agreement",
            )

    def test_marine_uniformization_stationary_and_inventory(self):
        # An independently known equal-rate cyclic solution approaches a
        # uniform stationary distribution and preserves total inventory.
        state, tail = marine.uniformized(5.0, (2.0, 2.0, 2.0))
        self.assertLess(tail, 1e-12)
        for x in state:
            self.assertAlmostEqual(x, 1 / 3, places=5)
        r = self.assess(marine, marine.defaults(), marine.protocol(), "inventory_agreement")
        self.assertAlmostEqual(sum(r["metrics"]["terminal_inventory"]), 1.0)
        self.assertEqual(r["verdict"], "SIMULATION_SUPPORTED")
        with self.assertRaises(IntegrityError):
            self.assess(
                marine,
                {**marine.defaults(), "uptake_rate": -1.0},
                marine.protocol(),
                "inventory_agreement",
            )

    def test_merged_registry_keeps_all_previous_labs_and_cli(self):
        from terramind import regeneration_world, ocean_world, matter_world, spacetime_world

        registry = worlds.registry()
        self.assertTrue(
            all(
                m.MODEL in registry
                for m in (regeneration_world, ocean_world, matter_world, spacetime_world)
            )
        )
        with redirect_stdout(StringIO()):
            self.assertEqual(main(["--vault", str(self.v.root), "world-capabilities"]), 0)
        # Duplicate CLI registrations would prevent parsing all commands.

    def test_forged_quantum_report_fails_independent_replay(self):
        w = worlds.definition(
            quantum.MODEL, quantum.defaults(), quantum.protocol(), {"kind": "unitary_agreement"}, TS
        )
        ref = worlds.challenge(self.v, worlds.create(self.v, w))
        forged = deepcopy(self.v.manifest(ref))
        forged["metrics"]["terminal_excited_probability"] = 123
        fake = self.v.publish_manifest(forged)
        with self.assertRaises(IntegrityError):
            worlds.replay(self.v, fake)
