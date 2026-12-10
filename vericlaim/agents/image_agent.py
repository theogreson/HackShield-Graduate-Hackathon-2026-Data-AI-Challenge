"""Image agent v1: damage photos -> view, damaged zone and severity evidences.

v1 analyses the **pixels** of synthetic renderings (the starter SVGs and the eval sets),
never their text: an SVG is rasterized, then

1. **view**: a front or rear view is left-right symmetric, a side view is not. A side
   view is matched against the organizers' left-side reference and its mirror (red
   pixels and the caption band masked); otherwise amber tail-lights = rear, else front;
2. **damage**: red pixels (the damage marking; red has G ~ B, unlike amber lights)
   -> bounding box;
3. **zone**: the box centre, mapped onto the car layout of that view;
4. **severity**: the box area relative to the organizers' one labelled example
   (``damage-left-side.svg``, "moderate" in ``expected-evidence-store.json``):
   below 0.4x = minor, above 2.5x = major. The band is fixed a priori, not fitted.

The ``<title>``/``<desc>``/caption text, when present, is recorded only as a labelled
weak hint and compared with the pixel result; it never decides anything.

Limits (documented in the report): the pixel rules work on the synthetic rendering style
only. Real photos (.jpg/.png) go to the VehiDE damage model (``photo_model``, PLAN
Phase 6) when it is installed, and are recorded as ``extraction_failed`` otherwise,
never guessed. A model reading names the damage types it sees but no car part and no
severity, and its confidence is capped at ``MODEL_CONFIDENCE``, below the arbiter's
threshold: it informs the reviewer and never pays a claim on its own.
"""

from __future__ import annotations

import io
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

import numpy as np
from reportlab.graphics import renderPM
from svglib.svglib import svg2rlg

from vericlaim.agents import photo_model
from vericlaim.agents.base import AgentResult
from vericlaim.schemas import Attachment, AttachmentKind, Claim, ErrorState, Evidence, EvidenceStore, SourceType
from vericlaim.zones import normalize_zone

AGENT = "image_agent"
METHOD = "pixel_rules_v1"
# Confidence of a damage-model reading of a real photo. Below the arbiter's threshold (0.6)
# on purpose: the model's measured accuracy on VehiDE is far from what an automatic payout
# needs, so rule 5 sends such a claim to a person, with the model's findings attached.
MODEL_CONFIDENCE = 0.5
ROOT = Path(__file__).resolve().parents[2]
REFERENCE_SIDE = ROOT / "data/sample-claim/damage-left-side.svg"  # organizers' labelled "moderate" example

# Every measure is expressed on the 1200 x 700 drawing canvas, whatever the raster size.
CANVAS_W, CANVAS_H = 1200, 700
RENDER_DPI = 36  # 450 x 263 px for a 1200 x 700 drawing: enough for these measures, 4x faster
CAPTION_BAND = 150  # top rows hold captions/titles: ignored by the view matcher
# Mean |image - mirror| (sum of RGB, masked) above which the view is a side view.
# Front/rear drawings are symmetric (~0); the organizers' side reference scores ~22.
SIDE_ASYMMETRY = 8.0
AMBER_MIN_SHARE = 0.001  # amber share of the image above which a front/rear view is "rear"
MIN_RED_SHARE = 0.0005  # fewer red pixels than this = no damage marking
SEVERITY_BAND = (0.4, 2.5)  # area ratio vs the reference "moderate" box

# Car layout. Side views (front of the car on the left, as in the starter): x limits of
# front fender | front door | rear door | rear fender, from the reference's window pillars.
SIDE_X_LIMITS = (290, 630, 915)
SIDE_PARTS = ("fender", "door", "door", "fender")
SIDE_ENDS = ("front", "front", "rear", "rear")
BUMPER_TOP_Y = 440  # front/rear views: the bumper band starts here (hood/trunk above)


class Unreadable(Exception):
    pass


# --- pixels -----------------------------------------------------------------------


def _check_svg(path: Path) -> str:
    """Source of a well-formed SVG. A truncated file still renders partially with svglib,
    so well-formedness is checked first, to report it instead of analysing half an image."""
    data = path.read_bytes()
    if not data.strip():
        raise Unreadable("empty file")
    try:
        root = ET.fromstring(data)
    except ET.ParseError as exc:
        raise Unreadable(f"malformed or truncated SVG ({exc})") from exc
    if not root.tag.endswith("svg"):
        raise Unreadable(f"not an SVG document (root <{root.tag}>)")
    return data.decode("utf-8", errors="replace")


_TEXT_ELEMENTS = re.compile(r"<(title|desc|text)\b[^>]*>.*?</\1>", re.S | re.I)


def rasterize(path: Path) -> tuple[np.ndarray, str]:
    """RGB array of an SVG and its source text. Raises ``Unreadable``.

    Text elements are removed before rendering: the pixel analysis must not see the
    captions, and svglib's font lookup made each render ~15x slower (1.4 s -> 0.09 s).
    """
    source = _check_svg(path)
    try:
        drawing = svg2rlg(io.StringIO(_TEXT_ELEMENTS.sub("", source)))
        if drawing is None:
            raise Unreadable("SVG could not be converted")
        rgb = np.asarray(renderPM.drawToPIL(drawing, dpi=RENDER_DPI).convert("RGB")).astype(np.int16)
    except Unreadable:
        raise
    except Exception as exc:  # svglib/reportlab raise many types
        raise Unreadable(f"SVG could not be rendered ({type(exc).__name__})") from exc
    if rgb.size == 0 or rgb.std() < 2:
        raise Unreadable("blank image")
    return rgb, source


def red_mask(rgb: np.ndarray) -> np.ndarray:
    """Damage-marking red. Amber lights also have R >> B, but their G is far above B."""
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    return (r > 150) & (r - g > 80) & (np.abs(g - b) < 40)


def amber_mask(rgb: np.ndarray) -> np.ndarray:
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    return (r > 180) & (g > 120) & (g < 200) & (b < 110) & (r - b > 90)


def _rows(rgb: np.ndarray, y0: int, y1: int) -> slice:
    scale = rgb.shape[0] / CANVAS_H
    return slice(int(y0 * scale), int(y1 * scale))


def red_box(rgb: np.ndarray) -> tuple[float, float, float, float] | None:
    """Bounding box of the red marking in canvas units, or None."""
    mask = red_mask(rgb)
    if mask.mean() < MIN_RED_SHARE:
        return None
    ys, xs = np.nonzero(mask)
    sx, sy = CANVAS_W / rgb.shape[1], CANVAS_H / rgb.shape[0]
    return xs.min() * sx, ys.min() * sy, (xs.max() + 1) * sx, (ys.max() + 1) * sy


def _area(box: tuple[float, float, float, float]) -> float:
    return (box[2] - box[0]) * (box[3] - box[1])


@lru_cache(maxsize=1)
def _reference() -> tuple[np.ndarray, float]:
    """Organizers' left-side image (view template) and the area of its 'moderate' box."""
    rgb, _ = rasterize(REFERENCE_SIDE)
    box = red_box(rgb)
    assert box is not None, "the reference image must contain its damage marking"
    return rgb, _area(box)


# --- view ---------------------------------------------------------------------------


@dataclass
class View:
    name: str  # side_left | side_right | front | rear
    confidence: float
    evidence: dict[str, float]


def _masked_diff(a: np.ndarray, b: np.ndarray, keep: np.ndarray) -> float:
    return float(np.abs(a - b).sum(-1)[keep].mean())


def asymmetry(rgb: np.ndarray) -> float:
    """Mean difference between the image and its mirror, red marking and captions masked."""
    keep = ~(red_mask(rgb) | red_mask(rgb[:, ::-1]))
    keep[_rows(rgb, 0, CAPTION_BAND)] = False
    return _masked_diff(rgb, rgb[:, ::-1], keep)


def classify_view(rgb: np.ndarray) -> View:
    asym = asymmetry(rgb)
    if asym >= SIDE_ASYMMETRY:
        ref, _ = _reference()
        if ref.shape != rgb.shape:  # rendered at another size: compare on the reference grid
            from PIL import Image

            rgb_cmp = np.asarray(Image.fromarray(rgb.astype(np.uint8)).resize(ref.shape[1::-1])).astype(np.int16)
        else:
            rgb_cmp = rgb
        keep = ~(red_mask(rgb_cmp) | red_mask(ref) | red_mask(ref[:, ::-1]))
        keep[_rows(ref, 0, CAPTION_BAND)] = False
        diff_left = _masked_diff(rgb_cmp, ref, keep)
        diff_right = _masked_diff(rgb_cmp, ref[:, ::-1], keep)
        name = "side_left" if diff_left <= diff_right else "side_right"
        best, other = sorted((diff_left, diff_right))
        confidence = 0.95 if other > 2 * best + 1 else 0.6
        return View(name, confidence, {"asymmetry": round(asym, 2),
                                       "diff_left": round(diff_left, 2), "diff_right": round(diff_right, 2)})
    amber_share = float(amber_mask(rgb).mean())
    name = "rear" if amber_share >= AMBER_MIN_SHARE else "front"
    clear = amber_share >= 3 * AMBER_MIN_SHARE or amber_share == 0
    confidence = 0.9 if clear and asym < SIDE_ASYMMETRY / 2 else 0.6
    return View(name, confidence, {"asymmetry": round(asym, 2), "amber_share": round(amber_share, 5)})


# --- zone and severity -----------------------------------------------------------------


def zone_of(view: str, cx: float, cy: float) -> str:
    if view.startswith("side"):
        side = "left" if view == "side_left" else "right"
        x = cx if view == "side_left" else CANVAS_W - cx  # right views are drawn mirrored
        i = sum(x >= limit for limit in SIDE_X_LIMITS)
        return f"{SIDE_ENDS[i]}_{side}_{SIDE_PARTS[i]}"
    if view == "front":
        return "front_bumper" if cy >= BUMPER_TOP_Y else "hood"
    return "rear_bumper" if cy >= BUMPER_TOP_Y else "trunk"


def severity_of(area: float) -> tuple[str, float]:
    _, reference_area = _reference()
    ratio = area / reference_area
    low, high = SEVERITY_BAND
    return ("minor" if ratio < low else "major" if ratio > high else "moderate"), ratio


# --- weak text hint -------------------------------------------------------------------


_HINT_TEXT = re.compile(r"<(title|desc|text)\b[^>]*>(.*?)</\1>", re.S | re.I)  # same elements, content captured
_HINT_ZONE = re.compile(r"(?:zone rouge sur|zone a analyser\s*:)\s*([^.<]+)", re.I)
_HINT_INTACT = re.compile(r"intacte|aucun dommage", re.I)


def read_hint(source: str) -> dict[str, Any] | None:
    """Text embedded in the SVG (title/desc/caption). Recorded, never decisive."""
    texts = [" ".join(t.split()) for _, t in _HINT_TEXT.findall(source)]
    if not texts:
        return None
    joined = " | ".join(texts)
    zone = None
    if m := _HINT_ZONE.search(joined):
        zone = normalize_zone(m.group(1))
    damaged = None if (zone is None and not _HINT_INTACT.search(joined)) else zone is not None
    return {"text": joined[:300], "zone": zone, "damaged": damaged}


# --- agent ------------------------------------------------------------------------------


def analyse(path: Path) -> dict[str, Any]:
    """Pixel analysis of one image. Raises ``Unreadable``."""
    rgb, source = rasterize(path)
    view = classify_view(rgb)
    box = red_box(rgb)
    out: dict[str, Any] = {"method": METHOD, "view": view.name, "view_confidence": view.confidence,
                           "view_features": view.evidence}
    if box is None:
        out |= {"damage_found": False, "zone": None, "zones": [], "severity": "none"}
    else:
        cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
        severity, ratio = severity_of(_area(box))
        zone = zone_of(view.name, cx, cy)
        out |= {"damage_found": True, "zone": zone, "zones": [zone], "severity": severity,
                "area_vs_reference": round(float(ratio), 3), "box": [int(round(float(v))) for v in box]}
    hint = read_hint(source)
    if hint:
        agrees = (hint["damaged"] is None or hint["damaged"] == out["damage_found"]) and (
            hint["zone"] is None or hint["zone"] == out["zone"])
        out["hint"] = hint | {"agrees_with_pixels": agrees}
    return out


def _slug(att: Attachment) -> str:
    return re.sub(r"[^a-z0-9]+", "-", Path(att.ref).stem.lower()).strip("-") or "image"


def _describe(name: str, a: dict[str, Any]) -> str:
    if not a["damage_found"]:
        return f"Image {name} ({a['view']} view): no visible damage marking."
    return (f"Image {name} ({a['view']} view): damage on {a['zone']}, severity {a['severity']} "
            f"(area {a['area_vs_reference']}x the reference moderate damage).")


def _evidence_id(att: Attachment, used: set[str], store: EvidenceStore) -> str:
    slug, n = _slug(att), 2
    evidence_id = f"ev-image-{slug}"
    while evidence_id in used or store.has(evidence_id):
        evidence_id, n = f"ev-image-{slug}-{n}", n + 1
    used.add(evidence_id)
    return evidence_id


# --- real photos: the damage model ------------------------------------------------------


def photo_attributes(reading: photo_model.Reading) -> dict[str, Any]:
    return {
        "method": photo_model.METHOD,
        # None, not False: the model missing a damage is not proof that the car is intact.
        "damage_found": True if reading.detections else None,
        "damage_types": list(dict.fromkeys(d.damage for d in reading.detections)),
        "detections": [{"damage": d.damage, "confidence": d.confidence, "box": list(d.box),
                        "area_share": d.area_share} for d in reading.detections],
        "damaged_area_share": reading.damaged_area_share,
        "min_confidence": photo_model.MIN_CONFIDENCE,
        "photo_size": list(reading.size),
        # VehiDE labels damage types, not car parts, and an outline is not a validated severity.
        "zone": None, "zones": [], "severity": None,
    }


def _describe_photo(name: str, a: dict[str, Any]) -> str:
    if not a["damage_found"]:
        return (f"Photo {name} (damage model): no damage found at confidence {a['min_confidence']:g} or more; "
                "the model can miss damage, so this does not show the car is intact.")
    found = ", ".join(f"{d['damage'].replace('_', ' ')} {d['confidence']:.2f}" for d in a["detections"][:5])
    return (f"Photo {name} (damage model): {found}; outlines cover {100 * a['damaged_area_share']:.1f} % of "
            "the photo. The model does not locate the car part or rate severity.")


def _read_photo(att: Attachment, store: EvidenceStore, result: AgentResult, used: set[str]) -> None:
    """A real photo: read by the damage model when it is available, never guessed."""
    if reason := photo_model.unavailable_reason():
        store.add_error(ErrorState.EXTRACTION_FAILED, AGENT,
                        f"image {att.ref}: real photos are read by the VehiDE damage model (Phase 6), "
                        f"but {reason}", att.ref)
        result.failed = True
        return
    try:
        reading = photo_model.read(Path(att.path))
    except photo_model.Unreadable as exc:
        store.add_error(ErrorState.LOW_QUALITY, AGENT, f"image {att.ref} unusable: {exc}", att.ref)
        result.failed = True
        return
    except Exception as exc:  # the model itself failed: record it, do not guess
        store.add_error(ErrorState.EXTRACTION_FAILED, AGENT,
                        f"image {att.ref}: the damage model failed ({type(exc).__name__}: {exc})", att.ref)
        result.failed = True
        return
    a = photo_attributes(reading)
    result.evidences.append(store.add(Evidence(
        evidence_id=_evidence_id(att, used, store),
        source_type=SourceType.IMAGE,
        source_ref=f"{att.ref}#damage-model",
        claim=_describe_photo(Path(att.ref).name, a),
        confidence=MODEL_CONFIDENCE,
        attributes=a,
    )))


def run(claim: Claim, store: EvidenceStore) -> AgentResult:
    result = AgentResult(AGENT)
    used: set[str] = set()
    for att in claim.attachments_of(AttachmentKind.IMAGE):
        path = Path(att.path)
        if path.suffix.lower() != ".svg":
            _read_photo(att, store, result, used)
            continue
        try:
            a = analyse(path)
        except (Unreadable, OSError) as exc:
            store.add_error(ErrorState.LOW_QUALITY, AGENT, f"image {att.ref} unusable: {exc}", att.ref)
            result.failed = True
            continue

        confidence = a["view_confidence"] if a["damage_found"] else min(a["view_confidence"], 0.85)
        if a.get("hint", {}).get("agrees_with_pixels") is False:
            confidence = min(confidence, 0.6)  # text and pixels disagree: flag it, keep the pixel result
        name = Path(att.ref).name
        result.evidences.append(store.add(Evidence(
            evidence_id=_evidence_id(att, used, store),
            source_type=SourceType.IMAGE,
            source_ref=f"{att.ref}#{a['zone'] or a['view']}",
            claim=_describe(name, a),
            confidence=round(confidence, 2),
            attributes=a,
        )))
    return result
