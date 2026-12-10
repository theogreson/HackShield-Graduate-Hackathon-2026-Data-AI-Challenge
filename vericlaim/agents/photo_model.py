"""Damage model for real photos (PLAN Phase 6): YOLOv8n-seg trained on VehiDE.

The image agent's pixel rules read only the synthetic renderings. A real photo
(.jpg/.png) is read by this model when it is available:

- ``ultralytics`` is installed (optional: it brings PyTorch, so it is not in
  requirements.txt), and
- the weights are in ``models/vehide-yolov8n-seg.pt``.

Training and test numbers: ``models/vehide_train.ipynb`` and ``results/vehide/metrics.json``.

The model names and outlines damage (scratch, dent, tear, missing part, broken lamp,
puncture, broken glass). It does not say which car part is hit (VehiDE labels damage,
not parts), and an outline is not a validated severity. So the image agent records no
zone and no severity for a real photo, and caps its confidence below the arbiter's
threshold: a model reading informs the reviewer, it never pays a claim on its own.
"""

from __future__ import annotations

import importlib.util
import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps

ROOT = Path(__file__).resolve().parents[2]
WEIGHTS = ROOT / "models" / "vehide-yolov8n-seg.pt"
METHOD = "vehide_yolov8n_seg"
IMGSZ = 640  # the training resolution
MIN_CONFIDENCE = 0.25  # Ultralytics' default operating point, fixed before training
SWITCH = "VERICLAIM_PHOTO_MODEL"  # "off": run without the model (the tests do, for identical results)


class Unreadable(Exception):
    pass


@dataclass(frozen=True)
class Detection:
    damage: str
    confidence: float
    box: tuple[float, float, float, float]  # x1, y1, x2, y2 as fractions of the photo
    area_share: float  # share of the photo inside this outline


@dataclass(frozen=True)
class Reading:
    detections: list[Detection]  # highest confidence first
    damaged_area_share: float  # union of all outlines
    size: tuple[int, int]  # width, height, EXIF rotation applied


def unavailable_reason() -> str | None:
    """Why the model cannot run here, or None when it can."""
    if os.environ.get(SWITCH, "").strip().lower() in {"off", "0", "false", "no"}:
        return f"it is switched off ({SWITCH}=off)"
    if importlib.util.find_spec("ultralytics") is None:
        return "it is not installed (optional: pip install ultralytics)"
    if not WEIGHTS.exists():
        return f"its weights are missing ({WEIGHTS.relative_to(ROOT).as_posix()})"
    return None


def load_photo(path: Path) -> Image.Image:
    """The photo as a person sees it (EXIF rotation applied), in RGB. Raises ``Unreadable``."""
    try:
        with Image.open(path) as im:
            im.load()
            photo = ImageOps.exif_transpose(im).convert("RGB")
    except Exception as exc:  # Pillow raises many types for broken files
        raise Unreadable(f"not a readable image ({type(exc).__name__})") from exc
    if min(photo.size) < 32:
        raise Unreadable(f"image too small ({photo.size[0]}x{photo.size[1]} px)")
    if np.asarray(photo).std() < 2:
        raise Unreadable("blank image")
    return photo


@lru_cache(maxsize=1)
def _model():
    from ultralytics import YOLO  # imported only when a real photo arrives

    return YOLO(str(WEIGHTS), task="segment")


def predict(photo: Image.Image) -> Reading:
    """Run the model on one photo, on the CPU."""
    result = _model().predict(photo, imgsz=IMGSZ, conf=MIN_CONFIDENCE, device="cpu", verbose=False)[0]
    size = photo.size
    if result.boxes is None or len(result.boxes) == 0:
        return Reading([], 0.0, size)
    boxes = result.boxes.xyxyn.cpu().numpy()
    confs = result.boxes.conf.cpu().numpy()
    classes = result.boxes.cls.cpu().numpy().astype(int)
    masks = result.masks.data.cpu().numpy() > 0.5 if result.masks is not None else None
    detections = []
    for i in np.argsort(-confs, kind="stable"):
        x1, y1, x2, y2 = (float(v) for v in boxes[i])
        share = float(masks[i].mean()) if masks is not None else (x2 - x1) * (y2 - y1)
        detections.append(Detection(str(result.names[int(classes[i])]), round(float(confs[i]), 3),
                                    (round(x1, 4), round(y1, 4), round(x2, 4), round(y2, 4)), round(share, 4)))
    union = float(masks.any(axis=0).mean()) if masks is not None else min(1.0, sum(d.area_share for d in detections))
    return Reading(detections, round(union, 4), size)


def read(path: Path) -> Reading:
    """Load and read one photo. Raises ``Unreadable`` for a broken, tiny or blank image."""
    return predict(load_photo(path))
