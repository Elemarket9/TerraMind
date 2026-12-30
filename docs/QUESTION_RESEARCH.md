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

## Phase 2: planetary catalogue evidence

For an astronomy question with an explicit catalogue-style designation (such as
`TRAPPIST-1` or `Kepler-22 b`), or an astronomy cue plus a candidate name, new
question plans use schema v2 and add a fixed NASA Exoplanet Archive TAP request.
Version 1 plans and receipts remain replayable. The NASA adapter queries exact
case-insensitive planet names or host names in the literature-based `ps` table,
with `default_flag=1`, not arbitrary SQL or fuzzy astronomical identity. It
retrieves at most 64 planetary records; a 65th row signals overflow, which is
rejected rather than silently treated as a complete host catalogue.

```sh
PLAN=$(terramind --vault ./question-evidence question-plan "What is the orbital period pattern of TRAPPIST-1?")
terramind --vault ./question-evidence question-run "$PLAN"
terramind --vault ./question-evidence question-status "$PLAN"
```

Exact planet matches and exact host matches are distinct candidates. Seven planets
on the same exact host are not seven competing host identities. Each record
contains the planet and host names, a plain source-reference label, catalogue
orbital period (days), semi-major axis (AU), host-star mass (solar masses),
asymmetric uncertainties, and source limit flags. Unknown values remain null.
The original provider response, including the reference link, is archived and
replayed; links are inert. These are literature-catalogue parameter values, **not
independent raw observations**; some can be model-derived, including semi-major
axis. Do not use them as independent confirmation of Kepler's law or a new
discovery. The source adapter does not itself test a pattern or claim novelty.
Additional or unsupported name variants need more capable entity linkage.

Live run on 30 December 2026:

- “What is TRAPPIST-1?”: NASA returned all seven exact-host planet records;
  periods from Agol et al. 2021 range from 1.510826 to 18.772866 days, and
  reported period uncertainties are retained. All five source jobs completed.
  NASA receipt: `e0aa018f22d771a98981db8c4c11b50fddb68d8b6343aff52bbc31a747bffa95`.
- “What is the orbital period pattern of TRAPPIST-1?”: all nine source jobs
  completed and NASA returned seven exact-host planet records. The acquisition
  report explicitly did not claim a verified physical relationship.
  NASA receipt: `1f330ce045552f260123335f6feb459f2b1fac1f2abc289e52ab79304d2e0ccd`.

These receipt addresses refer to the development Vault, not bundled repository
fixtures. Run the commands locally to obtain and replay current provider data.

## Phase 3: context-preserving dataset discovery

Previously, a question such as a relationship between ocean temperature and
salinity was split into separate registry lookups. This can lose the relationship
being investigated. For neutral environmental and astronomical observation
questions in scope, new version 3 plans additionally:

- preserve the combined candidate terms in a literal, bounded Crossref
  bibliographic query (without duplicating an existing identical request);
- search DataCite for registered dataset DOI metadata requiring the combined
  terms in the title, using its fixed public API;
- distinguish complete title-context matches from partial-context leads;
- retain each returned record, original bytes, DOI, publication year, query,
  and receipt; reject invalid or duplicate rows and inconsistent result counts.

An unfamiliar entity or relationship is not declared impossible merely because
a provider returns no match. The new lane is observational and metadata-only:
no clinical or operational experimentation, external deposit URL traversal,
or automatic download of unknown data. Dataset DOI records and titles may
refer to different versions of the same study, so their count is not a count
of independent observations. No underlying measurement, causal claim, or
scientific conclusion is verified by this step. Existing v1/v2 plans and
receipts keep their original replay semantics.

```sh
PLAN=$(terramind --vault ./question-evidence question-plan "How does precipitation affect soil moisture?")
terramind --vault ./question-evidence question-investigate "$PLAN" --follow
terramind --vault ./question-evidence question-status "$PLAN"
```

The frozen investigation reports `dataset_state`, `dataset_leads` and
`contextual_literature_leads`. These distinguish an absent archived response,
failed source validation, a provider's no-match result, and unverified metadata
leads. A claim-specific, measurement-bound method still has to be registered
and independently challenged before any discovery can be claimed. Reference
for the DataCite query contract:
<https://support.datacite.org/docs/queries>.

Final implementation checks on 30 December 2026:

- "Compare sea level and coastal flooding": all ten source jobs completed;
  five DataCite DOI records matched all title terms (including compound
  sea-level), but all five shared one title. Five contextual Crossref records
  also returned. Investigation report:
  `7d8eeb6c0bf96ce171d932cf29205a909a99ef5150e3e111e5fbb08ae4c04196`.
- "How does ocean temperature affect marine heatwaves?": nine of ten source
  jobs completed; DataCite transport failed after retries and no response was
  archived. Other sources finished; the report explicitly retained this
  evidence gap. Investigation report:
  `3e6ebc4426b4d9df2069eac946db457f71800b4f34611426e29f53757e2b1f74`.
- Re-indexing original source bytes from an earlier development run on
  "How does precipitation affect soil moisture?" with the final code produced
  five complete title-context matches across three distinct titles and five
  contextual Crossref records. Report:
  `10846780d904d22890bfd119024b1a00381cbf96dff963f15096fadf21fd4aca`.

Separate offline CLI commands reproduced these reports. These are acquisition
results, not validated underlying datasets or new scientific findings.

## Phase 4: human symptom-association evidence

For two supported, neutral symptom concepts asked as a relationship question
(for example, "why constipation can cause headache"), version 4 question
plans additionally search PubMed's human observational-study title index and
Europe PMC's title-matched MED bibliography. The search pair is derived from
the question, not a table of stored answers. Unsupported concepts and therapy
questions do not activate this observational-only method. Earlier plan and
receipt versions retain their original replay contracts.

Both native HTTP responses are retained. Their filters, echoed query, counts,
identity and result bounds must validate. The report cross-checks PMID
identity, verifies human indexing and study-design metadata, excludes comments,
case reports, reviews and intervention-trial publication types, and keeps
unindexed/ambiguous records visible. Numeric observations mentioned in abstracts
are indexed as **unbound fragments** with the original text digest, not assigned
to a population, endpoint or direction without review. Multiple indexed
records about the same PMID do not constitute independent replication. No
abstract text or actionable treatment recommendations are returned in the
report; the original evidence remains local in the Vault for rights review.

Run using the usual question investigation CLI:

```sh
PLAN=$(terramind --vault ./clinical-question question-plan "why constipation can cause headache")
terramind --vault ./clinical-question question-investigate "$PLAN" --follow
terramind --vault ./clinical-question question-investigation-replay REPORT_SHA256
```

The `clinical_assessment` records source states, candidate PMIDs, evidence
eligibility, reported numeric fragments, design limitations and competing
causal explanations. It does not infer causation from title co-occurrence,
pool heterogeneous outcomes, perform virtual clinical trials, or diagnose a
person. The causal verdict remains `NOT_ESTABLISHED`; a study's design,
comparators, temporality, confounding and original measurements need independent
review. This is a study discovery/triage route, not a registered proof of
biological mechanism. On a failed provider response, other sources still
complete, and failed or absent index evidence is distinguished from no match.

Provider query contracts:
[NCBI E-utilities](https://www.ncbi.nlm.nih.gov/books/NBK25500/) and
[Europe PMC web services](https://europepmc.org/RestfulWebService).

Live verification on 30 December 2026:

- "why constipation can cause headache": ten source jobs completed. PubMed
  returned two human observational index leads; Europe PMC returned five
  title matches. Two were locally classified as direct human observational
  leads and both matched the same PubMed identities: PMID 30970128
  (prospective indexing) and PMID 25417610 (cross-sectional/case-control
  indexing). Two case-report/comment records were excluded and one record
  lacking explicit human/design indexing remained unverified. The program
  extracted unbound numeric fragments from the second eligible abstract,
  without assigning clinical endpoints or inventing an estimate.
  Report: `4b83f42d4629e79d3825418797ee5cbc4bff77875cb2058239a13a8cd23bff31`.
- "Compare insomnia and fatigue": ten source jobs completed. Three Europe
  PMC title matches had human observational indexing; none matched the bounded
  PubMed result set, so there is no false cross-source corroboration. Report:
  `8eeb7389891f22d3e2eef6d266f75a34c54668000a4fb200c66a2226e0482abe`.

Both reports reproduced exactly from archived bytes in an independent offline
CLI invocation. Neither report establishes any causal or clinical conclusion.
