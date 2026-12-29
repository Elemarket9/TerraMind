# EAGLE EYE autonomous sky survey

A separate, unattended archive-research worker. It starts a job immediately
on launch and alternates between:

- A keyset cursor over NASA's Kepler stellar catalog. Three observation
  archives are selected from filenames before photometry is inspected.
  A training-only periodic dimming shortlist is challenged on two later
  Kepler quarters and compared against the KOI catalog. Surviving candidates
  trigger an exact KIC-to-TIC catalog lookup and a bounded TESS SPOC search.
- A rotating grid of 648 sky tiles (10-degree coordinate spacing, 8-degree
  cone query). Each job samples at most one target from the first returned
  MAST page, using two photometric processing channels and training,
  calibration and holdout windows. No tile is claimed to be fully surveyed.

TESS photometry must independently match the catalog target and archive
filename, have valid FITS checksums, declared barycentric TDB timing and
valid cadence/quality information. The Kepler training ephemeris is frozen:
no re-fitting on TESS. Both PDC and SAP must exhibit recurring dimming at the
predicted phase relative to off-phase controls. PDC and SAP share an
instrument; agreement is not two telescope detections. Missing coverage,
ambiguous target identity, known periods, and non-reproduction are retained.
A positive cross-telescope result is evidence of a repeated signal, not
confirmation of a planet. Blends, timing drift, stellar activity and
catalog errors remain possible. The service never controls telescopes,
claims comprehensive sky coverage, or publishes findings automatically.

## Linux or cloud VM

The default full deployment starts the dedicated sky worker alongside
the research service and offline DREAM: `docker compose up -d --build`.
For a sky-only node or diagnostic deployment, use the following standalone
file. It defines the same sky worker and named volume:

```sh
docker compose -f compose.sky.yaml up -d --build
docker compose -f compose.sky.yaml logs -f sky-watch
docker compose -f compose.sky.yaml exec sky-watch python -m terramind.sky_watch --status
```

Alternatively:

```sh
python -m pip install -r requirements-astronomy.txt
python -m terramind.sky_watch --vault .terramind-sky
python -m terramind.sky_watch --vault .terramind-sky --status
```

Use `--once` for one scheduling step; `--poll` controls the interval (default
3600 seconds). The standalone CLI default soft storage budget is 20 GiB with 512 MiB free
space reserve; configure with `--max-bytes`. Both Compose launch paths set
a 60-second poll and 20 GiB soft budget by default, tunable using
`TERRAMIND_SKY_POLL_SECONDS` and `TERRAMIND_SKY_MAX_VAULT_BYTES`. The service requires a private
owner-only directory, HTTPS access to public scientific archives, and a
persistent volume. Provider requests and retries are bounded. Timeouts are distinguished from
other network failures. On a stellar-catalog timeout or active provider cooldown, the Kepler lane pins
selection from the public MAST light-curve directory instead; it does not
switch sources following access denials or invalid responses. Archived
photometry is challenged and replayed before requesting KOI metadata. The
photometry receipt remains visible in status even if catalog comparison is
unavailable; it cannot establish novelty. A completed photometry job advances
the Kepler cursor while catalog/TESS follow-up is persisted in a separate
retry state, with a separate retry budget. Follow-up work is interleaved with
new observations, without advancing or rewinding the survey cursor. A deferred Kepler job preserves
its cursor, evidence and retry deadline while the TESS tile lane can continue
(and vice versa). A SQLite ledger
records the job cursor, failures, and immutable acquisition/report addresses;
restarts reuse verified artifacts. Integrity failures pause the survey
for inspection. Provider outages are not reported as scientific findings.
Status shows the most recent 20 jobs including their exact reason codes.

Replay an independent follow-up from the archived inputs without network:

```sh
python -m terramind --vault .terramind-sky eagle-eye-tess SKY_REPORT TIC_ACQUISITION TESS_ACQUISITION
python -m terramind --vault .terramind-sky eagle-eye-tess-results FOLLOWUP_REPORT
```

The rotating sampler is not an exhaustive or live sky monitor. It searches
existing public photometry, cannot observe unmeasured regions, and may detect
signals already known to other catalogs. The archive replay tests use
simulated FITS and metadata; live provider availability and coverage must be
verified on the deployment host.

Provider documentation: [NASA Exoplanet Archive](https://exoplanetarchive.ipac.caltech.edu/),
[MAST API](https://mast.stsci.edu/api/v0/), [TESS archive](https://archive.stsci.edu/missions-and-data/tess).
