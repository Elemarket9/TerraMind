# Virtual-to-Real — first executable handoff and feedback engine

This implements the initial controlled record workflow from the
[Virtual-to-Real dossier contract](VIRTUAL_TO_REAL.md), not a laboratory
automation system. A supported simulation can produce a model-only candidate
with source and world hashes, target, units, frozen model output, numerical
margin when quantified, explicit applicability, unknown risk and non-deployment
warning. Unsupported or contradicted simulations cannot be handed off as
supported candidates.

## Local trust and signed human records

The local operator may explicitly pin a trust policy with three distinct
Ed25519 public-key roles: reviewer, observer and evidence reviewer.
Keys cannot occupy multiple roles. The evidence reviewer must be assigned a
different organization from the observer. Organization and identity assignments
are operator attestations, **not** proof of institutional identity or legal
permission. No actual human authority is inferred by key generation. A
reviewer must already be qualified and authorized outside TerraMind.

The immutable dossier can be unbound (REVIEW_PENDING, no approval possible),
or linked to the specific pinned policy. The local index will not enroll an
untrusted policy. Role-separated, signed events form an immutable predecessor
chain:

- REVIEW approves a specific benign controlled oscillator/model-analogue test
  context, preregistered acceptance interval, uncertainty limit, observer,
  purpose (CALIBRATION or VALIDATION), external protocol digest and bounded
  expiry, or records rejection/withholding. No protocol execution is generated.
- MEASURE only accepts a human-attested unverified numerical measurement under
  the approved observer, unit, scope and approval window, plus an authorized
  external evidence digest and deviations. The measurement is not deemed true
  by its signature.
- ATTEST requires the distinct pinned evidence reviewer to attest suitability
  for the originally approved purpose, reject it, or mark it inconclusive.
  Excess uncertainty or deviations cannot be accepted automatically.
- REVOKE by the responsible reviewer closes further feedback under the
  approval. Expired approvals are explicitly shown in local status; a
  historically measured observation must have occurred inside the approval
  window. Local trust can also be withdrawn.

A SQLite current-head index uses an immediate transaction to reject stale or
competing events and make appending the same current event idempotent. Imported
or signed evidence does not modify this index automatically. Signatures,
scope, full chain, exact hashes and source report replay are checked. Local
record times are not a trusted external timestamp service.

## Feedback, not deployment

After approved independent human evidence review, the engine compares the
immutable modeled prediction with the attested value and uncertainty,
records the residual and the outcome relative to the registered acceptance
interval. If the purpose is CALIBRATION and a benign oscillator period was
reviewed, it proposes a new effective stiffness under its explicitly assumed
fixed mass. It leaves the prior world and prediction untouched. It cannot
declare the model physically valid based on this fitted value, nor tune from
a validation-only record. A simple Earth energy balance's terminal anomaly
does not identify all its parameters; therefore feedback is retained without
an automatic Earth parameter update. No averaged, substituted or fabricated
measurement is used.

Actual field/clinical testing, external identity verification, independent
lab replication and general empirical validation/promotion are not
implemented. Reviewer-attested records are limited scoped evidence; further
independent verification is required. Historical feedback after revocation
remains reproducible evidence, but the local ledger forbids creating new
feedback under the revoked/untrusted approval.

Human approvals, measurement attestations, trust policy and feedback are local
private records by default. Peer export/import explicitly refuses those
schemas and their dependencies. Only a policy-unbound, original model-only
dossier can be exchanged automatically in this version. A specifically
authorized signed event JSON can be imported through the local CLI; an
operator must already possess the pinned policy and registered dossier.
No raw private lab materials, human specimens, personal identifiers or
protocol contents are copied into the Vault; external approved record digests
bind the evidence without publishing it. A reviewed disclosure and replication
workflow is a separate future milestone.

## CLI

```sh
# Create an unbound research candidate; no human approval inferred
python -m terramind --vault ./vault transfer-dossier SUPPORTED_REPORT_SHA

# After human review of the actual institutions and key ownership:
python -m terramind --vault ./vault transfer-policy public-role-policy.json --acknowledge-local-trust
python -m terramind --vault ./vault transfer-dossier SUPPORTED_REPORT_SHA --policy POLICY_SHA --prior ORIGINAL_DOSSIER_SHA
python -m terramind --vault ./vault transfer-status DOSSIER_SHA

# These are record-management operations, NOT lab instructions.
# Payloads are completed by authorized humans and signed by the corresponding role.
python -m terramind --vault ./vault transfer-event DOSSIER_SHA REVIEW reviewer-record.json --key REVIEWER_PRIVATE_KEY
python -m terramind --vault ./vault transfer-event DOSSIER_SHA MEASURE observer-record.json --key OBSERVER_PRIVATE_KEY
python -m terramind --vault ./vault transfer-event DOSSIER_SHA ATTEST reviewer-evidence-record.json --key INDEPENDENT_REVIEWER_PRIVATE_KEY
python -m terramind --vault ./vault transfer-feedback DOSSIER_SHA
python -m terramind --vault ./vault transfer-replay FEEDBACK_SHA
```

The reviewed role policy file holds a JSON list of public key entries
(node_id, public_key, role, organization), not private keys.
The observer/reviewer payloads must contain the pinned fields defined in
`terramind/transfer.py`. Use `transfer-untrust` or a signed REVOKE event
to stop local authorization. Field testing and any real experiment require
external human authority; these commands only record assertions and compare
evidence.

## Executed result — 2026-12-29

The actual candidate dossier
`670871f98e72796c477a61f04912d765d5d9de3a343d7f09ed2ba9d6274991ca`
comes from the earlier supported oscillator model report
`65daa6a5799bdac273789b7159f2f9b013939d6d04fc95f99232a2026dd5e946`.
Its modeled period is 3.141592653589793 s; no real-world period uncertainty
is claimed. It has no trusted policy or human sign-off, no actual measurement,
and status REVIEW_PENDING. A signed 5-entry, 731,136-byte model-only evidence
bundle was imported into a fresh isolated recipient and independently replayed.

Controlled software tests cover signed transitions, rejection of untrusted
policies/roles or forged/stale events, uncertainty gating, withdrawal, private
share blocking and calibration versus validation-only feedback. These use
synthetic fixtures **solely to verify software logic**, not a fake physical
experiment. No real human approval or real experiment was executed.
