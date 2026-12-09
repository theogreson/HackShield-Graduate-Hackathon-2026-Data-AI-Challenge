import json
import re
import shutil
from pathlib import Path

import jsonschema
import pytest

from vericlaim.agents import image_agent
from vericlaim.agents.image_agent import Unreadable, analyse, severity_of
from vericlaim.ingest import load_claim, load_claims
from vericlaim.schemas import Attachment, AttachmentKind, Claim, ErrorState, EvidenceStore, SourceType

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "data/sample-claim"
SCHEMA = json.loads((ROOT / "contracts/evidence-store.schema.json").read_text(encoding="utf-8"))


def claim_with_images(tmp_path, *paths):
    atts = [Attachment(ref=Path(p).name, path=str(p), kind=AttachmentKind.IMAGE, exists=True) for p in paths]
    return Claim(claim_id="CLM-TEST", source_format="sample", source_ref="claim.json", attachments=atts)


def run(claim):
    store = EvidenceStore(claim_id=claim.claim_id)
    result = image_agent.run(claim, store)
    return store, result


# --- the organizers' three images ------------------------------------------------------


@pytest.mark.parametrize("name, view, zone, severity", [
    ("damage-left-side.svg", "side_left", "front_left_door", "moderate"),
    ("damage-front-bumper.svg", "front", None, "none"),
    ("damage-rear-view.svg", "rear", None, "none"),
])
def test_starter_images(name, view, zone, severity):
    a = analyse(SAMPLE / name)
    assert (a["view"], a["zone"], a["severity"]) == (view, zone, severity)
    assert a["hint"]["agrees_with_pixels"] is True


def test_reference_moderate_box_is_the_calibration_point():
    assert analyse(SAMPLE / "damage-left-side.svg")["area_vs_reference"] == 1.0


@pytest.mark.parametrize("factor, expected", [(0.2, "minor"), (0.5, "moderate"), (2.0, "moderate"), (3.0, "major")])
def test_severity_band(factor, expected):
    _, reference_area = image_agent._reference()
    assert severity_of(reference_area * factor)[0] == expected


# --- pixels decide, text is only a hint ---------------------------------------------------


def _strip_text(svg: str) -> str:
    return re.sub(r"<(title|desc|text)\b[^>]*>.*?</\1>", "", svg, flags=re.S)


def test_result_is_the_same_without_any_text(tmp_path):
    bare = tmp_path / "bare.svg"
    bare.write_text(_strip_text((SAMPLE / "damage-left-side.svg").read_text(encoding="utf-8")), encoding="utf-8")
    a = analyse(bare)
    assert (a["view"], a["zone"], a["severity"]) == ("side_left", "front_left_door", "moderate")
    assert "hint" not in a


def test_a_lying_caption_is_flagged_but_does_not_change_the_result(tmp_path):
    svg = (SAMPLE / "damage-left-side.svg").read_text(encoding="utf-8")
    lying = tmp_path / "lying.svg"
    lying.write_text(svg.replace("la portiere avant gauche", "le pare-chocs avant"), encoding="utf-8")
    store, _ = run(claim_with_images(tmp_path, lying))
    ev = store.evidences[0]
    assert ev.attributes["zone"] == "front_left_door"  # pixels win
    assert ev.attributes["hint"]["zone"] == "front_bumper"
    assert ev.attributes["hint"]["agrees_with_pixels"] is False
    assert ev.confidence <= 0.6


# --- dev set: every image against its ground truth --------------------------------------


def _dev_images():
    meta = json.loads((ROOT / "eval/dev/cases-meta.json").read_text(encoding="utf-8"))
    return [(ROOT / "eval/dev/cases" / m["claim_id"][4:] / name, truth)
            for m in meta for name, truth in (m["truth"].get("images") or {}).items()]


@pytest.mark.parametrize("path, truth", _dev_images(), ids=lambda x: x.parent.name + "/" + x.name
                         if isinstance(x, Path) else "")
def test_dev_images_match_ground_truth(path, truth):
    a = analyse(path)
    assert (a["view"], a["zone"], a["severity"]) == (truth["view"], truth["zone"], truth["severity"])


# --- the agent on claims -----------------------------------------------------------------


def test_synthetic_cases_write_image_evidence():
    results = {r.claim.claim_id: r for r in load_claims(ROOT / "data/synthetic-dataset")}
    store = results["CLM-SYN-001"].new_store()
    image_agent.run(results["CLM-SYN-001"].claim, store)
    ev = store.get("ev-image-damage-left-side")
    assert ev.source_type is SourceType.IMAGE
    assert ev.source_ref == "../sample-claim/damage-left-side.svg#front_left_door"
    assert ev.attributes["zones"] == ["front_left_door"] and ev.attributes["severity"] == "moderate"

    store = results["CLM-SYN-002"].new_store()
    image_agent.run(results["CLM-SYN-002"].claim, store)
    ev = store.get("ev-image-damage-front-bumper")
    assert ev.attributes["damage_found"] is False and ev.attributes["zones"] == []


def test_sample_claim_three_images_and_schema():
    result = load_claim(SAMPLE)
    store = result.new_store()
    res = image_agent.run(result.claim, store)
    assert [e.evidence_id for e in res.evidences] == [
        "ev-image-damage-left-side", "ev-image-damage-front-bumper", "ev-image-damage-rear-view"]
    data = store.to_contract_dict() | {"fraud": {"score": 0, "signals": []},
                                       "consistency": {"status": "consistent", "issues": []}}
    jsonschema.validate(data, SCHEMA)


def test_same_file_name_twice_gets_unique_ids(tmp_path):
    (tmp_path / "a").mkdir(), (tmp_path / "b").mkdir()
    for d in ("a", "b"):
        shutil.copy(SAMPLE / "damage-left-side.svg", tmp_path / d / "photo.svg")
    store, _ = run(claim_with_images(tmp_path, tmp_path / "a/photo.svg", tmp_path / "b/photo.svg"))
    assert [e.evidence_id for e in store.evidences] == ["ev-image-photo", "ev-image-photo-2"]


# --- degraded inputs: observable errors, never a crash ------------------------------------


@pytest.mark.parametrize("content, reason", [
    ("", "empty file"),
    ('<svg xmlns="http://www.w3.org/2000/svg" width="1200" height="700"><rect width="1200" ', "truncated"),
    ("<html><body>not an image</body></html>", "not an SVG"),
    ('<svg xmlns="http://www.w3.org/2000/svg" width="1200" height="700">'
     '<rect width="1200" height="700" fill="#ffffff"/></svg>', "blank image"),
])
def test_unusable_svg_is_low_quality(tmp_path, content, reason):
    bad = tmp_path / "bad.svg"
    bad.write_text(content, encoding="utf-8")
    with pytest.raises(Unreadable, match=reason):
        analyse(bad)
    store, result = run(claim_with_images(tmp_path, bad))
    assert result.failed and store.evidences == []
    assert store.error_states[0].state is ErrorState.LOW_QUALITY


def test_real_photo_is_not_guessed(tmp_path):
    from PIL import Image

    photo = tmp_path / "photo.jpg"
    Image.new("RGB", (64, 48), (120, 30, 30)).save(photo)
    store, result = run(claim_with_images(tmp_path, photo))
    assert result.failed and store.evidences == []
    assert store.error_states[0].state is ErrorState.EXTRACTION_FAILED
    assert "Phase 6" in store.error_states[0].message


def test_dev_unreadable_image_case():
    meta = json.loads((ROOT / "eval/dev/cases-meta.json").read_text(encoding="utf-8"))
    claim_id = next(m["claim_id"] for m in meta if m["template"] == "unreadable_image")
    result = next(r for r in load_claims(ROOT / "eval/dev") if r.claim.claim_id == claim_id)
    store = result.new_store()
    res = image_agent.run(result.claim, store)
    assert res.failed and not store.by_source(SourceType.IMAGE)
    assert {e.state for e in store.error_states} == {ErrorState.LOW_QUALITY}
