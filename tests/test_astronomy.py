"""Isolated simulated FITS fixtures test mechanics, never discovery evidence."""

import importlib.util
import tempfile
import unittest
from pathlib import Path

from terramind.astronomy import (
    challenge_dimming,
    decode_kepler,
    discover_dimming,
    event_depths,
    replay_dimming,
    replay_dimming_challenge,
    replay_kepler,
)
from terramind.vault import IntegrityError, Vault, digest

SCIENCE = all(importlib.util.find_spec(n) is not None for n in ("numpy", "astropy"))


@unittest.skipUnless(SCIENCE, "Optional astronomy dependencies required")
class AstronomyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.v = Vault(self.root / "vault")
        self.target = 12345

    def acquisition(self, payload, quarter, mirror=False):
        k = f"{self.target:09d}"
        name = f"kplr{k}-2009259160{quarter:03d}_llc.fits"
        host = (
            "https://stpubdata.s3.amazonaws.com/kepler/public/lightcurves/"
            if mirror
            else "https://archive.stsci.edu/pub/kepler/lightcurves/"
        )
        return self.v.publish_manifest(
            {
                "schema": "terramind.acquisition.v1",
                "acquisition_id": digest(payload + str(mirror).encode())[:32],
                "started_at": "2026-01-01T00:00:00Z",
                "acquired_at": "2026-01-01T00:00:00Z",
                "origin": "https",
                "metadata_origin": "operator_supplied",
                "source_uri": host + k[:4] + "/" + k + "/" + name,
                "provider": "NASA-MAST-KEPLER",
                "dataset_version": "fixture",
                "format": "FITS",
                "rights": "fixture-only",
                "processing_level": "fixture",
                "content_type": "application/octet-stream",
                "etag": "",
                "last_modified": "",
                "expected_sha256": None,
                "byte_size": len(payload),
                "sha256": self.v.put(payload),
            }
        )

    def fixture(
        self, quarter, start, signal=True, wrong_target=False, bad_checksum=False, wrong_clock=False
    ):
        import numpy as np
        from astropy.io import fits

        t = start + np.arange(2000) * 0.02
        period = 1.75
        duration = 0.08
        phase = (t - 100.3 + period / 2) % period - period / 2
        f = 100000.0 + np.sin(t * 48) * 10
        if signal:
            f = f - 1000.0 * (np.abs(phase) < duration / 2)
        q = np.zeros(len(t), dtype="i4")
        q[7] = 1
        cols = [
            fits.Column(name="TIME", format="D", unit="BJD - 2454833", array=t),
            fits.Column(name="CADENCENO", format="J", array=np.arange(len(t))),
            fits.Column(name="SAP_FLUX", format="E", unit="e-/s", array=f),
            fits.Column(name="SAP_FLUX_ERR", format="E", unit="e-/s", array=np.full(len(t), 20.0)),
            fits.Column(name="PDCSAP_FLUX", format="E", unit="e-/s", array=f),
            fits.Column(
                name="PDCSAP_FLUX_ERR", format="E", unit="e-/s", array=np.full(len(t), 20.0)
            ),
            fits.Column(name="SAP_QUALITY", format="J", array=q),
        ]
        light = fits.BinTableHDU.from_columns(cols, name="LIGHTCURVE")
        target = self.target + 1 if wrong_target else self.target
        for k, v in {
            "KEPLERID": target,
            "TIMESYS": "UTC" if wrong_clock else "TDB",
            "TIMEREF": "SOLARSYSTEM",
            "TIMEUNIT": "d",
            "BJDREFI": 2454833,
            "BJDREFF": 0.0,
            "TSTART": float(t[0]),
            "TSTOP": float(t[-1]),
        }.items():
            light.header[k] = v
        head = fits.PrimaryHDU()
        for k, v in {
            "TELESCOP": "Kepler",
            "KEPLERID": target,
            "QUARTER": quarter,
            "OBSMODE": "long cadence",
            "DATA_REL": 25,
            "FILEVER": "fixture",
        }.items():
            head.header[k] = v
        p = self.root / f"{quarter}.fits"
        fits.HDUList([head, light]).writeto(p, overwrite=True, checksum=True)
        raw = p.read_bytes()
        if bad_checksum:
            # Modify an existing metadata string in primary header without
            # overwriting DATASUM: bad header checksum, identical data.
            # Force invalid checksum card of equal byte length.
            i = raw.index(b"CHECKSUM")
            j = raw.index(b"'", i) + 1
            raw = raw[:j] + b"0000000000000000" + raw[j + 16 :]
        return raw

    def test_native_decode_quality_and_replay(self):
        a = self.acquisition(self.fixture(2, 100), 2)
        m = decode_kepler(self.v, a)
        v = self.v.verify(m)
        self.assertEqual(v["counts"]["usable_pdc"], 1999)
        self.assertEqual(replay_kepler(self.v, m), m)
        with self.assertRaises(ValueError):
            decode_kepler(self.v, self.acquisition(self.fixture(2, 100, wrong_clock=True), 2))
        with self.assertRaises(ValueError):
            decode_kepler(self.v, self.acquisition(self.fixture(2, 100, wrong_target=True), 2))

    def test_eagle_eye_respects_native_cadence_and_quality(self):
        from terramind import eagle_eye

        src = decode_kepler(self.v, self.acquisition(self.fixture(2, 100), 2))
        plan = eagle_eye.freeze(self.v, [src])
        report = eagle_eye.run(self.v, plan)
        data = eagle_eye.results(self.v, report)
        self.assertEqual(data["axis"], "kepler-native-cadence")
        self.assertEqual(data["coverage"][0]["eligible"], 1999)
        self.assertEqual(data["coverage"][0]["expected"], 2000)

    def test_archive_checksum_warning_requires_identical_mirror(self):
        raw = self.fixture(2, 100, bad_checksum=True)
        a = self.acquisition(raw, 2)
        with self.assertRaises(IntegrityError):
            decode_kepler(self.v, a)
        mirror = self.acquisition(raw, 2, True)
        m = self.v.verify(decode_kepler(self.v, a, mirror))
        self.assertIn(0, [r["checksum"] for r in m["fits_integrity"]])
        other = self.acquisition(self.fixture(2, 100), 2, True)
        with self.assertRaises(IntegrityError):
            decode_kepler(self.v, a, other)

    def test_search_training_only_and_heldout_challenge(self):
        train = decode_kepler(self.v, self.acquisition(self.fixture(2, 100), 2))
        h = discover_dimming(self.v, train, 0.5, 3.0, 3000, (0.06, 0.08, 0.1))
        m = self.v.verify(h)
        self.assertAlmostEqual(m["candidates"][0]["period_days"], 1.75, delta=0.005)
        self.assertEqual(replay_dimming(self.v, h), h)
        hold = decode_kepler(self.v, self.acquisition(self.fixture(3, 150), 3))
        report = challenge_dimming(self.v, h, [hold], minimum_events=5)
        self.assertEqual(self.v.verify(report)["verdict"], "survives_registered_checks")
        self.assertEqual(replay_dimming_challenge(self.v, report), report)
        with self.assertRaises(ValueError):
            challenge_dimming(self.v, h, [train])
        absent = decode_kepler(self.v, self.acquisition(self.fixture(4, 200, signal=False), 4))
        self.assertNotEqual(
            self.v.verify(challenge_dimming(self.v, h, [absent]))["verdict"],
            "survives_registered_checks",
        )

    def test_sky_shortlist_uses_later_quarters_and_catalog(self):
        from terramind import eagle_eye_sky, planet_catalog
        from terramind.vault import canonical

        train = decode_kepler(self.v, self.acquisition(self.fixture(2, 100), 2))
        hypothesis = discover_dimming(self.v, train, 0.5, 3.0, 3000, (0.06, 0.08, 0.1))
        holdouts = [
            decode_kepler(self.v, self.acquisition(self.fixture(3, 150), 3)),
            decode_kepler(self.v, self.acquisition(self.fixture(4, 200), 4)),
        ]
        catalog = planet_catalog.acquire(
            self.v,
            self.target,
            fetcher=lambda *_: (canonical([]), {}),
        )
        report = eagle_eye_sky.run(self.v, hypothesis, holdouts, catalog)
        result = eagle_eye_sky.results(self.v, report)
        self.assertEqual(
            result["candidates_tested"], len(self.v.manifest(hypothesis)["candidates"])
        )
        self.assertEqual(
            result["candidates"][0]["outcome"], "UNMATCHED_REQUIRES_INDEPENDENT_OBSERVATIONS"
        )
        self.assertFalse(result["independent_instrument_verified"])

        # End-to-end independent instrument semantic replay. All bytes in
        # this test are fabricated FITS/catalog fixtures, never observations.
        from unittest.mock import patch

        from test_sky_watch import URL, fixture

        from terramind import eagle_eye_tess, sky_sources

        def acquire(url, provider, data, limit=sky_sources.META_LIMIT):
            return sky_sources.archive(self.v, url, provider, limit, fetcher=lambda *_: (data, {}))

        with (
            patch("terramind.online_research._pace"),
            patch("terramind.online_research._cooldown", return_value=0),
        ):
            match = acquire(
                sky_sources.crossmatch_url(self.target),
                "NASA-MAST-TIC",
                canonical({"status": "COMPLETE", "data": [{"KIC": self.target, "ID": 12}]}),
            )
            independent = acquire(URL, "NASA-MAST-TESS", fixture(), sky_sources.FITS_LIMIT)
            followup = eagle_eye_tess.run(self.v, report, match, independent)
            evidence = self.v.verify(followup)
            self.assertFalse(evidence["result"]["planet_confirmed"])
            self.assertIn(
                evidence["result"]["candidates"][0]["outcome"],
                ("CROSS_TELESCOPE_SIGNAL_REPRODUCED", "NOT_REPRODUCED_OR_EPHEMERIS_DRIFT"),
            )
            evidence["result"]["planet_confirmed"] = True
            invalid = self.v.publish_manifest(evidence)
            with self.assertRaises(IntegrityError):
                self.v.verify(invalid)
        with self.assertRaises(ValueError):
            eagle_eye_sky.run(self.v, hypothesis, [train, holdouts[0]], catalog)

    def test_event_windows_require_both_local_wings(self):
        import numpy as np

        t = np.array([0.98, 1.0, 1.02, 1.15, 1.2])
        self.assertEqual(event_depths(t, np.ones(len(t)), 1.0, 1.0, 0.08), [])


if __name__ == "__main__":
    unittest.main()
