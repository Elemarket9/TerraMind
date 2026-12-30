# Automatic virtual-lab verification

Persistent DREAM already uses its registered virtual worlds as executable
scientific tests. This phase makes that obligation explicit and durable: every
distinct assessed DREAM, frontier, contrast, imported or revision candidate must
receive a content-addressed lab-test receipt before its discovery transaction
commits. CHALLENGER reruns the registered validator on the immutable original
world and requires identical checks, metrics, trace and verdict. A failed
replay cannot commit a discovery or a "tested" receipt; the affected lane is
held while other labs continue. Duplicate semantic candidates are not counted
again. Accepted formal claims, model-relative support, contradiction,
inconclusive outcomes and evolution-gate rejections remain separate.

This is a deterministic independent replay of the registered computation, not
a second physical experiment or an independent research group's validation.
Some backend validators contain independent numerical or exact checks; no new
empirical strength is inferred merely from reproducing the run. A rejected
tautological repair stays rejected even if its mathematical report is formally
true.

## Operation

The default DREAM worker automatically backfills two older missing receipts
per model turn and tests every new distinct candidate before publication.
Older databases migrate in place without deleting candidates or their evidence.
For larger existing portfolios, process up to 32 historical records per lab:

```sh
terramind-dream --vault ./dream-vault --lab-backfill --backfill-per-lab 8
terramind-dream --vault ./dream-vault --lab-report
terramind-dream --vault ./dream-vault --lab-report --knowledge-vault ./knowledge-vault --reference-vault ./reference-vault
terramind-dream --vault ./dream-vault --lab-report --verify
```

The report counts independently executed receipts and pending historical
assessments, confirms linkage to original content, and preserves outcomes.
`--verify` recomputes all tested records; it can be expensive for a large
portfolio. `--lab-backfill` is explicit, bounded and can resume if another
process owns a shard. Faults don't trigger retries that weaken validation.

The reference discovery worker now covers all 24 registered knowledge
competencies. Every registered virtual model maps to a reference topic.
Passing the knowledge and reference vaults to the lab report links checked
source references and publication receipt addresses to the matching research
topic. These are **context only**: they do not establish claim-specific
evidence. A virtual candidate remains unbound to actual measurements unless
a domain-specific empirical experiment establishes that link. In particular,
abstract biological models cannot certify cancer or HIV therapies, and the
existence of a publication is not a laboratory result.

This gate applies to the 25 typed persistent DREAM model laboratories.
Unregistered hypotheses and speculative proposals from other generators are
not automatically approved or run as unrestricted experiments. Only registered
validators execute; no network, remote code, interventions or clinical claims
are permitted in the virtual lab gate. The source and reference workers remain
independent.
