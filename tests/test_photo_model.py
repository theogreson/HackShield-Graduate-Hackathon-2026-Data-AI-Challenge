"""Real photos and the VehiDE damage model (Phase 6).

The model is stubbed, so these tests need neither ultralytics nor the weights. The last
test runs the real model when both are present. The rest of the suite runs with the
model switched off (conftest.py).
"""

import importlib.util
import json
from pathlib import Path

import jsonschema
import numpy as np
import pytest
from PIL import Image

from vericlaim import arbiter, orchestrator
from vericlaim.agents import image_agent, photo_model
from vericlaim.agents.photo_model import Detection, Reading
from vericlaim.perturbations import _base, _copy_data
from vericlaim.schemas import Attachment, AttachmentKind, Claim, ErrorState, EvidenceStore, Route, SourceType

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = json.loads((ROOT / "contracts/evidence-store.schema.json").read_text(encoding="utf-8"))
DENT = Detection("dent", 0.81, (0.1, 0.2, 0.5, 0.6), 0.06)
SCRATCH = Detection("scratch", 0.42, (0.4, 0.3, 0.7, 0.5), 0.02)
INVENTED = {"zone_mismatch", "damage_not_visible", "severity_overstated", "severity_understated"}


def noise_photo(path: Path, width: int = 160, height: int = 120) -> Path:
    rng = np.random.default_rng(0)
    Image.fromarray(rng.integers(0, 256, (height, width, 3), dtype=np.uint8)).save(path)
    return path


@pytest.fixture
def model(monkeypatch):
    """Switch a stubbed model on. Call it with the detections it should 'see'."""
    def sees(*detections: Detection, area: float = 0.07) -> None:
        monkeypatch.setattr(photo_model, "unavailable_reason", lambda: None)
        monkeypatch.setattr(photo_model, "predict",
                            lambda img: Reading(list(detections), area if detections else 0.0, img.size))
    return sees


def read_one(path: Path):
    att = Attachment(ref=path.name, path=str(path), kind=AttachmentKind.IMAGE, exists=True)
    claim = Claim(claim_id="CLM-TEST", source_format="sample", source_ref="claim.json", attachments=[att])
    store = EvidenceStore(claim_id=claim.claim_id)
    return store, image_agent.run(claim, store)


def run_sample_with_photo(tmp_path: Path) -> orchestrator.RunResult:
    """CLM-SYN-001 (covered, automatic, 1550 EUR) with its damage photo replaced by a JPEG."""
    data = _copy_data(tmp_path)
    noise_photo(data / "sample-claim/photo.jpg")
    claims_file = data / "synthetic-dataset/claims.json"
    claims = json.loads(claims_file.read_text(encoding="utf-8"))
    claims[0]["attachments"][0] = "../sample-claim/photo.jpg"
    claims_file.write_text(json.dumps(claims), encoding="utf-8")
    return orchestrator.run(_base(data))


def signal_ids(run: orchestrator.RunResult) -> set[str]:
    return {s.id for s in run.store.fraud.signal_details}


def test_model_confidence_is_below_the_arbiter_threshold():
    assert image_agent.MODEL_CONFIDENCE < arbiter.CONFIDENCE_THRESHOLD


def test_without_the_model_a_real_photo_is_not_guessed(tmp_path):
    store, result = read_one(noise_photo(tmp_path / "photo.jpg"))
    assert result.failed and store.evidences == []
    error = store.error_states[0]
    assert error.state is ErrorState.EXTRACTION_FAILED and photo_model.SWITCH in error.message


def test_a_model_reading_becomes_capped_evidence(tmp_path, model):
    model(DENT, SCRATCH)
    store, result = read_one(noise_photo(tmp_path / "photo.jpg"))
    assert not result.failed and not store.error_states
    ev = store.by_source(SourceType.IMAGE)[0]
    a = ev.attributes
    assert ev.confidence == image_agent.MODEL_CONFIDENCE
    assert (a["method"], a["damage_found"], a["damage_types"]) == (photo_model.METHOD, True, ["dent", "scratch"])
    assert (a["zone"], a["zones"], a["severity"]) == (None, [], None)
    assert "dent 0.81, scratch 0.42" in ev.claim and "7.0 %" in ev.claim
    data = store.to_contract_dict() | {"fraud": {"score": 0, "signals": []},
                                       "consistency": {"status": "consistent", "issues": []}}
    jsonschema.validate(data, SCHEMA)


def test_nothing_found_is_not_proof_of_an_intact_car(tmp_path, model):
    model()
    store, _ = read_one(noise_photo(tmp_path / "photo.jpg"))
    ev = store.by_source(SourceType.IMAGE)[0]
    assert ev.attributes["damage_found"] is None and "can miss damage" in ev.claim


def test_a_photo_read_by_the_model_never_pays(tmp_path, model):
    model(DENT, SCRATCH)
    run = run_sample_with_photo(tmp_path)
    d = run.decision
    assert (d.rule, d.route, d.eligible_amount_eur) == (5, Route.HUMAN_REVIEW, None)
    assert "ev-image-photo" in d.citations and d.confidence <= image_agent.MODEL_CONFIDENCE
    assert not signal_ids(run) & INVENTED  # no zone or severity contradiction from a reading without either


def test_nothing_found_on_a_real_photo_raises_no_signal(tmp_path, model):
    model()
    run = run_sample_with_photo(tmp_path)
    d = run.decision
    assert (d.rule, d.route) == (5, Route.HUMAN_REVIEW)
    assert "no photo shows the damage" in d.explanation
    assert not signal_ids(run) & INVENTED


@pytest.mark.parametrize("content", [b"", b"not a jpeg at all"])
def test_broken_photo_is_low_quality(tmp_path, model, content):
    model(DENT)
    bad = tmp_path / "photo.jpg"
    bad.write_bytes(content)
    store, result = read_one(bad)
    assert result.failed and store.evidences == []
    assert store.error_states[0].state is ErrorState.LOW_QUALITY
    assert "not a readable image" in store.error_states[0].message


def test_blank_or_tiny_photo_is_low_quality(tmp_path, model):
    model(DENT)
    blank = tmp_path / "blank.jpg"
    Image.new("RGB", (640, 400), (120, 120, 120)).save(blank)
    tiny = noise_photo(tmp_path / "tiny.png", 20, 20)
    for path, reason in ((blank, "blank image"), (tiny, "too small")):
        store, result = read_one(path)
        assert result.failed and store.error_states[0].state is ErrorState.LOW_QUALITY
        assert reason in store.error_states[0].message


def test_a_model_failure_is_recorded_not_guessed(tmp_path, monkeypatch):
    def broken(img):
        raise RuntimeError("weights do not match")

    monkeypatch.setattr(photo_model, "unavailable_reason", lambda: None)
    monkeypatch.setattr(photo_model, "predict", broken)
    store, result = read_one(noise_photo(tmp_path / "photo.jpg"))
    assert result.failed and store.evidences == []
    assert store.error_states[0].state is ErrorState.EXTRACTION_FAILED
    assert "damage model failed" in store.error_states[0].message


def test_exif_rotation_is_applied(tmp_path):
    path = tmp_path / "phone.jpg"
    exif = Image.Exif()
    exif[0x0112] = 6  # stored sideways, shown rotated
    with Image.open(noise_photo(tmp_path / "raw.png", 200, 100)) as raw:
        raw.save(path, exif=exif.tobytes())
    assert photo_model.load_photo(path).size == (100, 200)


@pytest.mark.skipif(importlib.util.find_spec("ultralytics") is None or not photo_model.WEIGHTS.exists(),
                    reason="optional damage model not installed")
def test_the_real_model_reads_a_photo(tmp_path, monkeypatch):
    monkeypatch.delenv(photo_model.SWITCH, raising=False)
    assert photo_model.unavailable_reason() is None
    reading = photo_model.read(noise_photo(tmp_path / "photo.jpg"))
    names = {"scratch", "dent", "tear", "missing_part", "broken_lamp", "puncture", "broken_glass"}
    assert all(d.damage in names and photo_model.MIN_CONFIDENCE <= d.confidence <= 1 for d in reading.detections)
    assert 0 <= reading.damaged_area_share <= 1 and reading.size == (160, 120)
