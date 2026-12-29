"""Offline Discovery Dossier & Prometheus/JSON metrics generator.

Reads only the local content-addressed Vault and durable SQLite service state.
Never performs network requests and never elevates exploratory anomalies or
metadata leads into confirmed scientific discoveries.
"""

from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
import os
import time

from . import research_cycle as cycle, service


def vault_bytes(root: Path) -> int:
    if not root.exists():
        return 0
    total = 0
    for dirpath, _, filenames in os.walk(root, followlinks=False):
        for name in filenames:
            try:
                total += (Path(dirpath) / name).lstat().st_size
            except FileNotFoundError:
                continue
    return total


def metrics(vault) -> dict:
    """Compute read-only operational metrics for JSON or Prometheus export."""
    st = service.status(vault)
    run = st.get("run")
    bio = st.get("biology") or []
    emp = st.get("empirical") or []
    hb = st.get("heartbeat")
    now = time.time()
    hb_age = max(0.0, now - hb) if hb is not None else -1.0
    bio_counts = Counter(job.get("state", "UNKNOWN") for job in bio)
    emp_counts = Counter(job.get("state", "UNKNOWN") for job in emp)

    return {
        "service_state": st.get("service", "NOT_STARTED"),
        "service_up": 1 if st.get("service") in ("RUNNING", "WAITING") else 0,
        "heartbeat_age_seconds": round(hb_age, 2),
        "vault_bytes": vault_bytes(vault.root),
        "run_id": run["id"] if run else 0,
        "local_completed": run["local_done"] if run else 0,
        "local_total": run["local_total"] if run else 0,
        "online_completed": run["online_done"] if run else 0,
        "online_total": run["online_total"] if run else 0,
        "online_failed": run["online_failed"] if run else 0,
        "catalogue_count": run["catalogue_count"] if run else 0,
        "biology_states": dict(sorted(bio_counts.items())),
        "empirical_states": dict(sorted(emp_counts.items())),
    }


def render_prometheus(m: dict) -> str:
    """Render operational metrics in Prometheus text exposition format."""
    lines = [
        "# HELP terramind_service_up Whether TerraMind autonomous service is active (1=RUNNING/WAITING, 0=otherwise).",
        "# TYPE terramind_service_up gauge",
        f"terramind_service_up {m['service_up']}",
        "# HELP terramind_heartbeat_age_seconds Age in seconds of the latest durable service heartbeat (-1 if none).",
        "# TYPE terramind_heartbeat_age_seconds gauge",
        f"terramind_heartbeat_age_seconds {m['heartbeat_age_seconds']}",
        "# HELP terramind_vault_bytes Total size of the TerraMind Vault in bytes.",
        "# TYPE terramind_vault_bytes gauge",
        f"terramind_vault_bytes {m['vault_bytes']}",
        "# HELP terramind_cycle_local_completed Completed local research campaigns in the latest cycle.",
        "# TYPE terramind_cycle_local_completed gauge",
        f"terramind_cycle_local_completed {m['local_completed']}",
        "# HELP terramind_cycle_local_total Planned local research campaigns in the latest cycle.",
        "# TYPE terramind_cycle_local_total gauge",
        f"terramind_cycle_local_total {m['local_total']}",
        "# HELP terramind_cycle_online_completed Attempted online research jobs in the latest cycle.",
        "# TYPE terramind_cycle_online_completed gauge",
        f"terramind_cycle_online_completed {m['online_completed']}",
        "# HELP terramind_cycle_online_total Planned online research jobs in the latest cycle.",
        "# TYPE terramind_cycle_online_total gauge",
        f"terramind_cycle_online_total {m['online_total']}",
        "# HELP terramind_cycle_online_failed Failed online research jobs in the latest cycle.",
        "# TYPE terramind_cycle_online_failed gauge",
        f"terramind_cycle_online_failed {m['online_failed']}",
        "# HELP terramind_cycle_catalogue_count Archived unique DOI candidates in the latest cycle.",
        "# TYPE terramind_cycle_catalogue_count gauge",
        f"terramind_cycle_catalogue_count {m['catalogue_count']}",
        "# HELP terramind_biology_jobs_total Observational biology jobs by state.",
        "# TYPE terramind_biology_jobs_total gauge",
    ]
    for state in ("PENDING", "ACQUIRED", "COMPLETE", "FAILED"):
        lines.append(
            f'terramind_biology_jobs_total{{state="{state}"}} {m["biology_states"].get(state, 0)}'
        )
    lines.extend(
        [
            "# HELP terramind_empirical_jobs_total Live empirical observation streams by state.",
            "# TYPE terramind_empirical_jobs_total gauge",
        ]
    )
    for state in ("PENDING", "ACQUIRED", "COMPLETE", "FAILED"):
        lines.append(
            f'terramind_empirical_jobs_total{{state="{state}"}} {m["empirical_states"].get(state, 0)}'
        )
    return "\n".join(lines) + "\n"


def build(vault) -> dict:
    """Assemble a structured Discovery Dossier from the local Vault (offline)."""
    st = service.status(vault)
    run = st.get("run")
    dossier: dict = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "vault": str(vault.root),
        "vault_bytes": vault_bytes(vault.root),
        "service": st.get("service", "NOT_STARTED"),
        "run": None,
        "verdict_totals": {},
        "worlds_with_refutations_or_proofs": [],
        "live_empirical": [],
        "biology": [],
        "online_catalogue": {
            "unique_dois": 0,
            "provider_ok": {},
            "provider_failed": {},
            "sample_dois": [],
        },
        "scientific_notice": (
            "Exploratory candidates, simulation verdicts, and metadata leads require "
            "independent scientific validation. No novel discovery or operational alert is claimed."
        ),
    }

    if run:
        duration = (run["finished"] - run["began"]) if run.get("finished") else None
        dossier["run"] = {
            "id": run["id"],
            "plan": run["plan"],
            "outcome": run["outcome"] or "IN_PROGRESS",
            "duration_seconds": round(duration, 1) if duration is not None else None,
            "local_done": run["local_done"],
            "local_total": run["local_total"],
            "online_done": run["online_done"],
            "online_total": run["online_total"],
            "online_failed": run["online_failed"],
            "catalogue_count": run["catalogue_count"],
        }
        try:
            cs = cycle.status(vault, run["plan"])
            verdicts = Counter()
            notable = []
            for job in cs["portfolio"].get("jobs", []):
                vc = job.get("verdict_counts", {})
                for k, n in vc.items():
                    verdicts[k] += n
                if any(k != "SIMULATION_SUPPORTED" for k in vc):
                    notable.append({"model": job["model"], "lane": job["lane"], "verdicts": vc})
            dossier["verdict_totals"] = dict(sorted(verdicts.items()))
            dossier["worlds_with_refutations_or_proofs"] = notable

            prov_ok = Counter()
            prov_err = Counter()
            for j in cs["online"].get("jobs", []):
                if j.get("state") == "FAILED" or j.get("error"):
                    prov_err[f"{j.get('provider')}:{j.get('error')}"] += 1
                elif j.get("state") == "COMPLETED" or j.get("outcome") == "COMPLETED":
                    prov_ok[j.get("provider")] += 1
            cat = cs.get("candidate_catalogue") or []
            samples = []
            for item in cat[:10]:
                src = (item.get("sources") or [{}])[0]
                samples.append(
                    {
                        "doi": item.get("doi"),
                        "domain": src.get("domain"),
                        "title": src.get("title"),
                        "year": src.get("year"),
                    }
                )
            dossier["online_catalogue"] = {
                "unique_dois": len(cat),
                "provider_ok": dict(sorted(prov_ok.items())),
                "provider_failed": dict(sorted(prov_err.items())),
                "sample_dois": samples,
            }
        except Exception:
            pass

    dossier["eagle_followups"] = []
    for job in st.get("eagle_followups") or []:
        entry = {
            "plan": job["plan"],
            "bounds": [job["start_tick"], job["stop_tick"]],
            "state": job["state"],
            "result": job["result"],
        }
        if job.get("result"):
            from .eagle_followup import results

            try:
                entry["outcome"] = results(vault, job["result"])["result"]["status"]
            except (ValueError, OSError, KeyError):
                entry["outcome"] = "EVIDENCE_REPLAY_FAILED"
        dossier["eagle_followups"].append(entry)

    for job in st.get("empirical") or []:
        entry = {
            "stream": job["name"],
            "state": job["state"],
            "attempts": job["attempts"],
            "error": job["error"],
            "dataset": job["dataset"],
            "report": job["report"],
        }
        if job.get("report"):
            try:
                from . import live_empirical

                live_empirical.replay(vault, job["report"])
                rep = vault.manifest(job["report"])
                if rep["dataset"] != job["dataset"] or rep["stream"] != job["name"]:
                    raise ValueError("Empirical receipt provenance mismatch")
                entry["outcome"] = rep.get("outcome")
                entry["summary"] = rep.get("summary")
                entry["analysis"] = {
                    k: rep["analysis"].get(k)
                    for k in (
                        "evaluated",
                        "anomaly_count",
                        "holdout_points",
                        "rolling_median_mae",
                        "persistence_mae",
                        "challenger_winner",
                    )
                }
                entry["top_anomalies"] = rep["analysis"].get("anomaly_candidates", [])[:5]
            except (ValueError, OSError, KeyError):
                entry["outcome"] = "EVIDENCE_REPLAY_FAILED"
        if job.get("eagle_eye"):
            from .eagle_eye import results

            try:
                eye = results(vault, job["eagle_eye"])
                entry["eagle_eye"] = {
                    "report": job["eagle_eye"],
                    "coverage": eye["coverage"],
                    "screen_status": [item["status"] for item in eye["weak_signal"]],
                    "candidate_count": sum(
                        bool(row.get("candidate"))
                        for item in eye["weak_signal"]
                        for row in item["holdout"]
                    ),
                    "interpretation": eye["interpretation"],
                }
            except (ValueError, OSError, KeyError):
                entry["eagle_eye"] = {"report": job["eagle_eye"], "error": "Replay failed"}
        dossier["live_empirical"].append(entry)

    for job in st.get("biology") or []:
        entry = {
            "name": job["name"],
            "state": job["state"],
            "attempts": job["attempts"],
            "error": job["error"],
            "dataset": job["dataset"],
            "report": job["report"],
        }
        if job.get("report"):
            try:
                rep = vault.manifest(job["report"])
                entry["outcome"] = rep.get("outcome")
                entry["target"] = rep.get("target")
                entry["selected"] = rep.get("selected")
                entry["baseline_mae"] = rep.get("baseline_mae")
                entry["holdout_mae"] = rep.get("holdout_mae")
            except Exception:
                pass
        dossier["biology"].append(entry)

    return dossier


def render_markdown(d: dict) -> str:
    """Render a Discovery Dossier dictionary into a human-readable Markdown report."""
    lines = [
        "# TerraMind Discovery Dossier",
        "",
        f"- **Generated (UTC):** `{d['generated_at']}`",
        f"- **Service State:** `{d['service']}`",
        f"- **Vault Size:** `{d['vault_bytes']:,}` bytes",
    ]
    run = d.get("run")
    if run:
        dur = f" ({run['duration_seconds']}s)" if run["duration_seconds"] is not None else ""
        lines.extend(
            [
                f"- **Cycle:** #{run['id']} — `{run['outcome']}`{dur}",
                f"- **Plan Hash:** `{run['plan']}`",
                f"- **Progress:** Local `{run['local_done']}/{run['local_total']}` | "
                f"Online `{run['online_done']}/{run['online_total']}` (`{run['online_failed']}` failed, "
                f"`{run['catalogue_count']}` DOIs)",
            ]
        )
    lines.append("")

    if d["live_empirical"]:
        lines.extend(["## Live Real-World Empirical Streams", ""])
        for item in d["live_empirical"]:
            lines.append(f"### `{item['stream']}` — `{item['state']}`")
            if item.get("error"):
                lines.append(f"- **Error:** `{item['error']}` (attempts: {item['attempts']})")
            if item.get("outcome"):
                lines.append(f"- **Outcome:** `{item['outcome']}`")
            if item.get("summary"):
                parts = [f"{k}={v}" for k, v in item["summary"].items()]
                lines.append(f"- **Summary:** {', '.join(parts)}")
            if item.get("analysis"):
                a = item["analysis"]
                lines.append(
                    f"- **Challenger & Anomaly Screen:** evaluated=`{a['evaluated']}`, "
                    f"anomalies=`{a['anomaly_count']}`, holdout=`{a['holdout_points']}`, "
                    f"rolling_median_mae=`{a['rolling_median_mae']}`, "
                    f"persistence_mae=`{a['persistence_mae']}`, winner=`{a['challenger_winner']}`"
                )
            if item.get("eagle_eye"):
                eye = item["eagle_eye"]
                if eye.get("error"):
                    lines.append("- **EAGLE EYE:** evidence replay failed.")
                else:
                    lines.append(
                        f"- **EAGLE EYE:** {eye['candidate_count']} exploratory candidates; "
                        f"screen status: {', '.join(eye['screen_status'])}. "
                        f"Report: `{eye['report']}`. Not a confirmed discovery."
                    )
            for cand in item.get("top_anomalies") or []:
                lines.append(
                    f"  - Candidate `{cand['label']}`: value=`{cand['value']}`, "
                    f"median=`{cand['baseline_median']}`, robust_z=`{cand['robust_z']}`"
                )
            lines.append("")

    if d.get("eagle_followups"):
        lines.extend(["## EAGLE EYE later-observation challenges", ""])
        for job in d["eagle_followups"]:
            lines.append(
                f"- Plan `{job['plan']}`: {job['state']}; "
                f"outcome: {job.get('outcome', 'awaiting fixed interval')}."
            )
        lines.append("")

    if d["biology"]:
        lines.extend(["## Observational Biology Labs", ""])
        for b in d["biology"]:
            line = f"- **`{b['name']}`** (`{b['state']}`)"
            if b.get("selected"):
                line += (
                    f": outcome=`{b['outcome']}`, target=`{b['target']}`, "
                    f"selected=`{b['selected']}`, baseline_mae=`{b['baseline_mae']}`, "
                    f"holdout_mae=`{b['holdout_mae']}`"
                )
            elif b.get("error"):
                line += f": error=`{b['error']}`"
            lines.append(line)
        lines.append("")

    if d["verdict_totals"]:
        lines.extend(["## Local Worlds Verdicts", ""])
        for k, v in d["verdict_totals"].items():
            lines.append(f"- **`{k}`:** {v}")
        lines.append("")

    cat = d["online_catalogue"]
    if cat["unique_dois"] or cat["provider_ok"] or cat["provider_failed"]:
        lines.extend(
            [
                "## Public Literature & Dataset Catalogue",
                "",
                f"- **Unique DOIs Archived:** {cat['unique_dois']}",
                f"- **Succeeded by Provider:** `{cat['provider_ok']}`",
                f"- **Failed by Provider:** `{cat['provider_failed']}`",
                "",
            ]
        )
        for s in cat["sample_dois"][:5]:
            lines.append(f"- `{s['doi']}` ({s.get('domain')}, {s.get('year')}): {s.get('title')}")
        lines.append("")

    lines.extend(
        [
            "---",
            f"> **Scientific Scope:** {d['scientific_notice']}",
            "",
        ]
    )
    return "\n".join(lines)
