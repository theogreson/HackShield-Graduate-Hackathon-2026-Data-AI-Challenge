"""Blind arbiter: ``arbitrate(store) -> Decision``.

The arbiter's **only** input is the EvidenceStore (ARCHITECTURE.md): no claim, no path,
no file access. Every fact it uses is an evidence written by an agent, and every
decision cites the evidence ids and contract clause ids it rests on.

Rule table (PLAN.md design decision 3, first match wins; coverage before fraud):

    0  unrecoverable input / pipeline error        undetermined  human_review  unknown     C-03
    1  type excluded or not in the policy          not_covered   automatic     low         coverage clause
    2  incident date outside the policy period     not_covered   automatic     from score  C-01
    3  key evidence missing (estimate / photo)     undetermined  human_review  unknown     C-03
    4  fraud score >= threshold or inconsistent    undetermined  fraud_review  high        C-01 + C-04
    5  ambiguous, confidence < threshold, or an     undetermined  human_review  from score  C-03 + issues
       agent could not fully read an attachment
    6  otherwise                                   covered       automatic     low         C-01 + C-05

``confidence`` = the lowest confidence among the cited evidences (design decision 10),
with two exceptions: rule 0 reports 0.0 (nothing can be decided, as in the validator's
fallback), and rule 5 reports the lowest of its own citations and the covered-candidate
confidence it was sent to review for. Rule 2 with a high fraud risk also cites the
signals' evidence, for the record; its confidence stays that of the not-covered basis.
Clause ids come from the contract RAG's evidences (``clause_for``), with the starter
contract's ids only as a fallback when the RAG could not run.
"""

from __future__ import annotations

from vericlaim.agents.contract_rag import clause_for
from vericlaim.comparisons import (
    COVERAGE_CHECK,
    DECLARED_AMOUNT,
    ESTIMATE_AMOUNT,
    INCIDENT_DATE,
    POLICY_COVERAGE,
    POLICY_PERIOD,
    damage_images,
    is_excluded,
    key_evidence,
)
from vericlaim.fraud import HIGH_THRESHOLD
from vericlaim.schemas import (
    ConsistencyStatus,
    CoverageDecision,
    Decision,
    ErrorState,
    EvidenceStore,
    FraudRisk,
    Route,
    SourceType,
)

PERIOD_CHECK = "ev-contract-period-check"
INCIDENT_TYPE = "ev-form-incident-type"
DEDUCTIBLE = "ev-policy-deductible"

# Rule 5: below this, a decision is not taken automatically. Covered dev cases cite
# evidence at >= 0.85; an unverifiable check (status "unknown") is 0.5.
CONFIDENCE_THRESHOLD = 0.6

# Fallbacks when the RAG left no clause evidence (e.g. an unreadable claim).
FALLBACK_CLAUSE = {"coverage": "C-01", "exclusion": "C-02", "evidence_requirement": "C-03",
                   "fraud_review": "C-04", "deductible": "C-05"}
# Pipeline stages whose errors mean the store itself cannot be trusted (rule 0).
PIPELINE_STAGES = {"orchestrator", "pipeline"}
# An agent that could not fully read an attachment: some check may not have run, so no
# automatic payout (rule 5). Found by probing: an estimate whose date was not extracted
# skipped the "estimate dated before the incident" check and was paid automatically.
PARTIAL_READ = {ErrorState.EXTRACTION_FAILED, ErrorState.LOW_QUALITY}
# A claim-form field that failed validation (a negative or non-numeric amount, an empty
# description): the field is dropped, so a check that needs it (the over-claim comparison)
# silently does not run. Same treatment as a partial read. Found by the jury-style check.
INGEST_STAGE = "ingest"


def _clause(store: EvidenceStore, topic: str) -> str:
    return clause_for(store, topic) or FALLBACK_CLAUSE[topic]


def _attr(store: EvidenceStore, evidence_id: str, key: str):
    return store.get(evidence_id).attributes.get(key) if store.has(evidence_id) else None


def _existing(store: EvidenceStore, ids: list[str]) -> list[str]:
    return [i for i in dict.fromkeys(ids) if i.startswith("C-") or store.has(i)]


def _confidence(store: EvidenceStore, citations: list[str]) -> float:
    confs = [store.get(c).confidence for c in citations if c.startswith("ev-") and store.has(c)]
    return round(min(confs), 3) if confs else 0.0


class _Builder:
    """Shared fields of every decision for one store."""

    def __init__(self, store: EvidenceStore) -> None:
        self.store = store
        self.fraud_score = store.fraud.score if store.fraud else 0.0
        self.fraud_signals = list(store.fraud.signals) if store.fraud else []
        self.errors = list(dict.fromkeys(e.state for e in store.error_states))

    def make(self, rule: int, decision: CoverageDecision, route: Route, risk: FraudRisk,
             citations: list[str], explanation: str, amount: float | None = None,
             confidence: float | None = None) -> Decision:
        cites = _existing(self.store, citations)
        errors = list(self.errors)
        if route is not Route.AUTOMATIC and ErrorState.NEEDS_HUMAN_REVIEW not in errors:
            errors.append(ErrorState.NEEDS_HUMAN_REVIEW)
        return Decision(
            claim_id=self.store.claim_id,
            decision=decision,
            route=route,
            needs_human_review=route is not Route.AUTOMATIC,
            fraud_score=self.fraud_score,
            fraud_risk=risk,
            fraud_signals=self.fraud_signals,
            eligible_amount_eur=amount,
            citations=cites,
            confidence=_confidence(self.store, cites) if confidence is None else confidence,
            explanation=explanation,
            error_states=errors,
            rule=rule,
        )


# --- rules ------------------------------------------------------------------------


def _rule0_reason(store: EvidenceStore) -> str | None:
    if store.fraud is None or store.consistency is None:
        return "the pipeline did not complete (fraud or consistency assessment missing)"
    if crashed := [e for e in store.error_states if e.stage in PIPELINE_STAGES]:
        return f"a pipeline step failed ({crashed[0].message})"
    if not store.has(INCIDENT_DATE):
        return "the incident date is missing or unreadable"
    if not store.has(POLICY_COVERAGE):
        return "the policy could not be found or read"
    if _attr(store, COVERAGE_CHECK, "status") in (None, "unknown"):
        return "coverage could not be checked: " + (_attr(store, COVERAGE_CHECK, "reason") or "no coverage check")
    return None


def arbitrate(store: EvidenceStore) -> Decision:
    """Decide from the EvidenceStore alone."""
    b = _Builder(store)
    fraud_risk = store.fraud.risk if store.fraud else FraudRisk.UNKNOWN

    # Rule 0: the store cannot support any decision.
    if reason := _rule0_reason(store):
        detail = f" Recorded errors: {len(store.error_states)}." if store.error_states else ""
        return b.make(0, CoverageDecision.UNDETERMINED, Route.HUMAN_REVIEW, FraudRisk.UNKNOWN,
                      [_clause(store, "evidence_requirement"), INCIDENT_DATE, POLICY_COVERAGE],
                      f"Sent to human review: {reason}.{detail}", confidence=0.0)

    # Rule 1: incident type excluded or not in the policy's coverage.
    if is_excluded(store):
        status = _attr(store, COVERAGE_CHECK, "status")
        clause = _attr(store, COVERAGE_CHECK, "clause_id") or _clause(store, "exclusion")
        why = _attr(store, COVERAGE_CHECK, "reason") or ""
        what = "is excluded" if status == "excluded" else "is not covered by this policy"
        return b.make(1, CoverageDecision.NOT_COVERED, Route.AUTOMATIC, FraudRisk.LOW,
                      [clause, COVERAGE_CHECK, INCIDENT_TYPE, POLICY_COVERAGE],
                      f"Not covered: the incident type {what} ({clause}). {why}")

    # Rule 2: incident outside the policy period ("unknown" is not "outside").
    if _attr(store, PERIOD_CHECK, "status") == "outside_period":
        clause = _attr(store, PERIOD_CHECK, "clause_id") or _clause(store, "coverage")
        start, end = _attr(store, POLICY_PERIOD, "effective_from"), _attr(store, POLICY_PERIOD, "effective_to")
        basis = _existing(store, [clause, PERIOD_CHECK, INCIDENT_DATE, POLICY_PERIOD])
        high = fraud_risk is FraudRisk.HIGH
        signal_ids = [i for d in store.fraud.signal_details for i in d.evidence_ids] if high else []
        signals = " Fraud signals are reported for the record." if high else ""
        return b.make(2, CoverageDecision.NOT_COVERED, Route.AUTOMATIC, fraud_risk, basis + signal_ids,
                      f"Not covered: the incident ({_attr(store, INCIDENT_DATE, 'incident_date')}) is outside "
                      f"the policy period ({start} to {end}) required by {clause}.{signals}",
                      confidence=_confidence(store, basis))

    # Rule 3: key evidence missing -> nothing reliable to decide on.
    key = key_evidence(store)
    if not key.complete:
        clause = _clause(store, "evidence_requirement")
        present = [ESTIMATE_AMOUNT, DECLARED_AMOUNT] + [e.evidence_id for e in store.by_source(SourceType.IMAGE)]
        return b.make(3, CoverageDecision.UNDETERMINED, Route.HUMAN_REVIEW, FraudRisk.UNKNOWN,
                      [clause, INCIDENT_DATE] + present,
                      f"Sent to human review: key evidence missing ({', '.join(key.missing)}). "
                      f"Under {clause}, missing evidence is not proof of anything; a person must review it.")

    # Rule 4: material contradictions or a high fraud score.
    consistency = store.consistency.status
    if store.fraud.score >= HIGH_THRESHOLD or consistency is ConsistencyStatus.INCONSISTENT:
        signal_ids = [i for d in store.fraud.signal_details for i in d.evidence_ids]
        issue_ids = [i for d in store.consistency.issue_details for i in d.evidence_ids]
        c01, c04 = _clause(store, "coverage"), _clause(store, "fraud_review")
        found = store.fraud.signals[:4] or store.consistency.issues[:4]
        reasons = "; ".join(r.rstrip(".") for r in found) + "."
        return b.make(4, CoverageDecision.UNDETERMINED, Route.FRAUD_REVIEW, FraudRisk.HIGH,
                      [c01, c04] + signal_ids + issue_ids,
                      f"Sent to fraud review under {c04} (fraud score {store.fraud.score:g}). "
                      f"Contradictions found: {reasons} A fraud signal is not proof of fraud.")

    # Rule 6 candidate, needed to know its confidence (rule 5).
    c01, c05 = _clause(store, "coverage"), _clause(store, "deductible")
    estimate = _attr(store, ESTIMATE_AMOUNT, "amount_eur")
    deductible = _attr(store, DEDUCTIBLE, "deductible_eur")
    photos = [e.evidence_id for e in damage_images(store)]
    covered_cites = _existing(store, [c01, c05, COVERAGE_CHECK, PERIOD_CHECK, INCIDENT_DATE, ESTIMATE_AMOUNT,
                                      DEDUCTIBLE, POLICY_COVERAGE] + photos)
    confidence = _confidence(store, covered_cites)

    # Rule 5: ambiguous, low confidence, or the payout cannot be computed.
    doubts: list[str] = []
    if consistency is ConsistencyStatus.AMBIGUOUS:
        doubts += store.consistency.issues
    if confidence < CONFIDENCE_THRESHOLD:
        weak = [c for c in covered_cites if c.startswith("ev-") and store.get(c).confidence < CONFIDENCE_THRESHOLD]
        doubts.append(f"confidence {confidence:g} below {CONFIDENCE_THRESHOLD:g} ("
                      + ", ".join(f"{c}: {store.get(c).claim}" for c in weak) + ")")
    if deductible is None:
        doubts.append("the policy deductible is unknown, so the eligible amount cannot be computed")
    if not photos:
        doubts.append("no photo shows the damage")
    if partial := [e for e in store.error_states if e.state in PARTIAL_READ]:
        doubts.append("an attachment could not be fully read, so not every check could run ("
                      + "; ".join(f"{e.stage}: {e.message.rstrip('.')}" for e in partial) + ")")
    if invalid := [e for e in store.error_states if e.state is ErrorState.INVALID_INPUT and e.stage == INGEST_STAGE]:
        doubts.append("the claim form has invalid fields, so not every check could run ("
                      + "; ".join(e.message.rstrip(".") for e in invalid) + ")")
    if doubts:
        issue_ids = [i for d in store.consistency.issue_details for i in d.evidence_ids]
        weak_ids = [c for c in covered_cites if c.startswith("ev-") and store.get(c).confidence < CONFIDENCE_THRESHOLD]
        cites = _existing(store, [_clause(store, "evidence_requirement")] + issue_ids + weak_ids + [INCIDENT_DATE])
        return b.make(5, CoverageDecision.UNDETERMINED, Route.HUMAN_REVIEW, fraud_risk, cites,
                      "Sent to human review: " + "; ".join(d.rstrip(".") for d in doubts) + ".",
                      confidence=min(confidence, _confidence(store, cites)))

    # Rule 6: covered; eligible amount = estimate - deductible, floored at 0.
    eligible = max(0.0, float(estimate) - float(deductible))
    return b.make(6, CoverageDecision.COVERED, Route.AUTOMATIC, FraudRisk.LOW, covered_cites,
                  f"Covered under {c01}: the incident is inside the policy period and the evidence is consistent. "
                  f"Eligible amount under {c05}: repair estimate {estimate:g} EUR minus deductible "
                  f"{deductible:g} EUR = {eligible:g} EUR.",
                  amount=eligible, confidence=confidence)
