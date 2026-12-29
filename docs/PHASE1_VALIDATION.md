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

## Native C++ Harvester and Python parity (2026-12-29)

The integrated native path was exercised against the same four publicly
available GHCN stations. The Tokyo/Rio run used the native executable followed
by Python ingest; the Nairobi/Reykjavik run used the public
`fetch-ghcn-native` CLI. In both runs, the independently downloaded before/after
version files matched. Every derived snapshot was verified and replayed to its
identical content address. This is another acquisition of the same report
version, not 274,153 additional independent observations.

| Station | Native-derived snapshot SHA-256 | Daily element records |
| --- | --- | ---: |
| JA000047662 | faf3adb0506a82293650a64d0d7b9afca509b60c27cbf51fbfef4a7b27fb579e | 106415 |
| BR000083743 | 09c96bdc5f7455fcf91698b41a94765e1ea933c556c45312fd741fc182139312 | 15891 |
| KEM00063741 | a51cd4d18cf74db57352780720090da7ca1d5cab4f3c0d7d6f5d859fb27d936c | 40194 |
| IC000004030 | db7039cf1bf51666f28dc78cce93c2dc24d88adf3e8a0c1e10544c5ae1bf42ef | 111653 |

Local Linux build and 26 tests pass (13 foundation + 13 native integration):
cross-language canonical byte parity, duplicate acquisition history, existing
blob corruption refusal, expected checksum mismatch, shared quota even for
unknown-length concurrent downloads, per-object limit, exclusive writer lock,
HTTP error/partial/truncated/redirect refusal, TLS via a test-local trust root,
actual mid-transfer process kill followed by clean restart, and native source
version bracketing plus snapshot replay. Test-local HTTPS serves only isolated
fixtures, not measured data. Live NOAA verification is separate. Native
Windows, actual SDR hardware, authenticated satellite downloads, durable queued
jobs, and validated Range resume are not certified by these tests.
