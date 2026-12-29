# Initial Barsack validation

These are real public NOAA GHCN-Daily observations, downloaded on 2026-12-29 UTC. This is software/data-ingestion validation, not a trained AI or hazard prediction result.

The source version was verified unchanged at both ends of the download sequence: `3.35-upd-2026122718`. Original observations were stored locally, not committed to this repository. The pipeline retained missing and flagged records and reproduced the same snapshot address from archived inputs for each station.

| Station ID | Region | Daily element records (including missing) | Missing | Provider flagged | Snapshot SHA-256 |
| --- | --- | ---: | ---: | ---: | --- |
| JA000047662 | Tokyo | 106415 | 11782 | 61 | 49cc30219c3a5e23d615f39a85e19daa92f43b92a5212c51ee2d4294d727a496 |
| BR000083743 | Rio de Janeiro | 15891 | 9969 | 2 | 5e29f0c0ed7cad537c24db5693d74c2bf7c968cd7e440c1b06d06925a7068252 |
| KEM00063741 | Nairobi | 40194 | 15845 | 7 | 6300e2e65ab6e08e207968f8309696a33bc0321d2a0c15305dbe3878944c1406 |
| IC000004030 | Reykjavik | 111653 | 5132 | 1 | a0c198847b086e73f061c32f6bf4c88c4b5ff91f3a0adc03bf64a37eeb76574b |

Total: 274,153 daily element records; 231,425 nonmissing. Records count individual elements and dates, not independent measurements or distinct days. Provider flags and missing counts can overlap.

The provider dataset is periodically revised. A later fresh download will not necessarily recreate these exact snapshots; exact replay requires the original source bytes. Snapshot addresses above are evidence from this development run, not independently audited public artifacts.

The offline unit suite checks record parsing, recovery detection, missingness, provenance, deterministic replay, node portability, unexpected data and immutable content integrity. Its synthetic fixtures are only tests of software behavior.

No cloud hosting has been deployed; no hardware outside the development environment was verified; no model has been trained.
