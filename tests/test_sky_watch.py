"""Simulated FITS and archive responses test mechanics, not actual discoveries."""

import importlib.util
import json
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from unittest.mock import patch
from urllib.error import URLError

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
    def test_transport_timeout_has_distinct_retry_reason(self):
        for error in (TimeoutError("read"), URLError(TimeoutError("connect"))):
            with patch("terramind.sky_sources.build_opener") as opener:
                opener.return_value.open.side_effect = error
                with self.assertRaises(FetchError) as ctx:
                    src.fetch(src.target_url(0), 20, src.META_LIMIT)
                self.assertEqual(ctx.exception.code, "sky-request-timeout")
                self.assertTrue(ctx.exception.retryable)
                self.assertEqual(ctx.exception.retry_after, 60)

    def test_unique_and_ambiguous_target(self):
        self.assertEqual(src.crossmatch(body([{"KIC": 8, "ID": 12}]), 8), 12)
        self.assertIsNone(src.crossmatch(body([{"KIC": 8, "ID": 12}, {"KIC": 8, "ID": 13}]), 8))
        with self.assertRaises(IntegrityError):
            src.crossmatch(body([{"KIC": 9, "ID": 12}]), 8)
        self.assertEqual(src.next_target(b'[{"kepid":12}]', 0), 12)

    def test_archive_index_strict_direct_links(self):
        self.assertEqual(
            src.archive_prefixes(
                b'<a href="0007/">7</a><a href="0008/">8</a><a href="../0012/">bad</a>'
            ),
            [7, 8],
        )
        self.assertEqual(
            src.archive_targets(
                b'<a href="000757076/">1</a><a href="000757077/">2</a><a href="000855555/">bad</a>',
                7,
            ),
            [757076, 757077],
        )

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
            if url == src.target_url(12):
                return b"[]", {}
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
            self.assertEqual(
                sky_watch.step(self.v, db, self.config, now=1001, fetcher=fetch), "COMPLETE"
            )
            job = db.execute("SELECT * FROM jobs WHERE lane='tile'").fetchone()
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
            for now, expected in (
                (0, "DEFERRED"),
                (1, "DEFERRED"),
                (2, "WAITING"),
                (1000, "DEFERRED"),
                (1001, "DEFERRED"),
                (2000, "FAILED"),
            ):
                self.assertEqual(
                    sky_watch.step(self.v, db, self.config, now=now, fetcher=fetch), expected
                )
            self.assertEqual(
                tuple(db.execute("SELECT lane,kepler FROM cursor").fetchone()), ("tile", 0)
            )

    def test_kepler_timeout_does_not_block_tess_and_legacy_state_migrates(self):
        calls = []

        def fetch(url, *_):
            calls.append(url)
            if url == src.target_url(0):
                raise FetchError("sky-network-error", True, 60)
            if url == src.tile_url(0):
                return body([]), {}
            raise AssertionError(url)

        with sky_watch.state(self.v) as db:
            # Simulate a persisted v1 database with a globally unique pending job.
            db.execute("DROP INDEX one_pending_sky_job_per_lane")
            db.execute("CREATE UNIQUE INDEX one_sky_job ON jobs((1)) WHERE state='PENDING'")
            db.execute(
                "INSERT INTO jobs(lane,cursor,state,attempts,due,reason) VALUES"
                "('kepler',0,'PENDING',1,120,'sky-network-error')"
            )
            db.commit()
        with sky_watch.state(self.v) as db:
            self.assertEqual(
                sky_watch.step(self.v, db, self.config, now=1, fetcher=fetch), "COMPLETE"
            )
            kepler = db.execute("SELECT * FROM jobs WHERE lane='kepler'").fetchone()
            self.assertEqual(
                (kepler["state"], kepler["attempts"], kepler["due"]), ("PENDING", 1, 120)
            )
            self.assertEqual(db.execute("SELECT tile FROM cursor").fetchone()[0], 1)
            self.assertEqual(calls, [src.tile_url(0)])
            self.assertEqual(
                sky_watch.step(self.v, db, self.config, now=120, fetcher=fetch), "DEFERRED"
            )
            self.assertEqual(calls[-1], src.target_url(0))
            self.assertEqual(
                db.execute("SELECT attempts FROM jobs WHERE lane='kepler'").fetchone()[0], 2
            )

    def test_catalog_timeout_uses_pinned_public_archive(self):
        calls = []

        def fetch(url, *_):
            calls.append(url)
            if url == src.target_url(0):
                raise FetchError("sky-request-timeout", True, 60)
            if url == src.KEPLER:
                return b'<a href="0007/">0007</a>', {}
            if url == src.archive_prefix_url(7):
                return b'<a href="000757076/">target</a>', {}
            if url == src.kepler_dir(757076):
                return b"<html>no light curves</html>", {}
            raise AssertionError(url)

        with sky_watch.state(self.v) as db:
            self.assertEqual(
                sky_watch.step(self.v, db, self.config, now=0, fetcher=fetch), "COMPLETE"
            )
            row = db.execute("SELECT * FROM jobs WHERE lane='kepler'").fetchone()
            self.assertEqual(
                (row["selection_mode"], row["target"], row["reason"]),
                ("archive", 757076, "INSUFFICIENT_KEPLER_ARCHIVES"),
            )
            self.assertIsNone(row["photometry"])
            self.assertIsNone(row["sky"])
            self.assertEqual(db.execute("SELECT kepler FROM cursor").fetchone()[0], 757076)

    def test_no_fallback_after_explicit_access_denial(self):
        calls = []

        def fetch(url, *_):
            calls.append(url)
            raise FetchError("http-403")

        with sky_watch.state(self.v) as db:
            self.assertEqual(
                sky_watch.step(self.v, db, self.config, now=0, fetcher=fetch), "FAILED"
            )
            self.assertEqual(calls, [src.target_url(0)])
            self.assertEqual(db.execute("SELECT selection_mode FROM jobs").fetchone()[0], "catalog")

    def test_completed_photometry_does_not_wait_for_catalog_metadata(self):
        calls = []

        def kepler(work, cursor):
            calls.append(("kepler", cursor))
            if cursor == 0:
                # Simulated receipt only; the live worker independently replays
                # actual photometry before publishing this state.
                work.db.execute(
                    "UPDATE jobs SET target=12,photometry='receipt' WHERE id=?", (work.job,)
                )
                work.db.commit()
                if calls.count(("kepler", 0)) == 1:
                    raise FetchError("sky-request-timeout", True, 60)
                return 12, "catalog-report", None, "NO_KEPLER_SURVIVOR"
            return 13, None, None, "INSUFFICIENT_KEPLER_ARCHIVES"

        def tile_unavailable(work, tile):
            calls.append(("tile", tile))
            raise FetchError("sky-request-timeout", True, 60)

        with (
            patch.object(sky_watch.Work, "kepler", kepler),
            patch.object(sky_watch.Work, "tile", tile_unavailable),
            patch.object(sky_watch.Work, "saved", return_value="receipt"),
        ):
            with sky_watch.state(self.v) as db:
                self.assertEqual(
                    sky_watch.step(self.v, db, self.config, now=0),
                    "PHOTOMETRY_COMPLETE_METADATA_DEFERRED",
                )
                self.assertEqual(sky_watch.step(self.v, db, self.config, now=1), "DEFERRED")
                self.assertEqual(sky_watch.step(self.v, db, self.config, now=2), "COMPLETE")
                self.assertEqual(db.execute("SELECT kepler FROM cursor").fetchone()[0], 13)
                first = db.execute("SELECT * FROM jobs WHERE id=1").fetchone()
                self.assertEqual(
                    (first["state"], first["metadata_state"], first["photometry"]),
                    ("COMPLETE", "PENDING", "receipt"),
                )
            with sky_watch.state(self.v) as db:
                self.assertEqual(
                    sky_watch.step(self.v, db, self.config, now=1000), "METADATA_COMPLETE"
                )
                self.assertEqual(db.execute("SELECT kepler FROM cursor").fetchone()[0], 13)
                first = db.execute("SELECT * FROM jobs WHERE id=1").fetchone()
                self.assertEqual(
                    (first["metadata_state"], first["sky"]), ("COMPLETE", "catalog-report")
                )
