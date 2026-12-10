"""Cross-evidence comparisons shared by the fraud aggregator and the consistency auditor.

Every comparison reads only the EvidenceStore and yields ``Finding`` objects. Each
finding carries both:

- a **fraud weight** (0 when it is not a fraud signal), used by ``vericlaim.fraud``;
- a **consistency level** (``inconsistent`` / ``ambiguous`` / None), used by
  ``vericlaim.consistency``.

One list feeds both stages, so the fraud score and the consistency status can never
disagree about what was observed.

Thresholds are fixed a priori from clause C-04 and common claim-handling practice,
not fitted to the eval sets:

- *material* contradiction (C-04: "material contradictions between the declared date,
  the damage description, the repair estimate") -> weight 0.5, ``inconsistent``;
- *weak* signal (plausible innocent explanation) -> weight 0.2, ``ambiguous``;
- *very weak* (wording only) -> weight 0.1, no consistency issue;
- facts that do not favour the claimant (declaring less than the estimate, or less
  damage than the photo shows) -> weight 0, ``ambiguous``: odd, not suspicious.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field

from vericlaim.schemas import Evidence, EvidenceStore, SourceType
from vericlaim.zones import best_relation

MATERIAL, WEAK, VERY_WEAK = 0.5, 0.2, 0.1

# Declared amount vs repair estimate. Within 15%: rounding, VAT, small extras.
AMOUNT_TOLERANCE = 0.15
AMOUNT_MATERIAL_RATIO = 1.5  # declaring 50%+ more than the garage estimate
AMOUNT_UNDER_RATIO = 0.5  # declaring less than half: odd, not in the claimant's favour
RECENT_POLICY_DAYS = 30

SEVERITY_RANK = {"none": 0, "minor": 1, "moderate": 2, "major": 3}

# Ids of the evidences the other agents write (see their modules).
DECLARED_AMOUNT = "ev-form-declared-amount"
DECLARED_DAMAGE = "ev-form-declared-damage"
INCIDENT_DATE = "ev-form-incident-date"
ESTIMATE_AMOUNT = "ev-pdf-estimate-amount"
ESTIMATE_DATE = "ev-pdf-estimate-date"
ESTIMATE_ZONE = "ev-pdf-estimate-zone"
POLICY_COVERAGE = "ev-policy-coverage"
POLICY_PERIOD = "ev-policy-period"
COVERAGE_CHECK = "ev-contract-coverage-check"


@dataclass
class Finding:
    id: str  # signal id, e.g. "estimate_before_incident"
    reason: str  # readable, shown to the reviewer; never says "fraud"
    evidence_ids: list[str]
    fraud_weight: float = 0.0
    consistency: str | None = None  # "inconsistent" | "ambiguous" | None
    material: bool = False


@dataclass
class KeyEvidence:
    """What must be present before a fraud risk can be stated (arbiter rule 3)."""

    missing: list[str] = field(default_factory=list)

    @property
    def complete(self) -> bool:
        return not self.missing


def _attr(store: EvidenceStore, evidence_id: str, key: str):
    return store.get(evidence_id).attributes.get(key) if store.has(evidence_id) else None


def damage_images(store: EvidenceStore) -> list[Evidence]:
    return [e for e in store.by_source(SourceType.IMAGE) if e.attributes.get("damage_found")]


def key_evidence(store: EvidenceStore) -> KeyEvidence:
    key = KeyEvidence()
    if not store.has(POLICY_COVERAGE):
        key.missing.append("policy")
    if not store.has(ESTIMATE_AMOUNT):
        key.missing.append("repair estimate amount")
    if not store.by_source(SourceType.IMAGE):
        key.missing.append("damage photo")
    return key


OUT_OF_SCOPE = {"excluded", "not_in_policy"}  # arbiter rule 1: no payout possible


def is_excluded(store: EvidenceStore) -> bool:
    """True when the claim is out of the policy's scope (arbiter rule 1).

    Covers both coverage-check statuses that rule out any payout: ``excluded`` (an
    exclusion clause names the incident type, e.g. C-02) and ``not_in_policy`` (the
    incident type needs a coverage line the policy does not have, e.g. a collision on a
    liability-only policy). Fraud signals do not apply to either.
    """
    return _attr(store, COVERAGE_CHECK, "status") in OUT_OF_SCOPE


# --- individual comparisons --------------------------------------------------------


def _amounts(store: EvidenceStore) -> list[Finding]:
    declared, estimate = _attr(store, DECLARED_AMOUNT, "amount_eur"), _attr(store, ESTIMATE_AMOUNT, "amount_eur")
    if declared is None or not estimate:
        return []
    ratio = declared / estimate
    ids = [DECLARED_AMOUNT, ESTIMATE_AMOUNT]
    text = f"declared {declared:g} EUR vs repair estimate {estimate:g} EUR (x{ratio:.2f})"
    if ratio >= AMOUNT_MATERIAL_RATIO:
        return [Finding("amount_overclaim", f"Declared amount far above the estimate: {text}.", ids,
                        MATERIAL, "inconsistent", True)]
    if ratio > 1 + AMOUNT_TOLERANCE:
        return [Finding("amount_gap", f"Declared amount above the estimate beyond rounding: {text}.", ids,
                        WEAK, "ambiguous")]
    if ratio < AMOUNT_UNDER_RATIO:
        return [Finding("amount_underclaim", f"Declared amount well below the estimate: {text}.", ids,
                        0.0, "ambiguous")]
    return []


def _dates(store: EvidenceStore) -> list[Finding]:
    incident, estimate = _attr(store, INCIDENT_DATE, "incident_date"), _attr(store, ESTIMATE_DATE, "estimate_date")
    if not incident or not estimate:
        return []
    if dt.date.fromisoformat(estimate) < dt.date.fromisoformat(incident):
        return [Finding("estimate_before_incident",
                        f"Repair estimate dated {estimate}, before the declared incident ({incident}).",
                        [ESTIMATE_DATE, INCIDENT_DATE], MATERIAL, "inconsistent", True)]
    return []


def _zones(store: EvidenceStore) -> list[Finding]:
    sources: list[tuple[str, list[str], list[str]]] = []  # (label, zones, evidence ids)
    declared = _attr(store, DECLARED_DAMAGE, "zones") or []
    if declared:
        sources.append(("declared", declared, [DECLARED_DAMAGE]))
    estimate = _attr(store, ESTIMATE_ZONE, "zones") or []
    if estimate:
        sources.append(("estimate", estimate, [ESTIMATE_ZONE]))
    photos = damage_images(store)
    if photos:
        sources.append(("photo", [z for e in photos for z in e.attributes.get("zones", [])],
                        [e.evidence_id for e in photos]))

    findings: list[Finding] = []
    pairs = [(a, b) for i, a in enumerate(sources) for b in sources[i + 1:]]
    disjoint = [(a, b) for a, b in pairs if best_relation(a[1], b[1]) == "disjoint"]
    if disjoint:
        parts = [f"{a[0]} {a[1]} vs {b[0]} {b[1]}" for a, b in disjoint]
        ids = list(dict.fromkeys(i for a, b in disjoint for i in a[2] + b[2]))
        findings.append(Finding("zone_mismatch", "Damage located on different parts of the car: "
                                + "; ".join(parts) + ".", ids, MATERIAL, "inconsistent", True))

    # Only a photo read as intact counts here. The damage model's "nothing found" on a real
    # photo is damage_found=None: a model can miss damage, so that is not proof of anything.
    intact = [e for e in store.by_source(SourceType.IMAGE) if e.attributes.get("damage_found") is False]
    claimed = declared or estimate
    if intact and not photos and claimed:
        ids = [e.evidence_id for e in intact] + ([DECLARED_DAMAGE] if declared else [ESTIMATE_ZONE])
        findings.append(Finding("damage_not_visible",
                                f"Damage is claimed on {claimed}, but none of the {len(intact)} photo(s) "
                                "shows a damage marking.", ids, WEAK, "ambiguous"))
    return findings


def _severity(store: EvidenceStore) -> list[Finding]:
    declared = _attr(store, DECLARED_DAMAGE, "severity")
    # Photos with a rated severity only: the damage model rates none (severity None).
    photos = [e for e in damage_images(store) if e.attributes.get("severity") in SEVERITY_RANK]
    if declared not in ("major", "minor") or not photos:
        return []
    seen = max(photos, key=lambda e: SEVERITY_RANK.get(e.attributes.get("severity"), 0))
    seen_sev = seen.attributes.get("severity")
    ids = [DECLARED_DAMAGE, seen.evidence_id]
    if declared == "major" and SEVERITY_RANK.get(seen_sev, 0) < SEVERITY_RANK["major"]:
        return [Finding("severity_overstated", f"Damage declared as major, but the photo shows {seen_sev} damage.",
                        ids, WEAK, "ambiguous")]
    if declared == "minor" and seen_sev == "major":
        return [Finding("severity_understated", "Damage declared as minor, but the photo shows major damage.",
                        ids, 0.0, "ambiguous")]
    return []


def _policy_timing(store: EvidenceStore) -> list[Finding]:
    incident, start = _attr(store, INCIDENT_DATE, "incident_date"), _attr(store, POLICY_PERIOD, "effective_from")
    if not incident or not start:
        return []
    days = (dt.date.fromisoformat(incident) - dt.date.fromisoformat(start)).days
    if 0 <= days <= RECENT_POLICY_DAYS:
        return [Finding("recent_policy", f"Incident {days} day(s) after the policy started ({start}).",
                        [INCIDENT_DATE, POLICY_PERIOD], WEAK)]
    return []  # before the start = outside the period: a coverage question (C-01), not a signal


def _wording(store: EvidenceStore) -> list[Finding]:
    if _attr(store, DECLARED_DAMAGE, "hedged"):
        words = _attr(store, DECLARED_DAMAGE, "hedge_words") or []
        return [Finding("hedged_wording", f"Hedged wording in the description: {', '.join(words)}.",
                        [DECLARED_DAMAGE], VERY_WEAK)]
    return []


def _domain(store: EvidenceStore) -> list[Finding]:
    """An auto claim whose description talks about a home, a boat, a phone or luggage, and
    never about a vehicle: probably the wrong form or the wrong policy. Not a fraud signal."""
    other = _attr(store, DECLARED_DAMAGE, "other_line_words")
    if other and not _attr(store, DECLARED_DAMAGE, "vehicle_words"):
        return [Finding("not_a_vehicle_claim", f"The description mentions {', '.join(other)} and no vehicle: "
                        "it may not be a car claim.", [DECLARED_DAMAGE], consistency="ambiguous")]
    return []


COMPARISONS = (_amounts, _dates, _zones, _severity, _policy_timing, _wording, _domain)


def compare(store: EvidenceStore) -> list[Finding]:
    """Every finding for this store, in a stable order."""
    findings = [f for check in COMPARISONS for f in check(store)]
    for f in findings:  # defensive: a finding may only cite evidence that exists
        f.evidence_ids = [i for i in f.evidence_ids if store.has(i)]
    return [f for f in findings if f.evidence_ids]
