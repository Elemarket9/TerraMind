# Reading TerraMind's source

The open-source research engines are local-first and independently replayable.
Start with the public CLI in `terramind/__main__.py`.

| Component | Source | Responsibility |
| --- | --- | --- |
| Harvester | `harvester/src/main.cpp`, `harvester/src/core/` | Bounded native acquisition and content hashing |
| Vault | `terramind/vault.py`, `queue.py` | Immutable evidence, durable acquisition jobs |
| BARSACK | `terramind/service.py`, `research_cycle.py`, `online_research.py` | Coordinated acquisition and research |
| GENESIS | `terramind/symbolic.py`, `astronomy.py` | Candidate mathematical and astronomical relationships |
| EAGLE EYE | `terramind/eagle_eye.py`, `eagle_followup.py`, `sky_watch.py` | Weak signals, frozen later challenges, resilient sky surveying |
| DREAM | `terramind/dream.py`, `dream_loop.py`, `wild_dream.py` | Candidate generation, persistent revisions and virtual experiments |
| CHALLENGER | `terramind/challenger.py`, `worlds.py` | Independent evidence checks, model-relative verdicts and replay |
| ORACLE | `terramind/oracle.py` | Frozen forecasts and later scoring |
| EVOLUTION | `terramind/evolution.py`, `world_evolution.py` | Evidence-gated revisions and selection |
| Public evidence | `terramind/dossier.py`, `training_data.py`, `peer.py` | Replay-gated reports, training exports and signed evidence exchange |

Each world-specific module implements a bounded model; inspect its contract and
corresponding tests before interpreting a result. See `docs/` for individual
domain methods and limitations. Do not mistake a simulation verdict for an
experimental observation. Private Vaults and third-party datasets are not part
of the source distribution.

## Formatting

Python uses Ruff with the repository configuration (PEP 8, 100 columns):

```bash
ruff format terramind tests
ruff format --check terramind tests
```

The native C++ Harvester uses the root `.clang-format` configuration:

```bash
clang-format -i harvester/src/main.cpp harvester/src/core/sha256.cpp harvester/src/core/sha256.hpp
make -C harvester
```

Keep functional changes separate from formatting when possible.
