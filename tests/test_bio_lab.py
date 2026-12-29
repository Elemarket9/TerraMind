"""Pipeline fixtures validate algorithms, not real biological findings."""

from pathlib import Path
from tempfile import TemporaryDirectory
from fractions import Fraction
import subprocess
import sys
import unittest

from terramind import bio_lab as lab, online_research as online
from terramind.vault import Vault, IntegrityError
from terramind.peer import policy_check


def penguin_fixture(reverse=False, shift=0, constant=False):
    # Explicitly synthetic test inputs for controlled success/failure.
    lines = [",".join(lab.SOURCES["penguins"].header)]
    for i in range(40):
        train = i < 28
        x = 180 + (i % 12) if not constant else 180
        y = 3000 + 50 * (x - 180)
        if not train:
            y = (3550 - 50 * (x - 180) if reverse else y) + shift
        lines.append(f"Adelie,Dream,40.0,18.0,{x},{y},NA,{2008 if train else 2009}")
    lines.append("Adelie,Dream,NA,NA,NA,NA,NA,2009")
    return ("\n".join(lines) + "\n").encode()


class BioLabTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.v = Vault(self.root)

    def make(self, **kwargs):
        p = self.root / "observations.csv"
        p.write_bytes(penguin_fixture(**kwargs))
        return lab.ingest(self.v, "penguins", p)

    def pipeline(self, **kwargs):
        d = self.make(**kwargs)
        p = lab.plan(self.v, d)
        f = lab.fit(self.v, p)
        r = lab.challenge(self.v, f)
        return d, p, f, r

    def test_source_quality_and_heldout_benchmark(self):
        d, p, f, r = self.pipeline()
        s = lab.status(self.v, r)
        self.assertEqual(s["origin"], "local_file")
        self.assertEqual(s["quality"]["total_rows"], 41)
        self.assertEqual(s["train_rows"], 28)
        self.assertEqual(s["holdout_rows"], 12)
        self.assertEqual(s["excluded_rows"], 1)
        self.assertEqual(s["overall"]["mae"], "0")
        self.assertEqual(s["verdict"], "BEATS_BASELINE_ON_HOLDOUT")
        self.assertEqual(lab.replay(self.v, r), r)
        self.assertEqual(self.v.manifest(f)["slope"], "50")
        for ref in (d, p, f, r, self.v.manifest(d)["acquisition"]):
            with self.assertRaises(ValueError):
                policy_check(self.v.manifest(ref))

    def test_holdout_cannot_change_fit(self):
        _, _, f1, r1 = self.pipeline()
        _, _, f2, r2 = self.pipeline(shift=300)
        m1, m2 = self.v.manifest(f1), self.v.manifest(f2)
        for k in ("slope", "intercept", "baseline"):
            self.assertEqual(m1[k], m2[k])
        self.assertNotEqual(
            self.v.manifest(r1)["overall"]["mae"], self.v.manifest(r2)["overall"]["mae"]
        )

    def test_non_generalizing_model_retained_as_failure(self):
        _, _, _, r = self.pipeline(reverse=True)
        self.assertEqual(lab.status(self.v, r)["verdict"], "DOES_NOT_BEAT_BASELINE")
        self.assertEqual(lab.replay(self.v, r), r)

    def test_forged_split_fit_and_report_fail_replay(self):
        _, p, f, r = self.pipeline()
        plan = self.v.manifest(p)
        plan["train"].append(plan["holdout"][0])
        forged = self.v.publish_manifest(plan)
        with self.assertRaises(IntegrityError):
            self.v.verify(forged)
        fit = self.v.manifest(f)
        fit["slope"] = "0"
        with self.assertRaises(IntegrityError):
            self.v.verify(self.v.publish_manifest(fit))
        report = self.v.manifest(r)
        report["overall"]["mae"] = "999"
        with self.assertRaises(IntegrityError):
            self.v.verify(self.v.publish_manifest(report))

    def test_bad_csv_and_degenerate_fit_rejected(self):
        for raw in (
            b"wrong,header\n1,2\n",
            penguin_fixture().replace(b"Adelie", b"Invalid"),
            penguin_fixture().replace(b"40.0", b"NaN"),
            penguin_fixture().replace(b"2009", b"2021"),
        ):
            with self.assertRaises(IntegrityError):
                lab.parse("penguins", raw)
        with self.assertRaises(IntegrityError):
            lab.fit(self.v, lab.plan(self.v, self.make(constant=True)))

    def test_source_url_and_throttle_boundaries(self):
        d = lab.acquire(
            self.v,
            "penguins",
            fetcher=lambda *_: (penguin_fixture(), {"content-type": "text/plain"}),
        )
        m = self.v.manifest(d)
        a = self.v.manifest(m["acquisition"])
        self.assertEqual(a["source_uri"], lab.SOURCES["penguins"].url)
        self.assertEqual(m["origin"], "https")
        a["source_uri"] = "https://example.invalid/other.csv"
        ref = self.v.publish_manifest(a)
        with self.assertRaises(IntegrityError):
            lab.decode(self.v, "penguins", ref)
        # Force durable provider cooldown without accessing network.
        with online._run_state(self.v) as db:
            online._pace(db, "bio-raw-github", 120)
        with self.assertRaisesRegex(ValueError, "cooldown"):
            lab.acquire(self.v, "iris", fetcher=lambda *_: self.fail("Unexpected network request"))

    def test_iris_duplicate_groups_and_units(self):
        lines = [",".join(lab.SOURCES["iris"].header)]
        for i in range(90):
            x = 2 + i / 10
            lines.append(f"{x:.1f},3.0,{1 + i / 10:.1f},0.2,setosa")
        lines.append(lines[1])
        f = self.root / "iris.csv"
        f.write_text("\n".join(lines) + "\n")
        d = lab.ingest(self.v, "iris", f)
        p = self.v.manifest(lab.plan(self.v, d))
        self.assertEqual(0 in p["train"], 90 in p["train"])
        self.assertEqual(0 in p["holdout"], 90 in p["holdout"])
        self.assertEqual(self.v.manifest(d)["quality"]["repeated_measurement_vectors"], 1)

    def test_private_profile_replay_and_network_denial(self):
        *_, r = self.pipeline()
        cmd = [sys.executable, "-m", "terramind.private_node", "--vault", str(self.root)]
        good = subprocess.run(cmd + ["bio-replay", r], capture_output=True, text=True)
        self.assertEqual(good.returncode, 0, good.stderr)
        bad = subprocess.run(cmd + ["bio-run", "iris"], capture_output=True, text=True)
        self.assertEqual(bad.returncode, 1)
        self.assertIn("not enabled", bad.stderr)
