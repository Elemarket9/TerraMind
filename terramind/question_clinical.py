"""Human observational study discovery for neutral symptom relationships.

Cross-index PubMed and Europe PMC records by PMID. Indexing and abstract
statistics are research leads only. No recommendation, diagnosis, biological
mechanism, synthesized therapeutic intervention or causal proof is produced.
"""

from __future__ import annotations

import json
import re
from decimal import Decimal, InvalidOperation
from urllib.parse import parse_qs, urlencode, urlsplit

from .health_question import plain
from .vault import IntegrityError, digest

PUBMED = "pubmed_symptom_index"
EUROPE = "europepmc_symptom_studies"
PROVIDERS = (PUBMED, EUROPE)
LIMIT = 10
# Neutral, non-operational clinical measurement concepts. This is a domain
# boundary, not a table of answers, paired relationships, therapies or effects.
SYMPTOMS = frozenset(
    """constipation|headache|migraine|nausea|dizziness|fatigue|heartburn|indigestion|
    abdominal pain|bloating|insomnia|sleep disturbance|back pain|joint pain|muscle pain|
    dry mouth|tinnitus|diarrhea|irritable bowel syndrome|menstrual pain|anxiety|stress|
    dehydration|hypertension|loss of appetite|pelvic pain|urinary urgency|itching|
    shortness of breath|palpitations|snoring|neck pain|leg cramps|dry eyes""".replace(
        "\n", ""
    ).split("|")
)
SYMPTOMS = frozenset(s.strip() for s in SYMPTOMS)
ALIASES = {
    "headaches": "headache",
    "migraines": "migraine",
    "diarrhoea": "diarrhea",
    "joint pains": "joint pain",
    "abdominal pains": "abdominal pain",
}
DESIGNS = {
    "cross-sectional studies": "CROSS_SECTIONAL",
    "case-control studies": "CASE_CONTROL",
    "cohort studies": "COHORT",
    "observational study": "OBSERVATIONAL",
    "retrospective studies": "RETROSPECTIVE",
    "prospective studies": "PROSPECTIVE",
    "longitudinal studies": "LONGITUDINAL",
}
EXCLUDE_TYPES = frozenset(
    {
        "comment",
        "letter",
        "editorial",
        "review",
        "systematic review",
        "meta-analysis",
        "case reports",
        "case-report",
        "retracted publication",
        "retraction of publication",
        "expression of concern",
        "randomized controlled trial",
        "clinical trial",
        "clinical trial, phase i",
        "clinical trial, phase ii",
        "clinical trial, phase iii",
        "clinical trial, phase iv",
    }
)
SCOPE = (
    "Human observational literature index and reported abstract-statistic leads only. "
    "The full study, variables, populations, confounding, temporality and effect ownership "
    "require review. Same PMID across databases is one study, not independent replication. "
    "No causation, treatment, diagnosis or clinical efficacy is established."
)


def clinical_pair(question, terms):
    if len(terms) != 2:
        return None
    words = question.casefold()
    # Relationship questions, not cure, dose, treatment or private details.
    if not re.search(
        r"\b(?:cause|causes|related|relationship|association|correlation|compare|affect|affects|why|between)\b",
        words,
    ):
        return None
    if re.search(
        r"\b(?:cure|cures|treat|treats|treatment|prevent|prevents|medicine|drug|dose|dosage)\b",
        words,
    ):
        return None
    normalized = [ALIASES.get(t, t) for t in terms]
    if len(set(normalized)) != 2 or any(t not in SYMPTOMS for t in normalized):
        return None
    return " | ".join(normalized)


def validate_pair(term):
    if not isinstance(term, str):
        raise ValueError("Invalid symptom pair")
    parts = term.split(" | ")
    if len(parts) != 2 or len(set(parts)) != 2 or any(t not in SYMPTOMS for t in parts):
        raise ValueError("Choose two distinct supported public symptom concepts")
    return parts


def request_spec(provider, term):
    terms = validate_pair(term)
    if provider == PUBMED:
        clauses = " AND ".join(f'"{t}"[Title]' for t in terms)
        query = clauses + (
            ' AND "Humans"[MeSH Terms] AND ("Cross-Sectional Studies"[MeSH Terms] OR '
            '"Cohort Studies"[MeSH Terms] OR "Case-Control Studies"[MeSH Terms] OR '
            '"Observational Study"[Publication Type])'
        )
        url = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi?" + urlencode(
            {
                "db": "pubmed",
                "term": query,
                "retmode": "json",
                "retmax": LIMIT,
                "sort": "relevance",
                "tool": "TerraMind",
            }
        )
        kind = "HUMAN_OBSERVATIONAL_STUDY_INDEX"
    elif provider == EUROPE:
        query = " AND ".join(f'TITLE:"{t}"' for t in terms) + " AND SRC:MED"
        url = "https://www.ebi.ac.uk/europepmc/webservices/rest/search?" + urlencode(
            {
                "query": query,
                "format": "json",
                "resultType": "core",
                "pageSize": LIMIT,
            }
        )
        kind = "SYMPTOM_STUDY_METADATA"
    else:
        raise ValueError("Unapproved clinical source")
    return {"provider": provider, "term": term, "url": url, "kind": kind}


def _json(body):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise IntegrityError("Duplicate clinical response field")
            result[key] = value
        return result

    def invalid_constant(_):
        raise IntegrityError("Nonfinite clinical source value")

    data = json.loads(body, object_pairs_hook=unique, parse_constant=invalid_constant)
    if not isinstance(data, dict):
        raise IntegrityError("Expected clinical source object")
    return data


def _pmid(value):
    if not isinstance(value, str) or not re.fullmatch(r"[1-9][0-9]{0,9}", value):
        raise IntegrityError("Invalid PMID")
    return value


def _n(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{1,10}", value):
        raise IntegrityError("Invalid PubMed result count")
    return int(value)


def _pubmed(data, spec):
    result = data.get("esearchresult")
    if not isinstance(result, dict) or result.get("errorlist") or result.get("warninglist"):
        raise IntegrityError("Failed or ambiguous PubMed index query")
    query = parse_qs(urlsplit(spec["url"]).query)["term"][0]
    if result.get("querytranslation") != query:
        raise IntegrityError("PubMed did not return the frozen title/design query")
    total, returned, offset = (_n(result.get(k)) for k in ("count", "retmax", "retstart"))
    ids = result.get("idlist")
    if (
        not isinstance(ids, list)
        or offset != 0
        or returned != len(ids)
        or returned != min(total, LIMIT)
        or len(ids) != len(set(map(_pmid, ids)))
    ):
        raise IntegrityError("PubMed index denominator or duplicate identity")
    return [
        {
            "identity": _pmid(pmid),
            "title": None,
            "names": [],
            "kind": spec["kind"],
            "match": "INDEX_LEAD",
            "source_total": total,
        }
        for pmid in ids
    ]


def _strings(values, label):
    if (
        not isinstance(values, list)
        or len(values) > 250
        or any(not isinstance(v, str) or not v.strip() or len(v) > 512 for v in values)
    ):
        raise IntegrityError(f"Invalid {label} list")
    return sorted(set(v.strip().casefold() for v in values))


def _has_term(text, term):
    # Lexical context only. Do not infer disease or symptom equivalence.
    aliases = [term] + [a for a, t in ALIASES.items() if t == term]
    return any(
        re.search(r"(?<![\w-])" + re.escape(a) + r"(?![\w-])", text.casefold()) for a in aliases
    )


def _number(value, maximum):
    try:
        d = Decimal(value)
    except InvalidOperation as exc:
        raise IntegrityError("Invalid abstract statistic") from exc
    if not d.is_finite() or d < 0 or d > maximum:
        return None
    return str(d)


def _estimates(abstract, terms):
    """Find directly co-mentioned numeric fragments; no endpoint assignment."""
    if not abstract:
        return []
    result = []
    for index, sentence in enumerate(re.split(r"(?<=[.!?])\s+", abstract)):
        if len(sentence) > 1800 or not all(_has_term(sentence, t) for t in terms):
            continue
        percentages = [
            v
            for x in re.findall(r"\b([0-9]{1,3}(?:\.[0-9]{1,4})?)\s*%", sentence)
            if (v := _number(x, 100)) is not None
        ]
        ratios = [
            v
            for x in re.findall(
                r"\b(?:odds ratio\s*(?:\(OR\))?|OR)\s*(?:[:=]\s*)?([0-9]{1,5}(?:\.[0-9]{1,6})?)",
                sentence,
                re.I,
            )
            if (v := _number(x, 10000)) is not None and Decimal(v) > 0
        ]
        if percentages or ratios:
            result.append(
                {
                    "sentence_index": index,
                    "fragment_sha256": digest(sentence.encode("utf-8")),
                    "percentages_in_source_order": percentages[:12],
                    "odds_ratios_in_source_order": ratios[:12],
                    "binding": "ENDPOINT_AND_COMPARATOR_REQUIRE_REVIEW",
                }
            )
        if len(result) == 8:
            break
    return result


def _europe(data, spec):
    request = data.get("request")
    query = parse_qs(urlsplit(spec["url"]).query)["query"][0]
    if (
        not isinstance(request, dict)
        or request.get("queryString") != query
        or request.get("resultType") != "core"
        or request.get("pageSize") != LIMIT
        or request.get("cursorMark") != "*"
    ):
        raise IntegrityError("Europe PMC did not return the frozen title query")
    total = data.get("hitCount")
    results = data.get("resultList")
    rows = results.get("result") if isinstance(results, dict) else None
    if (
        type(total) is not int
        or total < 0
        or not isinstance(rows, list)
        or len(rows) != min(total, LIMIT)
    ):
        raise IntegrityError("Europe PMC result denominator invalid")
    terms, output, seen = validate_pair(spec["term"]), [], set()
    for row in rows:
        if not isinstance(row, dict) or row.get("source") != "MED":
            raise IntegrityError("Unexpected clinical bibliography source")
        pmid = _pmid(row.get("pmid"))
        if row.get("id") != pmid or pmid in seen:
            raise IntegrityError("Duplicate or mismatched clinical study identity")
        seen.add(pmid)
        title_raw = row.get("title")
        if not isinstance(title_raw, str) or len(title_raw) > 4000:
            raise IntegrityError("Malformed clinical title")
        title = plain(title_raw, 512)
        if not title:
            raise IntegrityError("Missing clinical title")
        pubtypes = row.get("pubTypeList", {})
        types = (
            _strings(pubtypes.get("pubType", []), "publication type")
            if isinstance(pubtypes, dict)
            else None
        )
        mesh = row.get("meshHeadingList", {})
        headings = mesh.get("meshHeading", []) if isinstance(mesh, dict) else None
        if types is None or not isinstance(headings, list) or len(headings) > 250:
            raise IntegrityError("Malformed clinical indexing metadata")
        if any(not isinstance(h, dict) for h in headings):
            raise IntegrityError("Malformed clinical subject heading")
        descriptors = _strings([h.get("descriptorName") for h in headings], "MeSH descriptors")
        human = "humans" in descriptors
        excluded = sorted(set(types) & EXCLUDE_TYPES)
        designs = sorted({DESIGNS[v] for v in types + descriptors if v in DESIGNS})
        matches = [t for t in terms if _has_term(title, t)]
        abstract_raw = row.get("abstractText")
        if abstract_raw is None:
            abstract_raw = ""
        if not isinstance(abstract_raw, str) or len(abstract_raw) > 60000:
            raise IntegrityError("Invalid abstract text")
        abstract = plain(abstract_raw, 60000) if abstract_raw else ""
        if excluded:
            eligibility = "EXCLUDED_PUBLICATION_TYPE"
        elif len(matches) != 2 or not human:
            eligibility = "UNVERIFIED_DIRECT_HUMAN_RELEVANCE"
        elif not designs:
            eligibility = "HUMAN_TITLE_MATCH_DESIGN_UNVERIFIED"
        else:
            eligibility = "DIRECT_HUMAN_OBSERVATIONAL_LEAD"
        doi = row.get("doi") or None
        if doi is not None and (
            not isinstance(doi, str) or not re.fullmatch(r"10\.\d{4,9}/[^\s]{1,220}", doi)
        ):
            raise IntegrityError("Invalid clinical DOI")
        output.append(
            {
                "identity": pmid,
                "title": title,
                "names": [],
                "kind": spec["kind"],
                "match": "STUDY_LEAD",
                "eligibility": eligibility,
                "source_total": total,
                "doi": doi.lower() if doi else None,
                "human_indexed": human,
                "designs": designs,
                "excluded_types": excluded,
                "title_terms": matches,
                "abstract_available": bool(abstract),
                "abstract_sha256": digest(abstract.encode("utf-8")) if abstract else None,
                # For directly eligible observational papers only. Do not expose
                # abstract text or estimates from intervention/case-report leads.
                "reported_fragments": _estimates(abstract, terms)
                if eligibility == "DIRECT_HUMAN_OBSERVATIONAL_LEAD"
                else [],
            }
        )
    return output


def parse(spec, body):
    if spec != request_spec(spec["provider"], spec["term"]):
        raise IntegrityError("Unapproved clinical source request")
    data = _json(body)
    return _pubmed(data, spec) if spec["provider"] == PUBMED else _europe(data, spec)


def assess(evidence):
    """Separate corroborated index identity, study design, and clinical inference."""
    by_source = {}
    for ref, job, receipt in evidence:
        if job["provider"] in PROVIDERS:
            if job["provider"] in by_source:
                raise IntegrityError("Duplicate clinical source receipt")
            by_source[job["provider"]] = (ref, receipt)
    index = by_source.get(PUBMED)
    details = by_source.get(EUROPE)
    indexed = (
        set() if not index or index[1]["error"] else {r["identity"] for r in index[1]["records"]}
    )
    rows = [] if not details or details[1]["error"] else details[1]["records"]
    studies = [
        {
            **r,
            "pubmed_index_identity": "MATCHED_SAME_PMID"
            if r["identity"] in indexed
            else "UNKNOWN_INDEX_UNAVAILABLE"
            if not index or index[1]["error"]
            else "NOT_IN_BOUNDED_INDEX_RESPONSE",
            "design_limitations": [
                "FULL_PROTOCOL_AND_CONFOUNDERS_UNREVIEWED",
                "NO_PATIENT_LEVEL_DATA_OR_INDEPENDENT_REPLICATION",
                *(
                    ["TEMPORAL_ORDER_UNESTABLISHED_BY_CROSS_SECTIONAL_DESIGN"]
                    if "CROSS_SECTIONAL" in r["designs"]
                    else []
                ),
                *(
                    ["SELECTION_AND_RECALL_BIAS_REQUIRE_REVIEW"]
                    if "CASE_CONTROL" in r["designs"]
                    else []
                ),
            ],
        }
        for r in rows
    ]
    # A direct, locally classified record is not evidence of causation even
    # when both databases index the same study. Do not pool abstract estimates.
    eligible = [r for r in studies if r["eligibility"] == "DIRECT_HUMAN_OBSERVATIONAL_LEAD"]
    return {
        "source_receipts": {p: by_source[p][0] for p in PROVIDERS if p in by_source},
        "source_states": {
            p: "NO_ARCHIVED_RESPONSE"
            if p not in by_source
            else "SOURCE_VALIDATION_FAILED"
            if by_source[p][1]["error"]
            else "RECORDS_FOUND"
            if by_source[p][1]["records"]
            else "NO_MATCH_IN_THIS_QUERY"
            for p in PROVIDERS
        },
        "pubmed_candidate_ids": sorted(indexed),
        "studies": studies,
        "direct_human_observational_leads": len(eligible),
        "same_pmid_index_matches": sum(r["identity"] in indexed for r in studies),
        "clinical_verdict": "OBSERVATIONAL_STUDY_LEADS_NOT_CAUSAL_PROOF"
        if eligible
        else "NO_VERIFIED_OBSERVATIONAL_STUDY_LEAD_IN_ARCHIVED_RESULTS",
        "causation": "NOT_ESTABLISHED",
        "competing_explanations": [
            {
                "hypothesis": "direct causal relation",
                "required": "temporally ordered evidence and confounder control",
            },
            {
                "hypothesis": "shared cause",
                "required": "measured common factors and appropriate adjustment",
            },
            {"hypothesis": "reverse causation", "required": "direction of onset and temporality"},
            {
                "hypothesis": "selection or measurement bias",
                "required": "independent population and measurement review",
            },
        ],
        "scope": SCOPE,
    }
