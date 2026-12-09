"""Form agent: the claim form -> form evidences.

Reads only the claim's own fields (no attachment). Missing fields were already
flagged by ingestion, so they are skipped here, not reported twice.
"""

from __future__ import annotations

import re
import unicodedata

from vericlaim.agents.base import AgentResult
from vericlaim.schemas import Claim, Evidence, EvidenceStore, SourceType
from vericlaim.zones import parse_zones

AGENT = "form_agent"

# Incident type inferred from the description when the form gives none (sample format).
TYPE_KEYWORDS = {
    "mechanical_failure": ["panne", "engine failure", "breakdown", "moteur", "gearbox", "boite de vitesse"],
    "theft": ["vol ", "vole", "theft", "stolen"],
    "glass": ["bris de glace", "pare-brise", "windshield", "windscreen", "glass"],
    "collision": ["choc", "collision", "impact", "accrochage", "crash", "hit ", "heurt", "manoeuvre"],
}
SEVERITY_KEYWORDS = {
    "major": ["major", "severe", "heavy", "serious", "important", "grave", "lourd", "majeur"],
    "minor": ["minor", "light", "small", "scratch", "scrape", "leger", "legere", "rayure", "petit"],
}
HEDGE_KEYWORDS = ["alleged", "allegedly", "supposedly", "apparently", "presume", "pretendu", "soi-disant"]


def _find(text: str, words: list[str]) -> list[str]:
    plain = "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))
    padded = f" {plain.lower()} "
    return [w for w in words if re.search(rf"\b{re.escape(w.strip())}\b", padded)]


def infer_type(description: str) -> str | None:
    for incident_type, words in TYPE_KEYWORDS.items():
        if _find(description, words):
            return incident_type
    return None


def declared_severity(description: str) -> str | None:
    for severity, words in SEVERITY_KEYWORDS.items():
        if _find(description, words):
            return severity
    return None


def run(claim: Claim, store: EvidenceStore) -> AgentResult:
    result = AgentResult(AGENT)
    ref = claim.source_ref
    inc = claim.incident

    def add(evidence_id: str, pointer: str, text: str, confidence: float, **attributes) -> None:
        ev = Evidence(
            evidence_id=evidence_id,
            source_type=SourceType.FORM,
            source_ref=f"{ref}#{pointer}",
            claim=text,
            confidence=confidence,
            attributes=attributes,
        )
        result.evidences.append(store.add(ev))

    if inc.date:
        add("ev-form-incident-date", "/incident/date", f"Declared incident date is {inc.date}.", 1.0,
            incident_date=inc.date.isoformat())

    if inc.type:
        add("ev-form-incident-type", "/incident/type", f"Declared incident type is {inc.type}.", 1.0,
            incident_type=inc.type.lower(), inferred=False)
    elif inc.description and (guess := infer_type(inc.description)):
        add("ev-form-incident-type", "/incident/description",
            f"Incident type inferred from the description: {guess}.", 0.7,
            incident_type=guess, inferred=True)

    if inc.description:
        add("ev-form-description", "/incident/description", f"Declared description: {inc.description}", 1.0,
            description=inc.description, location=inc.location)
        zones = parse_zones(inc.description)
        severity = declared_severity(inc.description)
        hedges = _find(inc.description, HEDGE_KEYWORDS)
        parts = [f"zones {zones}" if zones else "no identifiable zone",
                 f"severity '{severity}'" if severity else "no stated severity"]
        if hedges:
            parts.append(f"hedged wording {hedges}")
        add("ev-form-declared-damage", "/incident/description",
            "Damage as declared in the description: " + ", ".join(parts) + ".", 0.8,
            zones=zones, severity=severity, hedged=bool(hedges), hedge_words=hedges)

    if claim.declared_amount_eur is not None:
        pointer = "/incident/estimated_amount_eur" if claim.source_format == "sample" else "/estimated_amount_eur"
        add("ev-form-declared-amount", pointer, f"Declared amount is {claim.declared_amount_eur:g} EUR.", 1.0,
            amount_eur=claim.declared_amount_eur)

    if claim.declared_at:
        add("ev-form-declared-at", "/declared_at", f"Claim declared at {claim.declared_at.isoformat()}.", 1.0,
            declared_at=claim.declared_at.isoformat())
    return result
