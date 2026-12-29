"""Simulated FITS and archive responses test mechanics, not actual discoveries."""

import importlib.util
import json
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from unittest.mock import patch

from terramind import eagle_eye_tess as tess
from terramind import eagle_eye_tile as tile
from terramind import sky_sources as src
from terramind import sky_watch
from terramind.online_research import FetchError
from terramind.service import Config
from terramind.vault import IntegrityError, Vault

SCIENCE = all(importlib.util.find_spec(n) is not None for n in ("numpy", "astropy"))
TIC = 12
NAME = f"tess2024000000000-s0001-{TIC:016d}-0001-s_lc.fits"
URL = src.tess_url(NAME, TIC)


def body(rows):
    return json.dumps({"status": "COMPLETE", "data": rows}).encode()


def fixture(signal=True, wrong_clock=False):
    import numpy as np
    from astropy.io import fits

    t = 1500 + np.arange(2000) * 0.02
    phase = (t + tess.OFFSET - 100.3 + 1.75 / 2) % 1.75 - 1.75 / 2
    f = 100000 + np.sin(t * 48) * 10
    if signal:
        f -= 1000 * (np.abs(phase) < 0.06)
    cols = [
        fits.Column(name="TIME", format="D", unit="BJD - 2457000", array=t),
        fits.Column(name="CADENCENO", format="J", array=np.arange(len(t))),
        fits.Column(name="QUALITY", format="J", array=np.zeros(len(t), dtype=int)),
    ]
    for field in ("SAP_FLUX", "PDCSAP_FLUX"):
        cols.extend(
            [
                fits.Column(name=field, format="E", unit="e-/s", array=f),
                fits.Column(
                    name=field + "_ERR", format="E", unit="e-/s", array=np.full(len(t), 20.0)
                ),
            ]
        )
    light = fits.BinTableHDU.from_columns(cols, name="LIGHTCURVE")
    for key, val in {
        "TICID": TIC,
        "TIMESYS": "UTC" if wrong_clock else "TDB",
        "TIMEREF": "SOLARSYSTEM",
        "TIMEUNIT": "d",
        "BJDREFI": 2457000,
        "BJDREFF": 0.0,
        "TSTART": float(t[0]),
        "TSTOP": float(t[-1]),
    }.items():
        light.header[key] = val
    h = fits.PrimaryHDU()
    h.header["TELESCOP"] = "TESS"
    h.header["TICID"] = TIC
    h.header["SECTOR"] = 1
    stream = BytesIO()
    fits.HDUList([h, light]).writeto(stream, checksum=True)
    return stream.getvalue()


class SourceTests(TestCase):
    def test_unique_and_ambiguous_target(self):
        self.assertEqual(src.crossmatch(body([{"KIC": 8, "ID": 12}]), 8), 12)
        self.assertIsNone(src.crossmatch(body([{"KIC": 8, "ID": 12}, {"KIC": 8, "ID": 13}]), 8))
        with self.assertRaises(IntegrityError):
            src.crossmatch(body([{"KIC": 9, "ID": 12}]), 8)
        self.assertEqual(src.next_target(b'[{"kepid":12}]', 0), 12)

    def test_tile_geometry(self):
        row = {"target_name": "12", "obs_collection": "TESS", "obsid": 1, "s_ra": 5, "s_dec": -85}
        self.assertEqual(len(src.tile_sample(body([row]), 0)), 1)
        self.assertEqual(src.tile_sample(body([dict(row, s_dec=85)]), 0), [])
        self.assertEqual(src.TILES, 648)


@skipUnless(SCIENCE, "Optional astronomy dependencies required")
class SurveyTests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.v = Vault(Path(tmp.name))
        self.config = Config(reserve=1024**2)
        for key, value in (("_pace", None), ("_cooldown", 0)):
            p = patch("terramind.online_research." + key, return_value=value)
            p.start()
            self.addCleanup(p.stop)

    def acquisition(self, url, provider, data, limit=src.META_LIMIT):
        return src.archive(self.v, url, provider, limit, fetcher=lambda *_: (data, {}))

    def test_tess_checks_frozen_timing_both_channels(self):
        candidate = {
            "period_days": 1.75,
            "epoch_bkjd": 100.3,
            "duration_days": 0.12,
            "depth_fraction": 0.01,
        }
        for signal in (True, False):
            ref = self.acquisition(URL, "NASA-MAST-TESS", fixture(signal), src.FITS_LIMIT)
            window, channels, _ = tess.load_tess(self.v, ref, TIC)
            self.assertGreater(window[0], 3000)
            self.assertEqual(
                tess.assess(candidate, window, channels)["outcome"],
                "CROSS_TELESCOPE_SIGNAL_REPRODUCED"
                if signal
                else "NOT_REPRODUCED_OR_EPHEMERIS_DRIFT",
            )
            channels["sap"] = tuple(x[:10] for x in channels["sap"])
            self.assertEqual(
                tess.assess(candidate, window, channels)["outcome"], "INSUFFICIENT_COVERAGE"
            )
        ref = self.acquisition(URL, "NASA-MAST-TESS", fixture(wrong_clock=True), src.FITS_LIMIT)
        with self.assertRaises(IntegrityError):
            tess.load_tess(self.v, ref, TIC)

    def test_resume_and_tile_replay(self):
        row = {
            "target_name": "12",
            "obs_collection": "TESS",
            "obsid": 1,
            "s_ra": 5,
            "s_dec": -85,
            "dataURL": "mast:TESS/product/" + NAME,
        }
        calls = []

        def fetch(url, *_):
            calls.append(url)
            if url == src.target_url(0):
                return b'[{"kepid":12}]', {}
            if url == src.kepler_dir(12):
                return b"<html>no light curves</html>", {}
            if url == src.tile_url(0):
                return body([row]), {}
            if url == URL:
                if calls.count(url) == 1:
                    raise FetchError("network", True, 60)
                return fixture(), {}
            raise AssertionError(url)

        with sky_watch.state(self.v) as db:
            self.assertEqual(
                sky_watch.step(self.v, db, self.config, now=0, fetcher=fetch), "COMPLETE"
            )
            self.assertEqual(
                sky_watch.step(self.v, db, self.config, now=1, fetcher=fetch), "DEFERRED"
            )
        with sky_watch.state(self.v) as db:
            self.assertEqual(
                sky_watch.step(self.v, db, self.config, now=1000, fetcher=fetch), "COMPLETE"
            )
            job = db.execute("SELECT * FROM jobs ORDER BY id DESC LIMIT 1").fetchone()
            self.assertEqual(job["reason"], "ONE_TARGET_SAMPLE")
            report = self.v.verify(job["sky"])
            self.assertEqual(report["schema"], tile.SCHEMA)
            self.assertEqual(report["tic"], TIC)
            self.assertEqual(db.execute("SELECT tile FROM cursor").fetchone()[0], 1)
            report["result"]["coverage"] = "EXHAUSTIVE"
            forged = self.v.publish_manifest(report)
            with self.assertRaises(IntegrityError):
                self.v.verify(forged)
        self.assertEqual(calls.count(src.tile_url(0)), 1)

    def test_failed_catalog_does_not_advance_cursor(self):
        def fetch(*_):
            raise FetchError("network", True, 60)

        with sky_watch.state(self.v) as db:
            for now, expected in ((0, "DEFERRED"), (1000, "DEFERRED"), (2000, "FAILED")):
                self.assertEqual(
                    sky_watch.step(self.v, db, self.config, now=now, fetcher=fetch), expected
                )
            self.assertEqual(
                tuple(db.execute("SELECT lane,kepler FROM cursor").fetchone()), ("tile", 0)
            )
