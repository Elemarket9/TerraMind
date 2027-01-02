# Gemini-powered TerraMind Research Studio

The hackathon addition is an **optional research planning interface**, not a
replacement for TerraMind or a claim of universal scientific reasoning.
It preserves the pre-hackathon engine (main commit `5d53482527cab42094cfaafb868d4fd618376427`) and exposes the previously implemented weather and reference workflows to natural-language planning. The optional Gemini adapter, proposal/receipt binding, independent verdict handoff, browser studio and integration tests are new for this submission. Eligibility of pre-existing projects is determined by the organizer.

## Run the real local prototype

Obtain an API key in [Google AI Studio](https://aistudio.google.com/apikey).
Configure the secret in your local environment, not in source code, a browser
form, screenshots, a Git commit, or research evidence. The default model is
Gemini Hydrogen (`gemini-4-hydrogen`); `TERRAMIND_GEMINI_MODEL` overrides it.
The model's free-tier availability and quotas depend on the account/region.
Only public environmental or astronomical questions are supported.

```sh
make -C harvester
# Set GEMINI_API_KEY securely in your terminal or deployment secret manager.
python -m terramind.gemini_web
# Open http://127.0.0.1:8787
```

The browser is served by the local Python process. No API key is transmitted
to the browser. The server binds to loopback only, requires same-origin
requests and a per-process request token, bounds input size, and serializes
research operations. It is not a public multi-tenant host or production web
deployment. Do not expose its port directly to the internet. A judged public
demo requires a separately configured, credential-protected deployment with
rate and cost limits and durable storage; a static Vercel site by itself does
not execute the native C++ Harvester.

Example (public historical weather; station identity verified by GHCN):
“Do rainy days also have more snowfall at USW00026451 between 2008 and
2024?” Gemini interprets the phrasing, proposes an explicit direction or
exploratory test, and returns a typed plan with exact station ID and years.
The operator reviews the frozen plan before the network acquisition.

```sh
python -m terramind.gemini_research --vault ./gemini-vault plan \
  "Do daytime highs and nighttime lows move together at USW00026451 from 2008 to 2024?" --public-question
python -m terramind.gemini_research --vault ./gemini-vault show PLAN_SHA256
python -m terramind.gemini_research --vault ./gemini-vault run PLAN_SHA256 --confirm-plan
python -m terramind.gemini_research --vault ./gemini-vault replay REPORT_SHA256
```

No credential is needed for offline show/replay. If a provider is unavailable,
the application reports the failure rather than inventing a response; original
TerraMind workflows remain available without Gemini. For a second question on
an existing native weather archive, `run --source-report NATIVE_REPORT_SHA256`
revalidates every prior source and explicitly marks the report reused.

## What each layer really does

- **Gemini:** one bounded structured inference using the documented
  GenerateContent REST API. It proposes a route, explicit measurement identifiers,
  direction and untested hypothesis. No tools, code execution, arbitrary URL
  fetching, automatic retries or credential storage.
- **BARSACK / Harvester:** the existing native NOAA retrieval or approved
  environmental and astronomical reference providers. Gemini cannot choose
  arbitrary URLs, commands or files. Unknown IDs, invented years, unsupported
  measures and ambiguous topology are rejected. Reference leads remain
  unverified bibliography/catalogue metadata, with receipts and coverage gaps.
- **Research screen:** the existing registered weather validator selects a
  lag from training only, uses frozen chronological calibration/holdout and
  time-shift controls. Reference investigations run only their registered native
  catalogue screen if supported. No model-generated algorithm is executed.
- **CHALLENGER / replay:** native verification recomputes the evidence and
  report; the Gemini-proposed direction is compared with the native outcome.
  A missing source, unscored holdout or failed gate does not become success.
  The model cannot assign any scientific verdict.
- **VAULT:** records a content-addressed frozen user question, response metadata
  and proposal, native plan, evidence, and replayable report. Request and response
  digests identify the local record; they are not a signed provider attestation.
  No API key or model thought trace is stored.

The weather association is measured from *changes in seasonal residuals*, not
a causal relationship or operational forecast. Chronological holdouts are
retrospective and are not independent sensor replication. Every result states
`scientific_discovery: NOT_ESTABLISHED`. Questions outside registered methods
require clarification or are reported unsupported. No claim of medical,
biological intervention, hazardous experiment or security testing is made.

The free Gemini service may use submitted content to improve its products;
only public questions should be transmitted. Explicit public-question consent
and separate plan confirmation are required. The private offline TerraMind CLI
is unchanged and does not automatically enable Gemini.

References: [official model catalogue](https://ai.google.dev/gemini-api/docs/models),
[GenerateContent REST](https://aistudio.google.com/api-reference/generate-content/generate-content),
[structured output](https://ai.google.dev/gemini-api/docs/structured-output),
[NOAA GHCN-Daily](https://www.ncei.noaa.gov/products/land-based-station/global-historical-climatology-network-daily).

## Test evidence versus live API

`python -m unittest discover -s tests -p test_gemini_research.py -v` verifies the
request contract using integration fixtures, refusal/invalid-response handling,
explicit station/date binding, independent native evidence gates, and
browser API request protection. Fixtures verify software behavior, not a live
provider response. A valid Gemini API key is needed for a genuine live
end-to-end demonstration. No synthetic fallback exists in the runtime.

## Review the independently replayed evidence with Gemini

After the native report is created, the optional fourth browser stage sends a
compact, replay-verified public evidence packet to Gemini. Gemini explains the
native verdict and highlights limitations; it must cite existing evidence IDs,
address the discovery status, and choose a bounded follow-up category. The UI
displays the exact source fact alongside each comment. Commentary is explicitly
advisory: binding each comment to an evidence ID does not prove its wording is
correct. It cannot modify the native report or execute a follow-up.

```sh
python -m terramind.gemini_review --vault ./gemini-vault review REPORT_SHA256 --public-evidence
python -m terramind.gemini_review --vault ./gemini-vault show REVIEW_SHA256
```

The second call is opt-in. It uses the same bounded transport and archives a
separate review receipt, evidence packet and report hash. The show operation
replays the native evidence and validates the stored review binding without
calling Gemini again; it does not independently reproduce model commentary.
A provider error leaves the native report intact. Only public observation
data are sent, and the UI never exposes the API key.
