# Autonomous deployment

TerraMind's service starts its first bounded research batch immediately when
the process starts. It does not wait for a manual research command or the next
scheduled day. Start the service only on an operator-authorized machine:
starting it opts into local computation and requests to the existing approved
public scientific data providers. It is not a general autonomous web browser.

## Deploy with Docker Compose

From the repository checkout on a Linux cloud host with Docker Compose:

```bash
docker compose up -d --build
docker compose ps
docker compose logs -f terramind dream sky-watch
docker compose exec terramind python -m terramind.service --status
docker compose exec dream python -m terramind.dream_loop --status
docker compose exec sky-watch python -m terramind.sky_watch --status
```

The default Compose launch starts three independently supervised services:
BARSACK/empirical research (`terramind`), continuous offline DREAM and
CHALLENGER (`dream`), and the Kepler/TESS EAGLE EYE survey (`sky-watch`).
They do not depend on another worker's health, completion, or network response.
Each uses its own persistent volume, process and restart policy. DREAM has no
network interface; a source timeout does not stall it. The sky worker keeps
raw observations moving while catalog metadata retries are queued separately.
The local portfolio defaults to processing all registered campaigns before the
next online batch. Each individual lab continues according to its evidence
and resource budget; this is not a promise of continuous new discoveries.

The research image defaults to the service entrypoint. The named `terra-vault` volume
persists research artifacts, SQLite checkpoints and source cooldowns across
container and host restarts. Docker's restart policy starts it again unless
you explicitly stop it. Keep the volume and back it up; **do not** use
`docker compose down -v` unless deliberately deleting the research history.
No web port is published; reports are inspected locally through the CLI.

The Compose service runs as UID/GID 10001, with a read-only container root,
dropped capabilities, bounded logs, memory, CPU and PID limits. The supplied
defaults are 2 CPU cores and 2 GiB memory **per worker**, or up to 6 CPU
cores and 6 GiB for the complete node. Set
`TERRAMIND_RESEARCH_CPUS`, `TERRAMIND_DREAM_CPUS`, `TERRAMIND_SKY_CPUS`
and the corresponding `*_MEMORY` variables to fit the host. Set
`TERRAMIND_DREAM_WORKERS` (1–8) for parallel lab evaluation. Research and sky retain their 20 GiB soft Vault budgets; DREAM defaults to
a 2 GiB soft budget. Overrides are
`TERRAMIND_RESEARCH_MAX_VAULT_BYTES`, `TERRAMIND_DREAM_MAX_VAULT_BYTES`,
and `TERRAMIND_SKY_MAX_VAULT_BYTES`. The sky poll defaults to 60 seconds
with provider cooldowns enforced. Storage pauses retain evidence; provision
real filesystem quotas and backup all three named volumes
(`terra-vault`, `dream-vault`, `sky-vault`). A build/deployment needs a
Docker-enabled host; the services can also run independently without Docker.

## Deploy without Docker

With Python 3.10 or later, from the project directory:

```bash
python -m terramind.service --vault "$HOME/.terramind-research"
```

For boot-time startup on a Linux VM using systemd, place the checked-out
project at `/opt/terramind` (root-owned, readable by the service), then:

```bash
sudo install -m 0644 deploy/terramind.service /etc/systemd/system/terramind.service
sudo systemctl daemon-reload
sudo systemctl enable --now terramind.service
sudo journalctl -u terramind.service -f
sudo systemctl status terramind.service
```

The unit uses a dedicated dynamic user, managed persistent state directory
and resource limits. The systemd deployment uses `/var/lib/terramind`; access
status under authorized local administrative control. Deploy one service
per Vault on local persistent storage, not multiple replicas sharing
an unreliable network filesystem.

## What happens automatically

1. Create an immutable research-cycle plan for every registered world
   (currently 25 campaigns with one seed, plus 50 public metadata requests).
2. Start a local batch and a bounded internet batch immediately. Existing
   Challenger and Vault verification and per-provider cooldowns remain active.
3. Independently fetch the two approved botanical/wildlife observations
   and compare the registered trait hypotheses. Persist the acquired dataset
   before analysis so interruptions do not substitute new source data.
4. Commit checkpoints after each completed campaign and retain failures.
   If a process is interrupted, the next invocation resumes the same plan hash;
   it does not discard work or create a new cycle.
5. When all jobs have been attempted and both observational labs are terminal,
   record COMPLETE or COMPLETE_WITH_SOURCE_FAILURES. Wait until the configured
   cycle interval has elapsed after completion, then create the next plan.

Default configuration:

| Setting | Environment variable | Default |
| --- | --- | --- |
| Idle poll | TERRAMIND_POLL_SECONDS | 30 s |
| Interval after completed cycle | TERRAMIND_CYCLE_SECONDS | 24 h |
| Local campaigns per batch | TERRAMIND_LOCAL_BATCH | 2 (32 in Compose; covers all registered models) |
| Public metadata jobs per batch | TERRAMIND_ONLINE_BATCH | 2 |
| Records per query | TERRAMIND_METADATA_ROWS | 3 |
| Network timeout | TERRAMIND_TIMEOUT_SECONDS | 15 s |
| Soft Vault size budget | TERRAMIND_MAX_VAULT_BYTES | 20 GiB |
| Free disk reserve | TERRAMIND_RESERVE_BYTES | 512 MiB |

The service observes provider cooldowns and records public-source errors.
Biology acquisition has at most three failed attempts per cycle, with bounded
exponential backoff and provider-requested waiting. An active cooldown alone
does not consume an attempt. A malformed provider payload is a terminal source
failure; valid but insufficient observations are retained and marked failed.
A corrupt or inconsistent archived artifact still fails closed. The service
requires its Vault root to be owned by the service user with no group or other
permissions (use `chmod 700 PATH` for an existing directory you own).

The disk budget is checked before each tick and before biology work. It is
a **soft** threshold; work inside a bounded batch can cross it, so provision
filesystem quotas and free-space monitoring for a hard limit. The service
pauses automatically when the threshold is reached and resumes when storage
is available. It never deletes evidence automatically.

The service status contains current plan/checkpoint, campaign and query counts,
failed-source count, candidate metadata count and biology report addresses.
A separate process can inspect it without running research. Logs report
completion, not claims of discoveries. Healthchecks require a live service lock and a recent heartbeat;
a lengthy science batch can be slower than a heartbeat threshold if the
operator increases batch limits substantially.

To run just one immediate bounded batch and exit, useful for deployment testing:

```bash
python -m terramind.service --vault "$HOME/.terramind-research" --once
python -m terramind.service --vault "$HOME/.terramind-research" --status
```

A narrow `--models MODEL_ID` scope can be supplied for testing a newly created
cycle. Changing configuration or model selection does not change an existing
active frozen plan. To stop gracefully, send SIGTERM or Ctrl+C. A request
or local computation already in progress may finish before stopping. A hard
termination can repeat an uncommitted idempotent GET or local calculation.

## Limits of autonomy

The default service runs the existing mathematical world campaigns, approved
public metadata discovery and two validated observational workflows. It does
not install the optional astronomy photometry libraries, automatically fetch
unbounded telescope time series, create new executable code, manipulate
organisms, publish findings, alter safety permissions, or confirm claimed
discoveries. New candidate generation and real-world independent validation
are limited to implemented evidence pipelines. Continued research is not
a guarantee of novelty. No cloud account or running server is created by
these deployment files.

The live empirical portfolio also acquires the NOAA NDBC standard meteorological
product at pilot station 46042 and runs the hourly temperature EAGLE EYE adapter.
The same source bytes are used for the archive summary and anomaly analysis,
with durable receipts and existing provider cooldowns. The manual
`buoy-acquire STATION` command supports other station identifiers. The
autonomous portfolio currently has one fixed NDBC pilot station; it is not a
worldwide buoy survey. A short snapshot is retained without a screen if it
cannot support chronological partitions.

New live empirical reports use algorithm v2: coastal observations with no
verified usable rows are marked insufficient rather than falling back to
preliminary or flagged readings. v1 historical receipts remain reproducible.
The disclosure dossier verifies live receipts before showing results, and
training export rejects non-reproducible live reports and excludes legacy
all-unverified coastal reports.
