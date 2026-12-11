"""Contract RAG: find the clauses that govern a claim and write them as citable evidence.

Reads only the EvidenceStore (form + policy evidences) and the contract text; never a
claim attachment. It writes three kinds of ``contract`` evidences:

- ``ev-contract-c-01`` ... one per retrieved clause, with its text, polarity and, per
  topic, the query and BM25 score that retrieved it;
- ``ev-contract-coverage-check``: is the incident type in the policy's scope, excluded,
  or not covered by the policy (and which clause says so);
- ``ev-contract-period-check``: is the incident date inside the policy period.

The arbiter never needs to hard-code a clause id: it looks up the clause by topic.

Retrieval is BM25 over section-aware chunks (one chunk = one clause). Contracts are
dominated by negation, so a retrieved exclusion is only *applied* after checking which
part of the sentence it names: in "Mechanical failure without an insured collision is
excluded", the excluded event is "mechanical failure"; "collision" sits in a negated
qualifier and must not exclude a collision claim (a plain keyword match would).
"""

from __future__ import annotations

import datetime as dt
import re
import unicodedata
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

from rank_bm25 import BM25Okapi

from vericlaim.agents.base import AgentResult
from vericlaim.schemas import ErrorState, Evidence, EvidenceStore, SourceType

AGENT = "contract_rag"
ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONTRACT = ROOT / "data/synthetic-dataset/contracts/auto-policy-synthetic.md"

# Incident type -> the policy coverage line that can pay for it. ``None``: no line
# grants it by default (only an exclusion clause or a human can settle it).
INCIDENT_COVERAGE: dict[str, str | None] = {
    "collision": "collision_damage",
    "theft": "theft",
    "glass": "glass",
    "glass_breakage": "glass",
    "mechanical_failure": None,
}

# Topic -> query template. ``{type}`` = incident type words, ``{coverage}`` = coverage words.
TOPICS: dict[str, str] = {
    "coverage": "{coverage} covered",
    "exclusion": "{type} excluded",
    "evidence_requirement": "missing evidence description damage human review",
    "fraud_review": "material contradictions fraud review",
    "deductible": "deductible subtracted eligible repair amount",
}
# The polarity a clause must have to answer a topic; otherwise the hit is discarded.
TOPIC_POLARITY = {"coverage": "grants", "exclusion": "excludes"}

MIN_SCORE = 0.5  # BM25 score under which a hit is treated as "no clause found"

_STOP = set("a an the is are of to and or by in on for from when with be it its this that as at".split())
_CLAUSE_HEADING = re.compile(r"(?m)^##\s+Clause\s+(C-\d{2})\s*[-–—:]\s*(.+?)\s*$")
_EXCLUDED = re.compile(r"(?i)\b(?:is|are)\s+(?:excluded|not covered)\b")
_NEGATED_QUALIFIER = re.compile(r"(?i)\b(?:without|unless|except|other than|excluding)\b")


# --- contract -------------------------------------------------------------------


@dataclass(frozen=True)
class Clause:
    clause_id: str
    title: str
    text: str

    @property
    def polarity(self) -> str:
        """'excludes', 'grants', 'requirement' or 'rule' (keyword-based, see module doc)."""
        if _EXCLUDED.search(self.text) or re.search(r"(?i)\bexclusions?\b", self.title):
            return "excludes"
        if re.search(r"(?i)\b(?:is|are)\s+covered\b", self.text):
            return "grants"
        if re.search(r"(?i)\b(?:must|requires?|required)\b", self.text):
            return "requirement"
        return "rule"

    def excluded_subject(self) -> tuple[str, str]:
        """For an exclusion: (excluded event, negated qualifier). Empty strings otherwise.

        "Mechanical failure without an insured collision is excluded ..."
        -> ("Mechanical failure", "an insured collision")
        """
        for sentence in re.split(r"(?<=[.;])\s+", self.text):
            m = _EXCLUDED.search(sentence)
            if not m:
                continue
            subject = sentence[: m.start()].strip()
            parts = _NEGATED_QUALIFIER.split(subject, maxsplit=1)
            head = parts[0].strip()
            qualifier = parts[1].strip() if len(parts) > 1 else ""
            return head, qualifier
        return "", ""


def tokenize(text: str) -> list[str]:
    plain = "".join(c for c in unicodedata.normalize("NFKD", text.lower()) if not unicodedata.combining(c))
    words = [w for w in re.split(r"[^a-z0-9]+", plain) if w and w not in _STOP]
    return [w[:-1] if len(w) > 4 and w.endswith("s") else w for w in words]  # light plural stemming


def parse_contract(markdown: str) -> list[Clause]:
    """Split the contract into one chunk per ``## Clause C-xx - Title`` section."""
    heads = list(_CLAUSE_HEADING.finditer(markdown))
    clauses = []
    for i, m in enumerate(heads):
        end = heads[i + 1].start() if i + 1 < len(heads) else len(markdown)
        body = markdown[m.end():end]
        body = re.split(r"(?m)^#{1,2}\s", body, maxsplit=1)[0]  # stop at any other heading
        clauses.append(Clause(m.group(1), m.group(2), " ".join(body.split())))
    return clauses


@dataclass
class Hit:
    clause: Clause
    score: float
    runner_up: float
    query: str

    @property
    def confidence(self) -> float:
        """High when the best clause clearly beats the second one."""
        if self.runner_up <= 0 or self.score >= 1.5 * self.runner_up:
            return 0.95
        return 0.75


@dataclass
class Contract:
    ref: str  # repo-relative path, used in source_ref
    clauses: list[Clause]
    _bm25: BM25Okapi | None = field(init=False, repr=False)

    def __post_init__(self) -> None:
        # rank_bm25 divides by the corpus size: an empty contract must not reach it.
        self._bm25 = BM25Okapi([tokenize(f"{c.title} {c.text}") for c in self.clauses]) if self.clauses else None

    def ids(self) -> set[str]:
        return {c.clause_id for c in self.clauses}

    def get(self, clause_id: str) -> Clause:
        return next(c for c in self.clauses if c.clause_id == clause_id)

    def search(self, query: str, polarity: str | None = None) -> Hit | None:
        """Best clause for ``query`` (optionally of a given polarity), or None."""
        if self._bm25 is None:
            return None
        scores = self._bm25.get_scores(tokenize(query))
        ranked = sorted(zip(self.clauses, scores), key=lambda cs: -cs[1])
        if polarity:
            ranked = [(c, s) for c, s in ranked if c.polarity == polarity]
        if not ranked or ranked[0][1] < MIN_SCORE:
            return None
        runner_up = float(ranked[1][1]) if len(ranked) > 1 else 0.0
        return Hit(ranked[0][0], float(ranked[0][1]), runner_up, query)


def _rel(path: Path) -> str:
    try:
        return path.resolve().relative_to(ROOT).as_posix()
    except ValueError:
        return path.name


@lru_cache(maxsize=8)
def load_contract(path: str | Path = DEFAULT_CONTRACT) -> Contract:
    path = Path(path)
    return Contract(_rel(path), parse_contract(path.read_text(encoding="utf-8")))


# --- agent ----------------------------------------------------------------------


def _names_coverage(clause: Clause, coverage: str) -> bool:
    """True when the clause names every word of the coverage line ('collision_damage': collision, damage)."""
    return set(tokenize(_words(coverage))) <= set(tokenize(f"{clause.title} {clause.text}"))


def _words(label: str) -> str:
    return label.replace("_", " ")


def _attr(store: EvidenceStore, evidence_id: str, key: str) -> Any:
    return store.get(evidence_id).attributes.get(key) if store.has(evidence_id) else None


def _exclusion_applies(clause: Clause, incident_type: str) -> tuple[bool, str]:
    """Does this exclusion clause name the incident type as the excluded event?"""
    head, qualifier = clause.excluded_subject()
    wanted = set(tokenize(_words(incident_type)))
    head_tokens, qual_tokens = set(tokenize(head)), set(tokenize(qualifier))
    if wanted and wanted <= head_tokens:
        return True, f"{clause.clause_id} excludes '{head}'" + (f" (without {qualifier})" if qualifier else "") + "."
    if wanted & qual_tokens:
        return False, (f"{clause.clause_id} mentions '{_words(incident_type)}' only in the negated qualifier "
                       f"'without {qualifier}': it does not exclude this incident type.")
    return False, f"{clause.clause_id} excludes '{head}', not '{_words(incident_type)}'."


def run(_claim: Any, store: EvidenceStore, contract_path: str | Path = DEFAULT_CONTRACT) -> AgentResult:
    """Same signature as the other agents. The claim is unused on purpose: everything
    comes from the store, so the stage is testable with the raw files unavailable."""
    result = AgentResult(AGENT)
    try:
        contract = load_contract(str(contract_path))
    except OSError as exc:
        ref = _rel(Path(contract_path))  # never an absolute path in results (design decision 11)
        store.add_error(ErrorState.EXTRACTION_FAILED, AGENT,
                        f"contract unreadable: {ref} ({type(exc).__name__})", ref)
        result.failed = True
        return result
    if not contract.clauses:
        store.add_error(ErrorState.EXTRACTION_FAILED, AGENT, "no 'Clause C-xx' section found in the contract",
                        contract.ref)
        result.failed = True
        return result

    incident_type = _attr(store, "ev-form-incident-type", "incident_type")
    type_inferred = bool(_attr(store, "ev-form-incident-type", "inferred"))
    policy_coverage = _attr(store, "ev-policy-coverage", "coverage")
    required = INCIDENT_COVERAGE.get(incident_type) if incident_type else None

    # 1. Retrieval: one query per topic. Several topics may land on the same clause.
    hits: dict[str, Hit] = {}
    for topic, template in TOPICS.items():
        if topic == "coverage" and not required:
            continue
        if topic == "exclusion" and not incident_type:
            continue
        if topic == "deductible" and not store.has("ev-policy-deductible"):
            continue
        query = template.format(type=_words(incident_type or ""), coverage=_words(required or ""))
        if hit := contract.search(query, TOPIC_POLARITY.get(topic)):
            hits[topic] = hit

    # BM25 always returns its best clause, even one about something else: a theft claim used to retrieve
    # the collision clause through words like "covered". A coverage clause must name the coverage it grants.
    if "coverage" in hits and not _names_coverage(hits["coverage"].clause, required):
        del hits["coverage"]

    # Negation-aware check of the retrieved exclusion, before anything is written.
    exclusion = hits.get("exclusion")
    applies, why = _exclusion_applies(exclusion.clause, incident_type) if exclusion else (False, "")

    by_clause: dict[str, dict[str, dict[str, Any]]] = {}
    for topic, hit in hits.items():
        by_clause.setdefault(hit.clause.clause_id, {})[topic] = {
            "query": hit.query, "score": round(hit.score, 3), "runner_up_score": round(hit.runner_up, 3)}
        if topic == "exclusion":
            by_clause[hit.clause.clause_id][topic] |= {"applies": applies, "reason": why}
    for clause_id in sorted(by_clause):
        clause, topics = contract.get(clause_id), by_clause[clause_id]
        confidence = min(h.confidence for h in hits.values() if h.clause.clause_id == clause_id)
        result.evidences.append(store.add(Evidence(
            evidence_id=f"ev-contract-{clause_id.lower()}",
            source_type=SourceType.CONTRACT,
            source_ref=f"{contract.ref}#{clause_id}",
            claim=f"Clause {clause_id} ({clause.title}): {clause.text}",
            confidence=confidence,
            attributes={"clause_id": clause_id, "title": clause.title, "text": clause.text,
                        "polarity": clause.polarity, "topics": topics},
        )))

    # 2. Coverage check: exclusion first (negation-aware), then the policy's scope.
    def coverage_check(status: str, clause_id: str | None, reason: str, based_on: list[str]) -> None:
        conf = 0.7 if type_inferred else 0.95
        if status == "unknown":
            conf = 0.5
        result.evidences.append(store.add(Evidence(
            evidence_id="ev-contract-coverage-check",
            source_type=SourceType.CONTRACT,
            source_ref=f"{contract.ref}#{clause_id}" if clause_id else contract.ref,
            claim=f"Coverage check: {status}. {reason}",
            confidence=conf,
            attributes={"status": status, "clause_id": clause_id, "incident_type": incident_type,
                        "incident_type_inferred": type_inferred, "required_coverage": required,
                        "policy_coverage": policy_coverage, "reason": reason,
                        "based_on": [e for e in based_on if store.has(e)]},
        )))

    sources = ["ev-form-incident-type", "ev-policy-coverage"]
    if exclusion:
        sources.append(f"ev-contract-{exclusion.clause.clause_id.lower()}")

    coverage_hit = hits.get("coverage")
    if coverage_hit:
        sources.append(f"ev-contract-{coverage_hit.clause.clause_id.lower()}")

    if not incident_type:
        coverage_check("unknown", None, "No incident type in the store.", sources)
    elif applies:
        coverage_check("excluded", exclusion.clause.clause_id, why, sources)
    elif policy_coverage is None:
        coverage_check("unknown", None, "No policy coverage in the store.", sources)
    elif required is None:
        coverage_check("unknown", None,
                       f"No coverage line is known for incident type '{incident_type}'; a human must decide.",
                       sources)
    elif required in policy_coverage and not coverage_hit:
        coverage_check("unknown", None,
                       f"The policy lists '{required}' coverage, but no contract clause grants it, so its "
                       f"conditions are unknown; a human must decide.", sources)
    elif required in policy_coverage:
        clause_id = coverage_hit.clause.clause_id
        note = f" {why}" if why else ""
        coverage_check("in_scope", clause_id,
                       f"'{incident_type}' needs '{required}', which the policy covers ({', '.join(policy_coverage)})."
                       + note, sources)
    else:
        clause_id = coverage_hit.clause.clause_id if coverage_hit else None
        coverage_check("not_in_policy", clause_id,
                       f"'{incident_type}' needs '{required}', but the policy only covers "
                       f"{', '.join(policy_coverage) or 'nothing'}.", sources)

    # 3. Period check: the coverage clause requires the incident to fall inside the policy dates.
    incident_date = _attr(store, "ev-form-incident-date", "incident_date")
    start = _attr(store, "ev-policy-period", "effective_from")
    end = _attr(store, "ev-policy-period", "effective_to")
    period_clause = coverage_hit.clause.clause_id if coverage_hit else None
    if not incident_date or not (start or end):
        status, reason = "unknown", "Incident date or policy period missing from the store."
    else:
        day = dt.date.fromisoformat(incident_date)
        before = start is not None and day < dt.date.fromisoformat(start)
        after = end is not None and day > dt.date.fromisoformat(end)
        status = "outside_period" if (before or after) else "in_period"
        reason = f"Incident {incident_date} vs policy period {start or '?'} to {end or '?'}."
    result.evidences.append(store.add(Evidence(
        evidence_id="ev-contract-period-check",
        source_type=SourceType.CONTRACT,
        source_ref=f"{contract.ref}#{period_clause}" if period_clause else contract.ref,
        claim=f"Period check: {status}. {reason}",
        confidence=1.0 if status != "unknown" else 0.5,
        attributes={"status": status, "clause_id": period_clause, "incident_date": incident_date,
                    "effective_from": start, "effective_to": end, "reason": reason,
                    "based_on": [e for e in ("ev-form-incident-date", "ev-policy-period") if store.has(e)]},
    )))
    return result


def clause_for(store: EvidenceStore, topic: str) -> str | None:
    """Clause id retrieved for ``topic`` in this store (for the arbiter), or None."""
    for ev in store.by_source(SourceType.CONTRACT):
        if topic in ev.attributes.get("topics", {}):
            return ev.attributes["clause_id"]
    return None
