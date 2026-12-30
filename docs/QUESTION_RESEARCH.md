# Question-driven evidence acquisition (phase 1)

BARSACK can now freeze a short unfamiliar public question, separate candidate
phrases, search independent approved providers, and archive original provider
responses. This is a **reference acquisition and candidate identity workflow**,
not a discovery verdict or a clinical decision engine.

## Run

Use the normal network-enabled CLI on Linux/POSIX or WSL:

```sh
PLAN=$(terramind --vault ./question-evidence question-plan "What is Welwitschia mirabillis?")
terramind --vault ./question-evidence question-run "$PLAN"
terramind --vault ./question-evidence question-status "$PLAN"
# Re-run the same plan after the reported retry_not_before_unix, if pending:
terramind --vault ./question-evidence question-run "$PLAN"
# Retrieve an individual completed receipt address from a job in the report:
terramind --vault ./question-evidence question-replay RECEIPT_SHA256
```

A plan is an immutable SHA-256-addressed object. The local SQLite checkpoint
points to completed source receipts; receipts are reproducible from the immutable
raw source bytes and acquisition manifests, including source, provider, timestamp,
content digest and response type. Concurrent network acquisition is bounded to
one request in flight per provider, with separate cooldowns and a maximum of three
attempts per job; a throttled provider does not stop other providers. Each invocation
can have pending jobs; call `question-run` again with the same plan to resume.
A `COMPLETE` job may have an explicit `NO_MATCH` outcome, distinct from a source failure.
No-match is scoped to that provider and query, never evidence that an entity does not exist.

## Sources and limits

- Crossref: title/DOI bibliographic metadata only; no implied access to full text.
- GBIF: taxonomic backbone records, source match class and confidence, retaining
  fuzzy suggestions as candidates, not confirmed identities.
- openFDA Drugs@FDA: US-approved medicine application and product names. An
  archived, validated provider HTTP 404 `NOT_FOUND` is a no-match, not a successful
  identification. This is not a global medicine register.
- MedlinePlus: NLM public health topic records; these are public health references,
  not evidence of clinical efficacy or proof of a therapeutic relationship.

Queries use conservative grammatical phrase boundaries, not a general language
model or robust entity linker. Exact source matches are still candidates, multiple
identities remain ambiguous, and related records do not establish a fact or
scientific relationship. The raw responses are retained for replay; source terms
must be reviewed before redistribution. Only fixed public API endpoints are used;
discovered URLs are inert. **Use only public scientific topics**: candidate phrases
are transmitted to providers. Do not include personal data, secrets or private
medical histories. The network workflow is not enabled in `terramind-private`.

No treatment advice, dosage, efficacy claim, disease conclusion, validated
hypothesis or new scientific discovery is generated. The phase does not yet
retrieve papers' full text or measured datasets for arbitrary questions, perform
relationship testing, or drive DREAM/CHALLENGER.

## Live acceptance evidence

Run during development on 30 December 2026 using the actual providers:

- “What is Welwitschia mirabillis?”: all four sources completed. GBIF returned
  taxon 5275521, *Welwitschia mirabilis*, match type FUZZY, confidence 96.
  Crossref returned a corresponding DOI (10.1079/cabicompendium.56741) alongside
  unrelated metadata. BARSACK retained the candidate without confirming identity.
  GBIF receipt: `63b71b22cd4481d1a340a55d3072ea7b474f84740bb6d5db74a7dce0d5059a2e`.
- “Can lufart cure malaria?”: all eight jobs across two candidate phrases
  completed. Four sources returned no match for “lufart”; MedlinePlus returned
  one exact topic match for “malaria”. BARSACK reported insufficient relationship
  evidence, not a treatment conclusion, and correctly did not conclude that the
  unresolved name does not exist.
  MedlinePlus receipt: `a2c9fcfbe41267f4fceb1522ecac787752f7118dbf362d41000bac7b562a2974`.

These receipt addresses refer to the local live test Vault and do not ship
with this repository. Use the live commands above to create and replay your own
receipts. The deterministic unit tests check software behavior; they do not
replace live retrieval, or demonstrate scientific discovery capabilities.
