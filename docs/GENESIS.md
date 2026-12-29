# GENESIS: first astronomical hypothesis engine

GENESIS learns a candidate repeating dimming period from real public Kepler
photometry and freezes the proposed period, epoch and duration before
examining later quarters. CHALLENGER then tries to refute that candidate
with disjoint observations, local baselines, shifted phases, sampling
coverage, odd/even comparisons and differing processing levels.

This first experiment intentionally uses a known example, KIC 11446443
(TrES-2). The [NASA Exoplanet Archive](https://exoplanetarchive.ipac.caltech.edu/overview/KIC%2011446443)
lists a roughly 2.47-day period and the planet's 2006 discovery; the
catalog label and period are not passed into the algorithm. The target was
selected as a known positive benchmark, so recovering the signal is neither
an unbiased target search nor a novel planet discovery. Kepler SAP and
PDCSAP are calibrated aperture photometry products, **not raw detector
packets**. The latter is processed to remove systematics.

## Acquisition and reproducibility

Source: [MAST Kepler public data](https://archive.stsci.edu/missions-and-data/kepler),
[archive manual](https://archive.stsci.edu/kepler/manuals/KDMC-10008-003-Archive_Manual.pdf),
and [official public S3 copy](https://registry.opendata.aws/mast-kepler/).
Public-domain Kepler mission data; acknowledge NASA's Kepler mission and
the Mikulski Archive for Space Telescopes (MAST), STScI. The original
provider files remain local in the Vault. Install optional dependencies:

```sh
python -m pip install -r requirements-astronomy.txt
make -C harvester
python -m terramind queue-add https://archive.stsci.edu/pub/kepler/lightcurves/0114/011446443/kplr011446443-2009259160929_llc.fits --provider NASA-MAST-KEPLER --version public-nominal --format FITS --rights public-domain --level calibrated-light-curve --max-bytes 10485760
python -m terramind queue-add https://stpubdata.s3.amazonaws.com/kepler/public/lightcurves/0114/011446443/kplr011446443-2009259160929_llc.fits --provider NASA-MAST-KEPLER --version public-nominal --format FITS --rights public-domain --level calibrated-light-curve --max-bytes 10485760
python -m terramind queue-run --concurrency 2 --per-host 1
python -m terramind decode-kepler PRIMARY_ACQUISITION --mirror MIRROR_ACQUISITION
python -m terramind replay-kepler TRAINING_CURVE
python -m terramind discover-dimming TRAINING_CURVE
python -m terramind manifest HYPOTHESIS_SHA
python -m terramind replay-dimming HYPOTHESIS_SHA
```

The decoder verifies the nominal public archive path and same-target header,
time system BJD − 2454833 (TDB), cadence and FITS photometry columns, units,
shape, structural integrity and available FITS checksums. It retains both
SAP and PDCSAP flux, errors, native quality flags, times, and cadence numbers,
including unusable samples. Only zero provider quality flags and finite
positive flux/errors with valid timestamps enter the search. No interpolation.

**Source checksum anomaly:** the actual three MAST archive products had
failed CHECKSUM cards in LIGHTCURVE/APERTURE, with no DATASUM cards. The
decoder rejects failed/missing CHECKSUM without a byte-identical separately
acquired official MAST cloud archive copy; a failed DATASUM is always
rejected. Both archive copies for each product matched SHA-256 exactly.
This supports transport/archival-byte consistency; it does not certify
that the original header checksum is correct or that the scientific
observations themselves are error-free. The failed checks are retained in
every decoded manifest and the benchmark remains exploratory.

## Search

- Normalized PDC flux and supplied uncertainties; bounded coarse 12,000-point
  frequency grid spanning 0.5–10 days and a fixed six-duration grid.
- Astropy Box Least Squares (likelihood objective), five distinct frequency
  peaks separated by at least the training-window frequency resolution, then
  201-point local refinements. Preserve the full coarse periodogram and
  ranked candidate parameters, including harmonic alternatives.
- No catalog-derived target period, no learned parameter from holdout and
  no formal detection probability from the optimized training score.
  Grid resolution is finite: this is not an exhaustive search of all periods.

## Challenge the frozen candidate

Acquire and decode later distinct quarters only after producing the candidate:

```sh
python -m terramind challenge-dimming HYPOTHESIS_SHA HOLDOUT_CURVE_A HOLDOUT_CURVE_B
python -m terramind replay-dimming-challenge REPORT_SHA
```

CHALLENGER independently replays training source and search, then independently
replays each later source. It rejects same/overlapping quarters, different
target IDs, or training/holdout leakage. For each predicted transit center use
actual eligible in-window samples and both disjoint local wings for a median
baseline. Report expected vs supported events, signed event depths, and
the same checks at fixed +0.25/+0.50/+0.75-cycle phase shifts. Require adequate
coverage for every control and every holdout, a majority positive dimming
fraction, depth consistency, separation from controls, and odd/even depth
agreement. Record all event-level counterevidence and abstentions.

The original training period, epoch and duration are held fixed throughout.
SAP/PDC are two processing variants of the **same instrument**; agreement
is not independent astrophysical confirmation. Neither local baseline nor
odd/even control excludes all eclipsing binaries, contamination, pointing
systematics, stellar variability or aliases. New science still requires
independent observations, calibrated statistical evidence and review.
