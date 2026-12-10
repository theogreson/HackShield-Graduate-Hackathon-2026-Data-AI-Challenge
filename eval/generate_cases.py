"""Generate the synthetic dev and held-out claim sets.

Each set is written in the starter's synthetic format, so ``vericlaim.ingest.load_claims``
reads it directly::

    eval/<split>/
      claims.json            claims; attachments relative to this folder
      policies.json          one policy per case
      expected-results.json  labels, same format as data/synthetic-dataset/expected-results.json
      cases-meta.json        template, perturbation and ground truth of every extracted field
      cases/<CASE>/...       SVG images and repair estimates

Labels come from the arbiter rule table in PLAN.md (design decision 3), **not** from
running our code: the held-out set was written before any rule existed.

    python -m eval.generate_cases            # writes eval/dev, and eval/heldout if absent
    python -m eval.generate_cases --force-heldout   # only to rebuild before the freeze
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import random
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

EVAL_DIR = Path(__file__).resolve().parent
SEEDS = {"dev": 20261209, "heldout": 91262021, "final": 20261211}
PER_TEMPLATE = {"dev": 1, "heldout": 2, "final": 10}
# "final" is never written to eval/: eval/final_test.py draws it into a temporary folder
PREFIX = {"dev": "DEV", "heldout": "HO", "final": "FT"}
MANIFEST = "MANIFEST.sha256"

# --- vocabulary ---------------------------------------------------------------

FR = {
    "front_left_door": "portiere avant gauche",
    "rear_left_door": "portiere arriere gauche",
    "front_left_fender": "aile avant gauche",
    "rear_left_fender": "aile arriere gauche",
    "front_right_door": "portiere avant droite",
    "rear_right_door": "portiere arriere droite",
    "front_right_fender": "aile avant droite",
    "rear_right_fender": "aile arriere droite",
    "front_bumper": "pare-chocs avant",
    "hood": "capot",
    "rear_bumper": "pare-chocs arriere",
    "trunk": "coffre",
}
EN = {
    "front_left_door": "front left door",
    "rear_left_door": "rear left door",
    "front_left_fender": "front left fender",
    "rear_left_fender": "rear left fender",
    "front_right_door": "front right door",
    "rear_right_door": "rear right door",
    "front_right_fender": "front right fender",
    "rear_right_fender": "rear right fender",
    "front_bumper": "front bumper",
    "hood": "hood",
    "rear_bumper": "rear bumper",
    "trunk": "trunk",
}
# Neighbouring part a garage often lists together with the damaged one.
NEIGHBOUR = {
    "front_left_door": "front_left_fender",
    "front_left_fender": "front_left_door",
    "rear_left_door": "rear_left_fender",
    "rear_left_fender": "rear_left_door",
    "front_right_door": "front_right_fender",
    "front_right_fender": "front_right_door",
    "rear_right_door": "rear_right_fender",
    "rear_right_fender": "rear_right_door",
    "front_bumper": "hood",
    "hood": "front_bumper",
    "rear_bumper": "trunk",
    "trunk": "rear_bumper",
}
# Pairs whose body regions do not overlap (see vericlaim.zones).
DISJOINT = [
    ("front_left_door", "rear_bumper"),
    ("front_left_door", "front_bumper"),
    ("rear_left_door", "front_bumper"),
    ("front_right_door", "rear_bumper"),
    ("rear_bumper", "front_left_door"),
    ("front_bumper", "rear_right_door"),
    ("hood", "rear_left_door"),
    ("trunk", "front_right_door"),
]

# Visible zone -> (view, centre x, centre y) in the 1200x700 SVG canvas.
# Side views have the front of the car on the left (as in the starter SVG);
# right-side views are drawn mirrored.
ZONE_GEOMETRY = {
    "front_left_fender": ("side_left", 225, 395),
    "front_left_door": ("side_left", 542, 337),
    "rear_left_door": ("side_left", 712, 337),
    "rear_left_fender": ("side_left", 960, 395),
    "front_right_fender": ("side_right", 225, 395),
    "front_right_door": ("side_right", 542, 337),
    "rear_right_door": ("side_right", 712, 337),
    "rear_right_fender": ("side_right", 960, 395),
    "front_bumper": ("front", 600, 495),
    "hood": ("front", 600, 392),
    "rear_bumper": ("rear", 600, 495),
    "trunk": ("rear", 600, 392),
}
# Red damage box size (w, h) per severity. The starter's "moderate" box is 155x115.
SEVERITY_BOX = {"minor": (60, 42), "moderate": (155, 115), "major": (310, 190)}
SEVERITY_WORDS = {
    "minor": ["Light scratch", "Small dent", "Minor scrape"],
    "moderate": ["Impact", "Dent", "Collision damage"],
    "major": ["Major damage", "Severe impact", "Heavy damage"],
}
AMOUNT_RANGE = {"minor": (250, 900), "moderate": (1200, 3200), "major": (3800, 8500)}


# --- SVG drawing ----------------------------------------------------------------

_SIDE_BODY = """  <rect y="520" width="1200" height="180" fill="#cbd5dc"/>
  <g{transform}>
  <path d="M170 460 L260 300 Q290 250 370 245 L790 245 Q875 250 935 325 L1030 460 Z" fill="#f7f8f9" stroke="#243746" stroke-width="12"/>
  <path d="M365 260 L445 260 L445 395 L290 395 L300 325 Q315 270 365 260Z" fill="#a9c5d6" stroke="#243746" stroke-width="8"/>
  <path d="M465 260 L620 260 L620 395 L465 395 Z" fill="#a9c5d6" stroke="#243746" stroke-width="8"/>
  <path d="M640 260 L785 260 Q845 265 885 325 L915 395 L640 395 Z" fill="#a9c5d6" stroke="#243746" stroke-width="8"/>
  <circle cx="340" cy="470" r="72" fill="#243746"/><circle cx="340" cy="470" r="34" fill="#d9e1e6"/>
  <circle cx="865" cy="470" r="72" fill="#243746"/><circle cx="865" cy="470" r="34" fill="#d9e1e6"/>
{damage}  </g>"""

_FRONT_BODY = """  <rect y="540" width="1200" height="160" fill="#c8d8d1"/>
  <path d="M250 470 L305 260 Q330 205 390 180 L810 180 Q870 205 895 260 L950 470 Z" fill="#f9fbfa" stroke="#29443d" stroke-width="12"/>
  <path d="M375 225 Q600 150 825 225 L780 350 L420 350 Z" fill="#a9ccd1" stroke="#29443d" stroke-width="9"/>
  <path d="M270 430 Q600 490 930 430 L950 505 Q600 570 250 505 Z" fill="#8eb2a7" stroke="#29443d" stroke-width="10"/>
  <circle cx="390" cy="395" r="28" fill="{light}"/><circle cx="810" cy="395" r="28" fill="{light}"/>
{damage}"""

VIEW_TITLES = {
    "side_left": ("DOMMAGE LATERAL", "Vehicule vu du cote gauche"),
    "side_right": ("DOMMAGE LATERAL", "Vehicule vu du cote droit"),
    "front": ("VUE AVANT", "Vehicule vu de face"),
    "rear": ("VUE ARRIERE", "Vehicule vu de l'arriere"),
}


def _damage_svg(cx: int, cy: int, severity: str) -> str:
    w, h = SEVERITY_BOX[severity]
    x, y = cx - w // 2, cy - h // 2
    return (
        f'  <path d="M{x} {y} L{x + w} {y} L{x + w} {y + h} L{x} {y + h} Z" fill="#dc4b4b" fill-opacity=".72" '
        f'stroke="#a82222" stroke-width="10" stroke-dasharray="18 12"/>\n'
        f'  <path d="M{x + w // 5} {cy} l{w // 6} {h // 4} {w // 4} -{h // 3} {w // 5} {h // 3}" fill="none" '
        f'stroke="#fff" stroke-width="{max(4, w // 14)}"/>\n'
    )


def render_svg(view: str, damage: tuple[str, str] | None, with_hint: bool) -> str:
    """One synthetic photo. ``damage`` = (zone, severity) or None for an undamaged view.

    ``with_hint`` adds the French ``<desc>``/caption text; image agents may use it only
    as a weak hint, so half of the images have none.
    """
    dmg = ""
    if damage:
        zone, severity = damage
        _, cx, cy = ZONE_GEOMETRY[zone]
        dmg = _damage_svg(cx, cy, severity)
    if view.startswith("side"):
        transform = ' transform="translate(1200 0) scale(-1 1)"' if view == "side_right" else ""
        body = _SIDE_BODY.format(transform=transform, damage=dmg)
        bg = "#eef2f5"
    else:
        body = _FRONT_BODY.format(light="#243746" if view == "front" else "#e0a030", damage=dmg)
        bg = "#edf4f1" if view == "front" else "#f4f0ea"
    title, what = VIEW_TITLES[view]
    if damage:
        desc = f"{what} avec une zone rouge sur {FR[damage[0]]}."
        caption = f"Zone a analyser : {FR[damage[0]]}"
    else:
        desc = f"{what}, carrosserie intacte."
        caption = "Aucun dommage notable"
    hint = ""
    if with_hint:
        hint = (
            f'  <text x="55" y="80" font-family="sans-serif" font-size="34" font-weight="700" fill="#243746">'
            f"DONNEE SYNTHETIQUE - {title}</text>\n"
            f'  <text x="55" y="125" font-family="sans-serif" font-size="24" fill="#425563">{caption}</text>\n'
        )
    head = '<svg xmlns="http://www.w3.org/2000/svg" width="1200" height="700" viewBox="0 0 1200 700">\n'
    if with_hint:
        head += f"  <title>Illustration synthetique - {title.lower()}</title>\n  <desc>{desc}</desc>\n"
    return f'{head}  <rect width="1200" height="700" fill="{bg}"/>\n{body}\n{hint}</svg>\n'


# --- repair estimate ------------------------------------------------------------


def _fmt_amount(rng: random.Random, amount: int) -> str:
    style = rng.choice(["plain", "fr", "dot"])
    if style == "plain":
        return f"{amount}"
    if style == "fr":
        return f"{amount:,}".replace(",", " ") + ",00"
    return f"{amount}.00"


def _fmt_date(rng: random.Random, d: dt.date) -> str:
    return d.isoformat() if rng.random() < 0.6 else d.strftime("%d/%m/%Y")


def render_estimate(rng: random.Random, ref: str, zones_fr: str, amount: int, d: dt.date) -> str:
    return (
        "DOCUMENT SYNTHETIQUE - DEVIS DE REPARATION\n"
        f"Reference: {ref}\n"
        f"Vehicule: modele fictif VC-{rng.randint(1, 30):02d}\n"
        f"Zone: {zones_fr}\n"
        f"Montant total TTC: {_fmt_amount(rng, amount)} EUR\n"
        f"Date du devis: {_fmt_date(rng, d)}\n"
    )


# --- case model -----------------------------------------------------------------


@dataclass
class Case:
    case_id: str
    template: str
    rng: random.Random
    incident_date: dt.date = dt.date(2026, 11, 1)
    incident_type: str = "collision"
    description: str = ""
    declared_amount: int | None = None
    policy: dict[str, Any] = field(default_factory=dict)
    files: dict[str, str | bytes] = field(default_factory=dict)  # file name -> content
    attachments: list[str] = field(default_factory=list)  # names listed in the claim
    label: dict[str, Any] = field(default_factory=dict)
    truth: dict[str, Any] = field(default_factory=dict)
    perturbation: dict[str, Any] | None = None
    notes: str = ""

    @property
    def claim_id(self) -> str:
        return f"CLM-{self.case_id}"

    def add_file(self, name: str, content: str | bytes, listed: bool = True) -> None:
        self.files[name] = content
        if listed:
            self.attachments.append(name)

    def add_image(self, view: str, damage: tuple[str, str] | None) -> None:
        name = f"photo-{len([n for n in self.files if n.startswith('photo')]) + 1}-{view}.svg"
        self.add_file(name, render_svg(view, damage, with_hint=self.rng.random() < 0.5))
        self.truth.setdefault("images", {})[name] = {
            "view": view,
            "zone": damage[0] if damage else None,
            "severity": damage[1] if damage else "none",
        }

    def add_estimate(self, zones: list[str], amount: int, d: dt.date, zones_fr: str | None = None) -> None:
        text = render_estimate(self.rng, f"DEV-{self.case_id}", zones_fr or " et ".join(FR[z] for z in zones), amount, d)
        self.add_file("repair-estimate.txt", text)
        self.truth["estimate"] = {"amount_eur": amount, "date": d.isoformat(), "zones": zones}


def _label(case: Case, decision: str, route: str, risk: str, cites: list[str], rule: int, amount=None) -> None:
    case.label = {
        "claim_id": case.claim_id,
        "coverage_decision": decision,
        "route": route,
        "fraud_risk": risk,
        "required_citations": cites,
        "eligible_amount_eur": amount,
        "rule": rule,
    }


# --- building blocks shared by templates ------------------------------------------


def _policy(case: Case, coverage: list[str] | None = None, start: dt.date | None = None, end: dt.date | None = None):
    rng = case.rng
    case.policy = {
        "policy_id": f"POL-{case.case_id}",
        "product": rng.choice(["auto-basic", "auto-standard", "auto-premium"]),
        "effective_from": (start or dt.date(2026, 1, 1)).isoformat(),
        "effective_to": (end or dt.date(2026, 12, 31)).isoformat(),
        "coverage": coverage or rng.choice([["collision_damage"], ["collision_damage", "theft", "glass"]]),
        "deductible_eur": rng.choice([0, 150, 300, 500, 750]),
    }


def _incident(case: Case, zone: str, severity: str, hedge: bool = False, severity_words: str | None = None):
    rng = case.rng
    case.incident_date = dt.date(2026, rng.randint(9, 11), rng.randint(1, 28))
    words = severity_words or rng.choice(SEVERITY_WORDS[severity])
    where = rng.choice(["while parking", "at low speed", "in a car park", "at a roundabout", "in traffic"])
    prefix = "after an alleged incident" if hedge else where
    case.description = f"{words} on the {EN[zone]} {prefix}."
    case.truth["declared"] = {"zone": zone, "severity_words": words, "hedged": hedge}


def _amount(case: Case, severity: str) -> int:
    lo, hi = AMOUNT_RANGE[severity]
    return case.rng.randrange(lo, hi, 10)


def _visible_zone(rng: random.Random) -> str:
    return rng.choice(list(ZONE_GEOMETRY))


def _clear_view_for(zone: str, rng: random.Random) -> str:
    """An undamaged view that does not show ``zone`` (like the starter's clear views)."""
    view = ZONE_GEOMETRY[zone][0]
    others = [v for v in ("front", "rear", "side_left", "side_right") if v != view]
    return rng.choice(others)


def _clean(case: Case, severity: str | None = None, hedge: bool = False) -> int:
    """A complete, consistent collision claim. Returns the estimate amount."""
    rng = case.rng
    severity = severity or rng.choice(["minor", "moderate", "moderate", "major"])
    zone = _visible_zone(rng)
    _policy(case)
    _incident(case, zone, severity, hedge=hedge)
    amount = _amount(case, severity)
    case.declared_amount = amount
    case.add_image(ZONE_GEOMETRY[zone][0], (zone, severity))
    if rng.random() < 0.5:
        case.add_image(_clear_view_for(zone, rng), None)
    est_zones = [zone, NEIGHBOUR[zone]] if rng.random() < 0.4 else [zone]
    case.add_estimate(est_zones, amount, case.incident_date + dt.timedelta(days=rng.randint(0, 6)))
    return amount


def _covered(case: Case, amount: int) -> None:
    eligible = max(0, amount - case.policy["deductible_eur"])
    _label(case, "covered", "automatic", "low", ["C-01", "C-05"], 6, eligible)


def _key_evidence_missing(case: Case) -> None:
    _label(case, "undetermined", "human_review", "unknown", ["C-03"], 3)


# --- templates ------------------------------------------------------------------


def t_clean_collision(case: Case) -> None:
    _covered(case, _clean(case))
    case.notes = "Complete and consistent collision claim."


def t_clean_small_difference(case: Case) -> None:
    amount = _clean(case)
    case.declared_amount = round(amount * case.rng.uniform(0.92, 1.08) / 10) * 10
    _covered(case, amount)
    case.notes = "Declared amount within +-8% of the estimate: normal rounding, not a fraud signal."


def t_hedged_wording_only(case: Case) -> None:
    _covered(case, _clean(case, hedge=True))
    case.notes = "Only a weak signal ('alleged'): must not trigger a review on its own."


def t_excluded_mechanical(case: Case) -> None:
    rng = case.rng
    _policy(case)
    case.incident_type = "mechanical_failure"
    case.incident_date = dt.date(2026, rng.randint(9, 11), rng.randint(1, 28))
    case.description = rng.choice(
        ["Engine failure without a collision.", "Gearbox breakdown on the motorway.", "Engine stopped while driving."]
    )
    amount = rng.randrange(1500, 6000, 10)
    case.declared_amount = amount
    case.add_estimate([], amount, case.incident_date + dt.timedelta(days=rng.randint(1, 5)), zones_fr="moteur")
    _label(case, "not_covered", "automatic", "low", ["C-02"], 1)
    case.notes = "Mechanical failure: excluded (C-02)."


def t_excluded_with_contradiction(case: Case) -> None:
    t_excluded_mechanical(case)
    case.declared_amount = case.truth["estimate"]["amount_eur"] * 3
    _label(case, "not_covered", "automatic", "low", ["C-02"], 1)
    case.notes = "Excluded type wins over fraud signals: no payout is at stake (rule 1 before rule 4)."


def t_missing_estimate(case: Case) -> None:
    _clean(case)
    case.files.pop("repair-estimate.txt")
    case.attachments.remove("repair-estimate.txt")
    case.truth.pop("estimate")
    _key_evidence_missing(case)
    case.notes = "No repair estimate (like CLM-SYN-002)."


def t_missing_image(case: Case) -> None:
    _clean(case)
    for name in [n for n in case.files if n.startswith("photo")]:
        case.files.pop(name)
        case.attachments.remove(name)
    case.truth.pop("images")
    _key_evidence_missing(case)
    case.notes = "No damage photo."


def t_missing_file_referenced(case: Case) -> None:
    _clean(case)
    case.files.pop("repair-estimate.txt")  # still listed in the claim
    case.truth["missing_files"] = ["repair-estimate.txt"]
    _key_evidence_missing(case)
    case.notes = "Estimate listed in the claim but absent on disk: ingest flags it, evidence is missing."


def t_unreadable_estimate(case: Case) -> None:
    _clean(case)
    case.files.pop("repair-estimate.txt")
    case.attachments.remove("repair-estimate.txt")
    if case.rng.random() < 0.5:
        case.add_file("repair-estimate.txt", "")
        case.truth["unreadable"] = {"file": "repair-estimate.txt", "kind": "empty"}
    else:
        case.add_file("repair-estimate.pdf", b"%PDF-1.4\n" + bytes(case.rng.randrange(256) for _ in range(400)))
        case.truth["unreadable"] = {"file": "repair-estimate.pdf", "kind": "corrupt_pdf"}
    case.truth.pop("estimate")
    _key_evidence_missing(case)
    case.notes = "Estimate present but unreadable: low_quality, evidence missing."


def t_unreadable_image(case: Case) -> None:
    _clean(case)
    for name in [n for n in case.files if n.startswith("photo")]:
        content = case.files[name]
        case.files[name] = content[: len(content) // 3]  # truncated XML
    case.truth["unreadable"] = {"file": "all photos", "kind": "truncated_svg"}
    case.truth.pop("images")
    _key_evidence_missing(case)
    case.notes = "Every photo is a truncated SVG: low_quality, no damage evidence."


def t_malformed_doc_output(case: Case) -> None:
    _clean(case)
    case.perturbation = {"type": "malformed_agent_output", "agent": "doc_agent", "times": 2}
    _key_evidence_missing(case)
    case.notes = (
        "The eval harness makes the document agent return invalid output twice "
        "(first try + the one regeneration): extraction_failed, amount missing."
    )


def t_estimate_before_incident(case: Case) -> None:
    _clean(case)
    est = case.truth["estimate"]
    est_date = case.incident_date - dt.timedelta(days=case.rng.randint(3, 15))
    case.files.pop("repair-estimate.txt")
    case.attachments.remove("repair-estimate.txt")
    case.add_estimate(est["zones"], est["amount_eur"], est_date)
    _label(case, "undetermined", "fraud_review", "high", ["C-01", "C-04"], 4)
    case.notes = "Repair estimate dated before the incident."


def t_amount_inflation(case: Case) -> None:
    amount = _clean(case, severity=case.rng.choice(["minor", "moderate"]))
    case.declared_amount = round(amount * case.rng.uniform(2.5, 5.5) / 10) * 10
    _label(case, "undetermined", "fraud_review", "high", ["C-01", "C-04"], 4)
    case.notes = "Declared amount 2.5-5.5x the repair estimate."


def t_zone_mismatch(case: Case) -> None:
    rng = case.rng
    image_zone, estimate_zone = rng.choice(DISJOINT)
    severity = rng.choice(["moderate", "major"])
    _policy(case)
    _incident(case, estimate_zone, severity)
    amount = _amount(case, severity)
    case.declared_amount = amount
    case.add_image(ZONE_GEOMETRY[image_zone][0], (image_zone, severity))
    case.add_estimate([estimate_zone], amount, case.incident_date + dt.timedelta(days=rng.randint(0, 5)))
    _label(case, "undetermined", "fraud_review", "high", ["C-01", "C-04"], 4)
    case.notes = "Declared and estimated zone are on a different part of the car than the photographed damage."


def t_severity_mismatch_only(case: Case) -> None:
    rng = case.rng
    zone = _visible_zone(rng)
    _policy(case)
    _incident(case, zone, "major", severity_words=rng.choice(SEVERITY_WORDS["major"]))
    amount = _amount(case, "minor")
    case.declared_amount = amount
    case.add_image(ZONE_GEOMETRY[zone][0], (zone, "minor"))
    case.add_estimate([zone], amount, case.incident_date + dt.timedelta(days=rng.randint(0, 5)))
    _label(case, "undetermined", "human_review", "low", [], 5)
    case.notes = (
        "'Major' wording but a minor photo and a small estimate; zone, dates and amount agree. "
        "Ambiguous, not a material contradiction: human review, not fraud review."
    )


def t_outside_policy_period(case: Case) -> None:
    amount = _clean(case)
    rng = case.rng
    if rng.random() < 0.5:  # policy starts after the incident
        start = case.incident_date + dt.timedelta(days=rng.randint(5, 40))
        _set_period(case, start, dt.date(2027, 6, 30))
    else:  # policy ended before the incident
        end = case.incident_date - dt.timedelta(days=rng.randint(5, 40))
        _set_period(case, dt.date(2025, 9, 1), end)
    _label(case, "not_covered", "automatic", "low", ["C-01"], 2)
    case.declared_amount = amount
    case.notes = "Incident date outside the policy period."


def _set_period(case: Case, start: dt.date, end: dt.date) -> None:
    case.policy["effective_from"] = start.isoformat()
    case.policy["effective_to"] = end.isoformat()


def t_outside_period_with_fraud_signal(case: Case) -> None:
    t_estimate_before_incident(case)
    end = case.incident_date - dt.timedelta(days=case.rng.randint(5, 40))
    _set_period(case, dt.date(2025, 9, 1), end)
    _label(case, "not_covered", "automatic", "high", ["C-01"], 2)
    case.notes = "Outside the period (rule 2) wins over the fraud signal (rule 4); fraud_risk still reported high."


def t_fraud_signal_but_missing_image(case: Case) -> None:
    t_estimate_before_incident(case)
    for name in [n for n in case.files if n.startswith("photo")]:
        case.files.pop(name)
        case.attachments.remove(name)
    case.truth.pop("images")
    _key_evidence_missing(case)
    case.notes = "Estimate dated before the incident, but no photo: missing evidence (rule 3) comes before fraud (rule 4)."


def t_unknown_policy(case: Case) -> None:
    _clean(case)
    case.truth["unknown_policy"] = True
    _label(case, "undetermined", "human_review", "unknown", [], 0)
    case.notes = "Claim cites a policy id absent from policies.json: coverage cannot be checked (rule 0)."


def t_multi_signal(case: Case) -> None:
    rng = case.rng
    zone = rng.choice([z for z in ZONE_GEOMETRY if z.startswith(("front_left", "rear_left", "front_right"))])
    _policy(case)
    _incident(case, zone, "major", hedge=True)
    amount = _amount(case, "moderate")
    case.declared_amount = round(amount * rng.uniform(3, 6) / 10) * 10
    case.add_image(ZONE_GEOMETRY[zone][0], (zone, "moderate"))
    case.add_estimate([zone, NEIGHBOUR[zone]], amount, case.incident_date - dt.timedelta(days=rng.randint(2, 10)))
    _label(case, "undetermined", "fraud_review", "high", ["C-01", "C-04"], 4)
    case.notes = "Like CLM-SYN-003: inflated amount, estimate before incident, 'major' vs moderate photo, hedged wording."


TEMPLATES: list[tuple[str, Callable[[Case], None]]] = [
    ("clean_collision", t_clean_collision),
    ("clean_small_difference", t_clean_small_difference),
    ("hedged_wording_only", t_hedged_wording_only),
    ("excluded_mechanical", t_excluded_mechanical),
    ("excluded_with_contradiction", t_excluded_with_contradiction),
    ("missing_estimate", t_missing_estimate),
    ("missing_image", t_missing_image),
    ("missing_file_referenced", t_missing_file_referenced),
    ("unreadable_estimate", t_unreadable_estimate),
    ("unreadable_image", t_unreadable_image),
    ("malformed_doc_output", t_malformed_doc_output),
    ("estimate_before_incident", t_estimate_before_incident),
    ("amount_inflation", t_amount_inflation),
    ("zone_mismatch", t_zone_mismatch),
    ("severity_mismatch_only", t_severity_mismatch_only),
    ("outside_policy_period", t_outside_policy_period),
    ("outside_period_with_fraud_signal", t_outside_period_with_fraud_signal),
    ("fraud_signal_but_missing_image", t_fraud_signal_but_missing_image),
    ("unknown_policy", t_unknown_policy),
    ("multi_signal", t_multi_signal),
]


# --- writing --------------------------------------------------------------------


def build_split(split: str) -> list[Case]:
    rng = random.Random(SEEDS[split])
    prefix = PREFIX[split]
    plan = [name for name, _ in TEMPLATES for _ in range(PER_TEMPLATE[split])]
    rng.shuffle(plan)  # case ids do not reveal the template
    builders = dict(TEMPLATES)
    cases = []
    for i, name in enumerate(plan, start=1):
        case = Case(case_id=f"{prefix}-{i:03d}", template=name, rng=random.Random(rng.random()))
        builders[name](case)
        cases.append(case)
    return cases


def write_split(split: str, out_dir: Path) -> list[Case]:
    cases = build_split(split)
    if out_dir.exists():
        shutil.rmtree(out_dir)
    (out_dir / "cases").mkdir(parents=True)
    claims, policies, labels, meta = [], [], [], []
    for case in cases:
        folder = out_dir / "cases" / case.case_id
        folder.mkdir()
        for name, content in case.files.items():
            if isinstance(content, bytes):
                (folder / name).write_bytes(content)
            else:
                (folder / name).write_text(content, encoding="utf-8", newline="\n")
        policy_id = case.policy["policy_id"]
        if case.truth.get("unknown_policy"):
            policy_id = f"POL-{case.case_id}-UNKNOWN"
        claims.append(
            {
                "claim_id": case.claim_id,
                "policy_id": policy_id,
                "incident": {"date": case.incident_date.isoformat(), "type": case.incident_type, "description": case.description},
                "estimated_amount_eur": case.declared_amount,
                "attachments": [f"cases/{case.case_id}/{name}" for name in case.attachments],
                "reported_by": "policyholder",
            }
        )
        policies.append(case.policy)
        labels.append(case.label)
        meta.append(
            {
                "claim_id": case.claim_id,
                "template": case.template,
                "perturbation": case.perturbation,
                "truth": case.truth,
                "notes": case.notes,
            }
        )
    for name, data in [
        ("claims.json", claims),
        ("policies.json", policies),
        ("expected-results.json", labels),
        ("cases-meta.json", meta),
    ]:
        (out_dir / name).write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    return cases


def manifest(split_dir: Path) -> str:
    """sha256 of every file in the split, one ``<hash>  <path>`` line each."""
    lines = []
    for path in sorted(p for p in split_dir.rglob("*") if p.is_file() and p.name != MANIFEST):
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        lines.append(f"{digest}  {path.relative_to(split_dir).as_posix()}")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--force-heldout", action="store_true", help="rebuild the frozen held-out set")
    args = parser.parse_args(argv)

    cases = write_split("dev", EVAL_DIR / "dev")
    print(f"dev: {len(cases)} cases -> {EVAL_DIR / 'dev'}")

    heldout = EVAL_DIR / "heldout"
    if (heldout / MANIFEST).exists() and not args.force_heldout:
        print("heldout: frozen (MANIFEST.sha256 present), not rewritten")
        return 0
    cases = write_split("heldout", heldout)
    (heldout / MANIFEST).write_text(manifest(heldout), encoding="utf-8", newline="\n")
    print(f"heldout: {len(cases)} cases -> {heldout} (manifest written)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
