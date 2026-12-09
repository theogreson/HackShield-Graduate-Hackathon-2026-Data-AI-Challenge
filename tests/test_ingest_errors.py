"""Bad input is flagged as an error state and never crashes ingestion."""

import json
from pathlib import Path

import pytest

from vericlaim.ingest import load_claim, load_claims, load_policies, parse_claim
from vericlaim.schemas import AttachmentKind, ErrorState

ROOT = Path(__file__).resolve().parents[1]
SAMPLE_CLAIM = json.loads((ROOT / "data/sample-claim/claim.json").read_text(encoding="utf-8"))
POLICIES, _ = load_policies(ROOT / "data/synthetic-dataset/policies.json")


def synth(**overrides):
    claim = {
        "claim_id": "CLM-T-001",
        "policy_id": "POL-SYN-AUTO-001",
        "incident": {"date": "2026-11-17", "type": "collision", "description": "Lateral impact."},
        "estimated_amount_eur": 1850,
        "attachments": ["damage-left-side.svg", "repair-estimate.txt"],
    }
    claim.update(overrides)
    return claim


def parse(data, policies=POLICIES):
    return parse_claim(data, ROOT / "data/sample-claim", "test.json", policies)


def messages(result):
    return [e.message for e in result.errors]


def test_valid_claim_has_no_errors():
    result = parse(synth())
    assert result.ok
    assert result.claim.attachments_of(AttachmentKind.DOCUMENT)


def test_missing_attachment_flagged_not_crashing():
    result = parse(synth(attachments=["damage-left-side.svg", "missing-estimate.pdf"]))
    assert result.claim is not None
    [err] = result.errors
    assert err.state is ErrorState.INVALID_INPUT and err.stage == "ingest"
    assert "attachment not found: missing-estimate.pdf" in err.message
    assert err.source_ref == "test.json#/attachments/1"
    missing = result.claim.attachments[1]
    assert missing.kind is AttachmentKind.DOCUMENT and not missing.exists and not missing.usable
    assert result.claim.attachments_of(AttachmentKind.DOCUMENT) == []


def test_unsupported_type_flagged(tmp_path):
    (tmp_path / "statement.mp3").write_bytes(b"\x00")
    (tmp_path / "estimate.docx").write_bytes(b"\x00")
    result = parse_claim(synth(attachments=["statement.mp3", "estimate.docx"]), tmp_path, "t.json", POLICIES)
    assert result.claim is not None
    assert [a.kind for a in result.claim.attachments] == [None, None]
    assert len(result.errors) == 2
    assert all("unsupported attachment type" in m for m in messages(result))
    assert result.claim.attachments_of(AttachmentKind.IMAGE) == []


def test_unknown_policy_id_flagged():
    result = parse(synth(policy_id="POL-DOES-NOT-EXIST"))
    assert result.claim is not None and result.claim.policy is None
    assert result.claim.policy_id == "POL-DOES-NOT-EXIST"
    assert messages(result) == ["unknown policy id POL-DOES-NOT-EXIST"]


def test_synthetic_claim_without_policies_file_flagged():
    result = parse(synth(), policies=None)
    assert result.claim.policy is None
    assert "no policies file" in messages(result)[0]


@pytest.mark.parametrize(
    "incident, expected",
    [
        ({"type": "collision", "description": "x"}, "missing required field /incident/date"),
        ({"date": "17/11/2026", "type": "collision", "description": "x"}, "invalid date"),
        ({"date": "2026-11-17", "description": "x"}, "missing required field /incident/type"),
        ({"date": "2026-11-17", "type": "collision"}, "missing required field /incident/description"),
        ({"date": "2026-11-17", "type": "collision", "description": 42}, "expected text"),
    ],
)
def test_bad_incident_fields_flagged(incident, expected):
    result = parse(synth(incident=incident))
    assert result.claim is not None
    assert len(result.errors) == 1 and expected in result.errors[0].message


@pytest.mark.parametrize("amount", [-10, "1850", True])
def test_bad_amount_flagged(amount):
    result = parse(synth(estimated_amount_eur=amount))
    assert result.claim.declared_amount_eur is None
    assert "invalid amount" in messages(result)[0]


def test_missing_incident_object_flagged():
    data = synth()
    del data["incident"]
    result = parse(data)
    assert result.claim is not None
    assert "missing required field /incident" in messages(result)


@pytest.mark.parametrize("data", [None, [], "claim", {"incident": {}}, {"claim_id": ""}])
def test_unrecoverable_claim_returns_no_claim(data):
    result = parse(data)
    assert result.claim is None and not result.ok
    assert result.errors and all(e.state is ErrorState.INVALID_INPUT for e in result.errors)
    assert result.new_store().claim_id == "UNKNOWN"


def test_bad_attachment_entries_flagged():
    result = parse(synth(attachments=[42, {"type": "image"}, "", "damage-left-side.svg"]))
    assert len(result.claim.attachments) == 1
    assert len(result.errors) == 3


def test_attachments_not_a_list_flagged():
    result = parse(synth(attachments="damage-left-side.svg"))
    assert result.claim.attachments == []
    assert messages(result) == ["attachments must be a list"]


def test_sample_declared_type_mismatch_flagged():
    data = json.loads(json.dumps(SAMPLE_CLAIM))
    data["attachments"] = [{"type": "image", "path": "repair-estimate.txt"}]
    result = parse(data)
    [att] = result.claim.attachments
    assert att.kind is AttachmentKind.DOCUMENT  # the extension wins
    assert "does not match extension" in messages(result)[0]


def test_sample_bad_embedded_policy_flagged():
    data = json.loads(json.dumps(SAMPLE_CLAIM))
    data["policy"] = {"coverage": "dommages collision", "deductible_eur": 300}  # no policy_id
    result = parse(data)
    assert result.claim is not None and result.claim.policy is None
    assert "invalid policy" in messages(result)[0]


def test_missing_and_invalid_files(tmp_path):
    assert "file not found" in messages(load_claim(tmp_path / "nope"))[0]
    (tmp_path / "claim.json").write_text("{not json", encoding="utf-8")
    result = load_claim(tmp_path)
    assert result.claim is None and "invalid JSON" in messages(result)[0]
    [only] = load_claims(tmp_path / "missing.json")
    assert only.claim is None and len(only.errors) == 2  # claims file + policies file


def test_new_store_keeps_ingest_errors():
    result = parse(synth(policy_id="POL-X"))
    store = result.new_store()
    assert store.claim_id == "CLM-T-001"
    assert [e.message for e in store.error_states] == ["unknown policy id POL-X"]


def test_policies_file_checks(tmp_path):
    path = tmp_path / "policies.json"
    path.write_text(
        json.dumps(
            [
                {"policy_id": "P1", "coverage": ["collision_damage"], "deductible_eur": 100},
                {"policy_id": "P1", "coverage": []},
                {"policy_id": "P2", "effective_from": "2026-12-31", "effective_to": "2026-01-01"},
                {"policy_id": "P3", "deductible_eur": -5},
            ]
        ),
        encoding="utf-8",
    )
    policies, errors = load_policies(path)
    assert sorted(policies) == ["P1", "P2", "P3"]
    assert policies["P3"].deductible_eur is None
    msgs = [e.message for e in errors]
    assert any("duplicate policy_id P1" in m for m in msgs)
    assert any("ends before it starts" in m for m in msgs)
    assert any("invalid amount" in m for m in msgs)
