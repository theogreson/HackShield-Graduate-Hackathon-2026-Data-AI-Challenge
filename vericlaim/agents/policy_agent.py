"""Policy agent: the policy record -> ``contract`` evidences.

The contract schema has no ``policy`` source type, so policy facts are
``contract`` evidences. The agent reads only the policy; comparing it with the
incident (period, coverage) is the job of the RAG, the auditor and the arbiter.
"""

from __future__ import annotations

import unicodedata

from vericlaim.agents.base import AgentResult
from vericlaim.schemas import Claim, Evidence, EvidenceStore, SourceType

AGENT = "policy_agent"

# Coverage labels (FR/EN) -> canonical names used by policies.json.
COVERAGE_ALIASES = {
    "collision_damage": ["collision_damage", "collision", "dommages collision", "dommage collision", "tous risques"],
    "theft": ["theft", "vol"],
    "glass": ["glass", "bris de glace", "glass breakage"],
    "third_party_liability": ["third_party_liability", "responsabilite civile", "rc", "liability"],
}
_ALIAS_TO_CANONICAL = {alias: canon for canon, aliases in COVERAGE_ALIASES.items() for alias in aliases}


def canonical_coverage(label: str) -> str:
    """Canonical coverage name, or the cleaned label itself when unknown."""
    plain = "".join(c for c in unicodedata.normalize("NFKD", label) if not unicodedata.combining(c))
    key = " ".join(plain.lower().replace("-", " ").split())
    return _ALIAS_TO_CANONICAL.get(key, _ALIAS_TO_CANONICAL.get(key.replace(" ", "_"), key.replace(" ", "_")))


def run(claim: Claim, store: EvidenceStore) -> AgentResult:
    result = AgentResult(AGENT)
    policy = claim.policy
    if policy is None:  # unknown/invalid policy: already flagged by ingestion
        return result
    ref = f"{claim.source_ref}#/policy" if claim.source_format == "sample" else f"policies.json#{policy.policy_id}"

    def add(evidence_id: str, field: str, text: str, **attributes) -> None:
        ev = Evidence(
            evidence_id=evidence_id,
            source_type=SourceType.CONTRACT,
            source_ref=f"{ref}/{field}",
            claim=text,
            confidence=1.0,  # structured record, read as-is
            attributes={"policy_id": policy.policy_id, **attributes},
        )
        result.evidences.append(store.add(ev))

    canonical = [canonical_coverage(c) for c in policy.coverage]
    add("ev-policy-coverage", "coverage",
        f"Policy {policy.policy_id} covers: {', '.join(canonical) or 'nothing listed'}.",
        coverage=canonical, coverage_raw=list(policy.coverage), product=policy.product)

    if policy.effective_from or policy.effective_to:
        start = policy.effective_from.isoformat() if policy.effective_from else None
        end = policy.effective_to.isoformat() if policy.effective_to else None
        add("ev-policy-period", "effective_dates",
            f"Policy {policy.policy_id} is effective from {start or '?'} to {end or '?'}.",
            effective_from=start, effective_to=end)

    if policy.deductible_eur is not None:
        add("ev-policy-deductible", "deductible_eur",
            f"Policy {policy.policy_id} deductible is {policy.deductible_eur:g} EUR.",
            deductible_eur=policy.deductible_eur)
    return result
