"""Our Pydantic store must stay compatible with the organizers' JSON schema."""

import json
from pathlib import Path

import jsonschema
import pytest

from tests.test_schemas import _extended_store, make_ev
from vericlaim.schemas import EvidenceStore

ROOT = Path(__file__).resolve().parents[1]
CONTRACT = json.loads((ROOT / "contracts/evidence-store.schema.json").read_text(encoding="utf-8"))


def validate(doc):
    jsonschema.Draft202012Validator(CONTRACT).validate(doc)


def test_extended_store_validates_against_contract():
    store = _extended_store()
    store.add_error("low_quality", "image_agent", "blank image", "damage-front-bumper.svg")
    doc = store.to_contract_dict()
    assert {"risk", "signal_details"} <= doc["fraud"].keys()
    assert "issue_details" in doc["consistency"]
    assert doc["error_states"]
    validate(doc)


def test_incomplete_store_fails_contract():
    """A store without fraud/consistency is a pipeline state, not a valid output."""
    store = EvidenceStore(claim_id="CLM-1", evidences=[make_ev()])
    with pytest.raises(jsonschema.ValidationError):
        validate(store.to_contract_dict())


def test_contract_still_rejects_bad_id():
    doc = _extended_store().to_contract_dict()
    doc["evidences"][0]["evidence_id"] = "bad id"
    with pytest.raises(jsonschema.ValidationError):
        validate(doc)
