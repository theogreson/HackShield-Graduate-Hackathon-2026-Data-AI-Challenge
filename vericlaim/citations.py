"""Citation validator: every decision must cite things that exist.

- an evidence id (``ev-*``) must exist in the claim's EvidenceStore;
- a clause id (``C-*``) must exist in the contract.

``decide()`` wraps the arbiter: an invalid output (unknown citation, wrong claim id,
malformed or crashing output) is rejected and logged, the arbiter is asked once more,
and if the second output is still invalid the claim goes to human review with the
``citation_invalid`` error state recorded in the store. Rejections and regenerations
are counted for the metrics (design decision 5).

The validator may read the contract (to know its clause ids); the arbiter may not.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from pydantic import ValidationError

from vericlaim.arbiter import arbitrate
from vericlaim.schemas import (
    CoverageDecision,
    Decision,
    ErrorState,
    EvidenceStore,
    FraudRisk,
    Route,
)

STAGE = "validator"
SAFE_CLAUSE = "C-03"  # cited by every safe human-review fallback
log = logging.getLogger("vericlaim.citations")

# (store, attempt) -> Decision. The default deterministic arbiter ignores ``attempt``;
# an LLM-backed one would use it to regenerate.
Arbiter = Callable[[EvidenceStore, int], Decision]


@dataclass
class CitationReport:
    rejected_outputs: int = 0
    regenerations: int = 0
    rejections: list[str] = field(default_factory=list)  # one readable reason per rejection
    fell_back: bool = False  # both attempts invalid: safe human-review decision returned

    @property
    def valid_first_time(self) -> bool:
        return self.rejected_outputs == 0


def contract_clause_ids(contract_path: str | Path | None = None) -> set[str]:
    from vericlaim.agents.contract_rag import DEFAULT_CONTRACT, load_contract

    return load_contract(str(contract_path or DEFAULT_CONTRACT)).ids()


def invalid_citations(decision: Decision, store: EvidenceStore, clause_ids: set[str]) -> list[str]:
    """Citations that do not resolve: unknown evidence ids or unknown clause ids."""
    return [c for c in decision.citations
            if (c.startswith("ev-") and not store.has(c)) or (not c.startswith("ev-") and c not in clause_ids)]


def _problem(output: object, store: EvidenceStore, clause_ids: set[str]) -> str | None:
    if not isinstance(output, Decision):
        return f"output is not a Decision ({type(output).__name__})"
    if output.claim_id != store.claim_id:
        return f"decision is for {output.claim_id}, store is {store.claim_id}"
    if bad := invalid_citations(output, store, clause_ids):
        return f"cites ids that do not exist: {bad}"
    return None


def safe_decision(store: EvidenceStore, clause_ids: set[str], reasons: list[str],
                  last: Decision | None = None, *, citation_invalid: bool = False) -> Decision:
    """Rule-0 human review: the answer whenever no verified decision can be produced."""
    clause = SAFE_CLAUSE if SAFE_CLAUSE in clause_ids or not clause_ids else sorted(clause_ids)[0]
    kept = [c for c in (last.citations if last else []) if c.startswith("ev-") and store.has(c)]
    extra = [ErrorState.CITATION_INVALID] if citation_invalid else []
    errors = list(dict.fromkeys([e.state for e in store.error_states] + extra + [ErrorState.NEEDS_HUMAN_REVIEW]))
    why = ("the decision was rejected twice because " if citation_invalid
           else "no decision could be produced: ")
    return Decision(
        claim_id=store.claim_id,
        decision=CoverageDecision.UNDETERMINED,
        route=Route.HUMAN_REVIEW,
        needs_human_review=True,
        fraud_score=store.fraud.score if store.fraud else 0.0,
        fraud_risk=store.fraud.risk if store.fraud else FraudRisk.UNKNOWN,
        fraud_signals=list(store.fraud.signals) if store.fraud else [],
        citations=[clause, *kept],
        confidence=0.0,
        explanation="Sent to human review: " + why
                    + " / ".join(reasons) + ". No automatic decision is made on unverifiable citations.",
        error_states=errors,
        rule=0,
    )


def decide(
    store: EvidenceStore,
    arbiter: Arbiter | None = None,
    clause_ids: set[str] | None = None,
) -> tuple[Decision, CitationReport]:
    """Run the arbiter and accept only a decision whose citations all resolve."""
    arbiter = arbiter or (lambda s, attempt: arbitrate(s))
    clause_ids = clause_ids if clause_ids is not None else contract_clause_ids()
    report = CitationReport()
    last: Decision | None = None
    for attempt in (1, 2):  # first output + one regeneration
        if attempt == 2:
            report.regenerations += 1
        try:
            output = arbiter(store, attempt)
        except (ValidationError, ValueError, TypeError, KeyError) as exc:
            output, problem = None, f"malformed output ({type(exc).__name__}: {str(exc).splitlines()[0]})"
        else:
            problem = _problem(output, store, clause_ids)
        if problem is None:
            return output, report
        if isinstance(output, Decision):
            last = output
        report.rejected_outputs += 1
        report.rejections.append(problem)
        log.warning("validator: rejected decision for %s (attempt %d): %s", store.claim_id, attempt, problem)

    report.fell_back = True
    store.add_error(ErrorState.CITATION_INVALID, STAGE,
                    f"decision rejected after one regeneration: {' / '.join(report.rejections)}")
    return safe_decision(store, clause_ids, report.rejections, last, citation_invalid=True), report
