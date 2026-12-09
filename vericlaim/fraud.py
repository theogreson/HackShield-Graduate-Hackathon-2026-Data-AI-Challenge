"""Fraud aggregator: findings -> explainable score and risk, written into ``store.fraud``.

- **score** = bounded weighted sum of the fraud signals (see ``vericlaim.comparisons``
  for the weights): ``min(1, sum(weights))``.
- **risk**:
  - ``low`` with score 0 and no signal when the claim is **out of scope** (rule 1:
    coverage check ``excluded`` or ``not_in_policy``): the signals compare damage
    evidence, which does not apply when the policy cannot pay for this incident type.
    The mismatches stay visible as consistency issues;
  - ``unknown`` when key evidence is missing (policy, estimate amount or a photo):
    nothing reliable to compare against (C-03: missing evidence is not proof of fraud).
    The score and signals are still reported, for the human reviewer;
  - otherwise ``high`` if ``score >= HIGH_THRESHOLD``, else ``low``.

``HIGH_THRESHOLD = 0.5``: one material contradiction alone, or an accumulation of weak
signals (e.g. two weak + one very weak), reaches it; a single weak signal never does.
A high risk routes the claim to a fraud review; it is **never** an accusation (C-04).
"""

from __future__ import annotations

from typing import Any

from vericlaim.agents.base import AgentResult
from vericlaim.comparisons import compare, is_excluded, key_evidence
from vericlaim.schemas import EvidenceStore, FraudAssessment, FraudRisk, FraudSignal

STAGE = "fraud"
HIGH_THRESHOLD = 0.5


def assess(store: EvidenceStore) -> FraudAssessment:
    if is_excluded(store):
        return FraudAssessment.from_signals(0.0, FraudRisk.LOW, [])

    signals = [
        FraudSignal(id=f.id, weight=f.fraud_weight, reason=f.reason, evidence_ids=f.evidence_ids)
        for f in compare(store)
        if f.fraud_weight > 0
    ]
    score = round(min(1.0, sum(s.weight for s in signals)), 3)
    if not key_evidence(store).complete:
        risk = FraudRisk.UNKNOWN
    else:
        risk = FraudRisk.HIGH if score >= HIGH_THRESHOLD else FraudRisk.LOW
    return FraudAssessment.from_signals(score, risk, signals)


def run(_claim: Any, store: EvidenceStore) -> AgentResult:
    """Reads only the store (the claim is unused); writes ``store.fraud``."""
    store.fraud = assess(store)
    return AgentResult(STAGE)
