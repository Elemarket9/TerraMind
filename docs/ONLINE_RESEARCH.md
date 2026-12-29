# Online research runner

Every registered DREAM world has a research topic and a bounded source discovery
plan. The 23-domain append-only v1 catalogue covers the original physics, Earth,
mathematics, computing, plant, space, materials, ocean, spacetime, matter, repair,
relativity, quantum, cosmology and marine domains, plus eight biological domains.
See [Biology laboratories](BIOLOGY_ENGINES.md).

This is a public-source acquisition and discovery layer, not a general-purpose
browser, trained scientific model, or automatic proof evaluator. It can run
without an operator selecting each individual article or dataset.

## Run on Linux or WSL

From the repository root, choose a local Vault directory. No account or API key
is required for these public endpoints.

```bash
VAULT="$HOME/.terramind-research"
PLAN=$(python -m terramind --vault "$VAULT" online-plan --rows 5)
python -m terramind --vault "$VAULT" online-run "$PLAN" --limit 46
python -m terramind --vault "$VAULT" online-status "$PLAN"
```

The plan covers two public metadata queries per domain (46 requests at most
before retries). The runner prints the checkpoint after each completed or failed
job. To resume interrupted or rate-limited work, run the same plan again.
Use the plan hash with status to retrieve the latest durable checkpoint. A
failed job is recorded, not automatically retried indefinitely; create a new
plan to requery failed jobs. An operator can invoke this command periodically
with a local scheduler; there is no always-on service installed by TerraMind.

For a narrower search and actual coastal water-level observations:

```bash
PLAN=$(python -m terramind --vault "$VAULT" online-plan \
  --domains OCEAN SPACE --rows 3 --ocean-station 9414290 20250101 20250101)
python -m terramind --vault "$VAULT" online-run "$PLAN" --limit 5
python -m terramind --vault "$VAULT" online-status "$PLAN"
# Pass the final checkpoint hash, not the initial plan hash:
python -m terramind.private_node --vault "$VAULT" online-replay CHECKPOINT_HASH
```

The private-node CLI permits only offline planning, status and replay; live
requests are disabled. This is an application profile, not OS-level isolation.

## Sources and evidence

- [Crossref REST API](https://www.crossref.org/documentation/retrieve-metadata/rest-api/):
  publication search; DOI, title, type and year when present.
- [DataCite REST API](https://support.datacite.org/docs/rest-api): dataset
  metadata; DOI, title, resource type and year when present.
- [NOAA CO-OPS API](https://api.tidesandcurrents.noaa.gov/api/prod/):
  explicitly chosen measured coastal water-level station and date interval,
  decoded with the existing ocean-observations schema.

The registered topic catalogue is immutable for v1 replay; changes require a
new version of the plan schema. Search results may be empty, irrelevant,
incomplete, duplicated across sources or subsequently revised. The original
response bytes are content-addressed and archived with their request URI,
provider, retrieval time and available response metadata. The index is rebuilt
from those bytes during verification. A local hash proves consistency with
archived bytes, not the truth of the source, authorship, or an independently
authenticated response. Failed requests are audit records, not scientific proof.
Bibliographic metadata is not evidence for a new scientific claim. Full-text
retrieval, dataset DOI resolution, license evaluation, scientific validation and
research model updates are separate operations not automated by this runner.
NOAA observations are kept in their own empirical evidence lane.

## Operational boundaries

- Fixed HTTPS API origins and paths, validated plan URLs, no redirects,
  no arbitrary URL following, no credentials or execution of retrieved content.
- TLS certificate verification; bounded request timeouts, 1–3 attempts,
  maximum 2 MiB response, 1–10 indexed records, 1–64 jobs per plan.
  Socket/header delays can exceed the application-level elapsed time budget;
  use process supervision if a hard wall-clock limit is required.
- Per-provider request pacing and persistent Retry-After handling. A long
  cooldown pauses pending work until a later invocation.
- One runner per local Vault via POSIX file lock. SQLite durable checkpoints
  are written after immutable content publication. An interrupted transaction
  may repeat one idempotent GET. Separate nodes must independently respect
  provider quotas; there is no distributed rate limiter.
- Response bytes remain local until source rights are reviewed. Online metadata
  manifests and raw Crossref/DataCite acquisitions are blocked from peer export.
- Operate under a dedicated account and restrict Vault filesystem permissions
  for private work. Monitor disk usage; research archives accumulate until
  the operator manages retention. Do not expose the CLI or Vault as a public service.

Unit tests use clearly identified source-shaped fixtures and cover resume,
replay, malicious endpoint and index substitution, response limits, TLS
failures, throttling and private-profile restrictions. Live provider tests are
separate and depend on provider and network availability.
