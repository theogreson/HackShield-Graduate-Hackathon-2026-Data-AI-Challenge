"""Canonical damage-zone vocabulary (design decision 7).

Claims are in English; the repair estimate and image text are in French. Every
zone is normalized to one canonical id, and each canonical zone belongs to one
or more body regions (front / rear / left / right / roof). Two zones are
compared by region, so "aile avant gauche + portiere avant gauche" in the
estimate and "door" in the image still count as consistent.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Literal

Region = Literal["front", "rear", "left", "right", "roof"]
Relation = Literal["same", "overlap", "disjoint", "unknown"]

# canonical zone -> body regions it belongs to
ZONES: dict[str, frozenset[str]] = {
    # generic areas (used when the text gives no specific part)
    "front": frozenset({"front"}),
    "rear": frozenset({"rear"}),
    "left_side": frozenset({"left"}),
    "right_side": frozenset({"right"}),
    # front
    "front_bumper": frozenset({"front"}),
    "hood": frozenset({"front"}),
    "windshield": frozenset({"front"}),
    "front_left_fender": frozenset({"front", "left"}),
    "front_right_fender": frozenset({"front", "right"}),
    "front_left_light": frozenset({"front", "left"}),
    "front_right_light": frozenset({"front", "right"}),
    # sides
    "front_left_door": frozenset({"left"}),
    "rear_left_door": frozenset({"left"}),
    "front_right_door": frozenset({"right"}),
    "rear_right_door": frozenset({"right"}),
    "left_mirror": frozenset({"left"}),
    "right_mirror": frozenset({"right"}),
    # rear
    "rear_bumper": frozenset({"rear"}),
    "trunk": frozenset({"rear"}),
    "rear_window": frozenset({"rear"}),
    "rear_left_fender": frozenset({"rear", "left"}),
    "rear_right_fender": frozenset({"rear", "right"}),
    "rear_left_light": frozenset({"rear", "left"}),
    "rear_right_light": frozenset({"rear", "right"}),
    # top
    "roof": frozenset({"roof"}),
}

# Multi-word phrases first (after accent stripping and lowercasing).
_PHRASES = [
    (r"\bpare ?chocs?\b|\bparechocs?\b|\bbumper\b", " BUMPER "),
    (r"\bpare ?brise\b|\bparebrise\b|\bwind(shield|screen)\b", " WINDSHIELD "),
    (r"\blunette arriere\b|\brear (window|windscreen)\b|\bback window\b", " REARWINDOW "),
    (r"\bfeux? arriere\b|\btail ?lights?\b|\brear lights?\b", " TAILLIGHT "),
    (r"\bquarter panel\b|\bquarter\b", " QUARTER "),
]

_PART_WORDS = {
    "DOOR": {"porte", "portes", "portiere", "portieres", "door", "doors"},
    "FENDER": {"aile", "ailes", "fender", "fenders", "wing", "wings"},
    "HOOD": {"capot", "hood", "bonnet"},
    "TRUNK": {"coffre", "hayon", "trunk", "boot", "tailgate"},
    "ROOF": {"toit", "pavillon", "roof"},
    "MIRROR": {"retroviseur", "retroviseurs", "mirror", "mirrors"},
    "HEADLIGHT": {"phare", "phares", "headlight", "headlights", "headlamp"},
    "BUMPER": {"BUMPER"},
    "WINDSHIELD": {"WINDSHIELD"},
    "REARWINDOW": {"REARWINDOW"},
    "TAILLIGHT": {"TAILLIGHT"},
    "QUARTER": {"QUARTER"},
}
_WORD_TO_PART = {w: part for part, words in _PART_WORDS.items() for w in words}

_FRONT = {"avant", "front", "frontal", "frontale"}
_REAR = {"arriere", "rear", "back"}
_LEFT = {"gauche", "left"}
_RIGHT = {"droite", "droit", "right"}

_SPLIT = re.compile(r"\s*(?:,|;|\+|/|&|\bet\b|\band\b)\s*")


def _clean(text: str) -> str:
    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if not unicodedata.combining(c)).lower()
    text = re.sub(r"[^a-z0-9]+", " ", text)
    for pattern, repl in _PHRASES:
        text = re.sub(pattern, repl, text)
    return " ".join(text.split())


def _positions(tokens: list[str]) -> tuple[str | None, str | None]:
    fr = "front" if _FRONT & set(tokens) else ("rear" if _REAR & set(tokens) else None)
    side = "left" if _LEFT & set(tokens) else ("right" if _RIGHT & set(tokens) else None)
    return fr, side


def _zone_from(part: str | None, fr: str | None, side: str | None) -> str | None:
    if part is None:
        if side:
            return f"{side}_side"
        return fr  # "front", "rear" or None
    if part == "BUMPER":
        return "rear_bumper" if fr == "rear" else "front_bumper"
    if part == "HOOD":
        return "hood"
    if part == "TRUNK":
        return "trunk"
    if part == "ROOF":
        return "roof"
    if part == "WINDSHIELD":
        return "windshield"
    if part == "REARWINDOW":
        return "rear_window"
    if part == "DOOR":
        if side is None:
            return None
        return f"{fr or 'front'}_{side}_door" if fr else f"{side}_side"
    if part in ("FENDER", "QUARTER"):
        end = "rear" if (part == "QUARTER" or fr == "rear") else "front"
        return f"{end}_{side}_fender" if side else end
    if part == "MIRROR":
        return f"{side}_mirror" if side else None
    if part == "HEADLIGHT":
        return f"front_{side}_light" if side else "front"
    if part == "TAILLIGHT":
        return f"rear_{side}_light" if side else "rear"
    return None


def normalize_zone(text: str, default_fr: str | None = None, default_side: str | None = None) -> str | None:
    """Map one zone phrase (FR or EN) to a canonical zone id, or None if unknown.

    >>> normalize_zone("portiere avant gauche")
    'front_left_door'
    >>> normalize_zone("Pare-chocs avant")
    'front_bumper'
    """
    if not text:
        return None
    if text in ZONES:
        return text
    tokens = _clean(text).split()
    part = next((_WORD_TO_PART[t] for t in tokens if t in _WORD_TO_PART), None)
    fr, side = _positions(tokens)
    return _zone_from(part, fr or default_fr, side or default_side)


def parse_zones(text: str) -> list[str]:
    """Split a phrase listing several zones and normalize each one.

    A segment with no position inherits it from the whole phrase, so
    "aile et portiere avant gauche" gives both left-front parts.

    >>> parse_zones("aile avant gauche et portiere avant gauche")
    ['front_left_fender', 'front_left_door']
    """
    if not text:
        return []
    cleaned = unicodedata.normalize("NFKD", text)
    cleaned = "".join(c for c in cleaned if not unicodedata.combining(c)).lower()
    fr, side = _positions(_clean(text).split())
    zones: list[str] = []
    for segment in _SPLIT.split(cleaned):
        zone = normalize_zone(segment, fr, side)
        if zone and zone not in zones:
            zones.append(zone)
    return zones


def regions(zone: str) -> frozenset[str]:
    return ZONES.get(zone, frozenset())


def zone_relation(a: str | None, b: str | None) -> Relation:
    """'same' zone, 'overlap' (shared body region), 'disjoint', or 'unknown'."""
    if not a or not b or a not in ZONES or b not in ZONES:
        return "unknown"
    if a == b:
        return "same"
    return "overlap" if ZONES[a] & ZONES[b] else "disjoint"


_RANK = {"same": 3, "overlap": 2, "disjoint": 1, "unknown": 0}


def best_relation(zones_a: list[str], zones_b: list[str]) -> Relation:
    """Strongest relation between any zone of A and any zone of B."""
    best: Relation = "unknown"
    for a in zones_a:
        for b in zones_b:
            rel = zone_relation(a, b)
            if _RANK[rel] > _RANK[best]:
                best = rel
    return best


def zones_compatible(zones_a: list[str], zones_b: list[str]) -> bool:
    """True when the two zone lists describe the same area of the car."""
    return best_relation(zones_a, zones_b) in ("same", "overlap")
