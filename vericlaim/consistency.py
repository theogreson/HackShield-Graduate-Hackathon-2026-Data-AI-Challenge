"""Consistency auditor: findings -> status and issues, written into ``store.consistency``.

- ``inconsistent``: at least one material contradiction (C-04) between the declared
  facts, the photos and the repair estimate;
- ``ambiguous``: only weak contradictions, or key evidence missing (nothing to check
  the claim against). Missing key evidence gives ``ambiguous`` even when there is no
  evidence to attach an issue to (an unreadable claim leaves an empty store), except
  for out-of-scope claims;
- ``consistent``: nothing to report.

Fraud-only signals (recent policy, hedged wording) are not contradictions and do not
appear here. For an **out-of-scope** claim (arbiter rule 1: coverage check ``excluded``
or ``not_in_policy``), the contradictions are still listed (the team's decision: visible
to anyone reading the case), with a note that no fraud assessment was made because no
payout is at stake.
"""

from __future__ import annotations

from typing import Any

from vericlaim.agents.base import AgentResult
from vericlaim.comparisons import COVERAGE_CHECK, DECLARED_AMOUNT, compare, is_excluded, key_evidence
from vericlaim.schemas import ConsistencyAssessment, ConsistencyIssue, ConsistencyStatus, EvidenceStore

STAGE = "consistency"


def audit(store: EvidenceStore) -> ConsistencyAssessment:
    findings = [f for f in compare(store) if f.consistency]
    issues = [ConsistencyIssue(reason=f.reason, evidence_ids=f.evidence_ids) for f in findings]

    key = key_evidence(store)
    out_of_scope = is_excluded(store)
    key_missing = not key.complete and not out_of_scope
    anchor = next((i for i in (DECLARED_AMOUNT, COVERAGE_CHECK) if store.has(i)), None)
    if key_missing and anchor:  # an issue needs an evidence id; the status below does not
        issues.append(ConsistencyIssue(
            reason=f"Key evidence missing ({', '.join(key.missing)}): the claim cannot be checked against it.",
            evidence_ids=[anchor]))
    if out_of_scope and findings:
        issues.append(ConsistencyIssue(
            reason="No fraud assessment: the incident type is not covered by this policy (excluded or outside "
                   "its coverage), so no payout is at stake. The contradictions above are listed for the record.",
            evidence_ids=[COVERAGE_CHECK]))

    if any(f.consistency == "inconsistent" for f in findings):
        status = ConsistencyStatus.INCONSISTENT
    elif issues or key_missing:
        status = ConsistencyStatus.AMBIGUOUS
    else:
        status = ConsistencyStatus.CONSISTENT
    return ConsistencyAssessment.from_issues(status, issues)


def run(_claim: Any, store: EvidenceStore) -> AgentResult:
    """Reads only the store (the claim is unused); writes ``store.consistency``."""
    store.consistency = audit(store)
    return AgentResult(STAGE)
