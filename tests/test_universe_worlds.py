"""Simulated model checks; no observed physical or clinical claims."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from terramind import matter_world, ocean_world, spacetime_world, research_portfolio, worlds
from terramind.vault import IntegrityError, Vault

TS = "2026-12-29T10:00:00+00:00"


class UniverseWorldTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.v = Vault(Path(tmp.name))

    def test_all_new_labs_in_portfolio_and_replay(self):
        models = [ocean_world.MODEL, spacetime_world.MODEL, matter_world.MODEL]
        plan = research_portfolio.freeze(self.v, models, [42], TS)
        progress = list(research_portfolio.advance(self.v, plan, 3))[-1]
        status = research_portfolio.status(self.v, progress)
        self.assertTrue(status["complete"])
        self.assertEqual({j["domain"] for j in status["jobs"]}, {"OCEAN", "SPACETIME", "MATTER"})
        self.assertTrue(
            all(
                j["verdict_counts"] == {"SIMULATION_SUPPORTED": 5} and j["lane"] == "SIMULATION"
                for j in status["jobs"]
            )
        )
        self.assertEqual(research_portfolio.replay(self.v, progress), progress)

    def test_ocean_mass_refinement_and_unstable_step(self):
        w = worlds.definition(
            ocean_world.MODEL,
            ocean_world.defaults(),
            ocean_world.protocol(),
            {"kind": "diffusion_agreement"},
            TS,
        )
        r = self.v.verify(worlds.challenge(self.v, worlds.create(self.v, w)))
        refinements = r["metrics"]["refinements"]
        self.assertGreater(
            refinements[0]["maximum_final_error"], refinements[-1]["maximum_final_error"]
        )
        self.assertLess(max(x["maximum_mass_error"] for x in refinements), 1e-9)
        w = worlds.definition(
            ocean_world.MODEL,
            {"mixing_number": 0.3, "initial_contrast": 0.5},
            {**ocean_world.protocol(), "cells": 32, "steps": 32},
            {"kind": "diffusion_agreement"},
            TS,
        )
        self.assertEqual(
            self.v.verify(worlds.challenge(self.v, worlds.create(self.v, w)))["verdict"],
            "INCONCLUSIVE",
        )

    def test_clock_interval_contradiction_and_invalid_superluminal_input(self):
        w = worlds.definition(
            spacetime_world.MODEL,
            {"velocity_fraction_c": 0.8, "coordinate_elapsed": 10.0},
            spacetime_world.protocol(),
            {"kind": "proper_time_ratio_interval", "lower": 0.8, "upper": 0.9},
            TS,
        )
        r = self.v.verify(worlds.challenge(self.v, worlds.create(self.v, w)))
        self.assertEqual(r["verdict"], "CONTRADICTED_IN_SCOPE")
        self.assertAlmostEqual(r["metrics"]["proper_time"], 6.0)
        with self.assertRaises(IntegrityError):
            worlds.definition(
                spacetime_world.MODEL,
                {"velocity_fraction_c": 1.1, "coordinate_elapsed": 10.0},
                spacetime_world.protocol(),
                {"kind": "clock_agreement"},
                TS,
            )

    def test_matter_exact_count_and_limiting_temperature(self):
        for gap in (0.0, 20.0):
            w = worlds.definition(
                matter_world.MODEL,
                {"sites": 16, "inverse_temperature_gap": gap},
                matter_world.protocol(),
                {"kind": "equilibrium_agreement"},
                TS,
            )
            r = self.v.verify(worlds.challenge(self.v, worlds.create(self.v, w)))
            self.assertEqual(r["metrics"]["microstates"], 65536)
            if gap == 0:
                self.assertAlmostEqual(r["metrics"]["mean_excited_sites"], 8.0)
                self.assertAlmostEqual(r["metrics"]["variance_excited_sites"], 4.0)
            else:
                self.assertLess(r["metrics"]["mean_excited_sites"], 1e-6)
            self.assertEqual(r["verdict"], "SIMULATION_SUPPORTED")
