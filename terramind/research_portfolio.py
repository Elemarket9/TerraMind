"""Freeze, advance and independently replay multi-domain DREAM portfolios.

Each laboratory keeps its own evidence scope. A portfolio is an index of
campaigns, not a new scientific verdict or a confidence aggregator.
"""

from __future__ import annotations

from datetime import datetime, timezone

from .invention import address, exact_int, keys, refs, require, timestamp
from . import worlds

PLAN = "terramind.world-portfolio-plan.v1"
PROGRESS = "terramind.world-portfolio-progress.v1"
SCHEMAS = (PLAN, PROGRESS)
MAX_CAMPAIGNS = 32


def _selections(models, seeds):
    require(
        isinstance(models, list)
        and 1 <= len(models) <= MAX_CAMPAIGNS
        and all(isinstance(m, str) and m in worlds.registry() for m in models)
        and models == sorted(set(models)),
        "Invalid portfolio model selection",
    )
    require(
        isinstance(seeds, list)
        and 1 <= len(seeds) <= MAX_CAMPAIGNS
        and all(exact_int(seed, 0, 2**63 - 1) for seed in seeds)
        and seeds == sorted(set(seeds))
        and len(models) * len(seeds) <= MAX_CAMPAIGNS,
        "Invalid portfolio seed selection or campaign budget",
    )


def validate(value):
    kind = value.get("schema")
    if kind == PLAN:
        require(
            keys(value, "schema created_at models seeds campaigns")
            and timestamp(value["created_at"]),
            "Invalid portfolio plan",
        )
        _selections(value["models"], value["seeds"])
        require(
            refs(value["campaigns"], MAX_CAMPAIGNS)
            and len(value["campaigns"]) == len(value["models"]) * len(value["seeds"]),
            "Portfolio campaign denominator mismatch",
        )
    elif kind == PROGRESS:
        require(
            keys(value, "schema plan summaries")
            and address(value["plan"])
            and refs(value["summaries"], MAX_CAMPAIGNS)
            and value["summaries"],
            "Invalid portfolio checkpoint",
        )
    else:
        raise ValueError("Unknown portfolio schema")


def manifest_refs(value):
    return value["campaigns"] if value["schema"] == PLAN else [value["plan"], *value["summaries"]]


def _verified(vault, ref, schema):
    # Check the schema before traversing references to limit recursion.
    require(vault.manifest(ref)["schema"] == schema, "Portfolio reference schema mismatch")
    return vault.verify(ref)


def verify_links(vault, value):
    if value["schema"] == PLAN:
        expected = [(model, seed) for seed in value["seeds"] for model in value["models"]]
        for ref, (model, seed) in zip(value["campaigns"], expected):
            campaign = _verified(vault, ref, worlds.CAMPAIGN)
            require(
                campaign["model"] == model
                and campaign["seed"] == seed
                and campaign["created_at"] == value["created_at"],
                "Portfolio campaign selection mismatch",
            )
    else:
        plan = _verified(vault, value["plan"], PLAN)
        require(
            len(value["summaries"]) <= len(plan["campaigns"]),
            "Portfolio checkpoint exceeds frozen denominator",
        )
        for ref, campaign in zip(value["summaries"], plan["campaigns"]):
            summary = _verified(vault, ref, worlds.SUMMARY)
            require(
                summary["campaign"] == campaign,
                "Portfolio summary does not match frozen campaign order",
            )


def freeze(vault, models=None, seeds=None, created_at=None):
    models = sorted(worlds.registry()) if models is None else models
    seeds = [0] if seeds is None else seeds
    # Validate types before sorting to avoid silently dropping duplicate jobs.
    require(
        isinstance(models, list)
        and all(isinstance(m, str) for m in models)
        and isinstance(seeds, list)
        and all(type(s) is int for s in seeds),
        "Invalid portfolio selection",
    )
    models, seeds = sorted(models), sorted(seeds)
    _selections(models, seeds)
    ts = created_at if created_at is not None else datetime.now(timezone.utc).isoformat()
    require(timestamp(ts), "Invalid portfolio time")
    campaigns = [worlds.generate(vault, model, seed, ts) for seed in seeds for model in models]
    value = {
        "schema": PLAN,
        "created_at": ts,
        "models": models,
        "seeds": seeds,
        "campaigns": campaigns,
    }
    validate(value)
    verify_links(vault, value)
    return vault.publish_manifest(value)


def _read(vault, root):
    m = vault.manifest(root)
    if m["schema"] == PLAN:
        return root, _verified(vault, root, PLAN), []
    progress = _verified(vault, root, PROGRESS)
    return progress["plan"], vault.manifest(progress["plan"]), list(progress["summaries"])


def advance(vault, root, limit=1):
    """Yield a durable immutable checkpoint after each finished campaign."""
    require(exact_int(limit, 1, MAX_CAMPAIGNS), "Invalid portfolio execution budget")
    plan_ref, plan, summaries = _read(vault, root)
    # Recompute previously supplied results before extending an imported
    # checkpoint. A structurally valid but fabricated result cannot be reused.
    for ref in summaries:
        worlds.replay(vault, ref)
    remaining = plan["campaigns"][len(summaries) :][:limit]
    if not remaining:
        yield root
        return
    for campaign in remaining:
        summaries.append(worlds.challenge(vault, campaign))
        value = {"schema": PROGRESS, "plan": plan_ref, "summaries": list(summaries)}
        validate(value)
        # Individual challenges were just computed and the earlier prefix
        # verified/replayed above. Full link validation is available on read.
        yield vault.publish_manifest(value)


def status(vault, root):
    plan_ref, plan, summaries = _read(vault, root)
    jobs = []
    for index, ref in enumerate(plan["campaigns"]):
        campaign = vault.manifest(ref)
        backend = worlds.model(campaign["model"])
        summary = summaries[index] if index < len(summaries) else None
        jobs.append(
            {
                "campaign": ref,
                "model": campaign["model"],
                "seed": campaign["seed"],
                "domain": backend.DOMAIN,
                "lane": backend.LANE,
                "scope": backend.SCOPE,
                "state": "RECORDED" if summary else "PENDING",
                "summary": summary,
                "verdict_counts": vault.manifest(summary)["counts"] if summary else None,
            }
        )
    return {
        "plan": plan_ref,
        "checkpoint": root,
        "completed": len(summaries),
        "planned": len(jobs),
        "complete": len(summaries) == len(jobs),
        "jobs": jobs,
        "verification": "Structural links checked; use research-replay to recompute results.",
        "scope": "Per-campaign evidence only; no aggregate scientific or empirical verdict.",
    }


def replay(vault, root):
    progress = _verified(vault, root, PROGRESS)
    for summary in progress["summaries"]:
        worlds.replay(vault, summary)
    return root
