"""The dev and held-out sets are well-formed, and the held-out set is frozen."""

import json
from pathlib import Path

import pytest

from eval.generate_cases import MANIFEST, TEMPLATES, manifest, write_split
from vericlaim.ingest import load_claims
from vericlaim.schemas import CoverageDecision, FraudRisk, Route

EVAL = Path(__file__).resolve().parents[1] / "eval"
SPLITS = ["dev", "heldout"]
# Only these templates are expected to produce ingestion errors.
INGEST_ERROR_TEMPLATES = {"missing_file_referenced", "unknown_policy"}


def read(split, name):
    return json.loads((EVAL / split / name).read_text(encoding="utf-8"))


def test_heldout_is_frozen():
    """Never edit eval/heldout after the freeze commit. This test fails if anyone does."""
    recorded = (EVAL / "heldout" / MANIFEST).read_text(encoding="utf-8")
    assert manifest(EVAL / "heldout") == recorded


def test_dev_set_matches_generator(tmp_path):
    write_split("dev", tmp_path / "dev")
    assert manifest(tmp_path / "dev") == manifest(EVAL / "dev")


@pytest.mark.parametrize("split", SPLITS)
def test_every_template_covered(split):
    templates = {m["template"] for m in read(split, "cases-meta.json")}
    assert templates == {name for name, _ in TEMPLATES}


@pytest.mark.parametrize("split", SPLITS)
def test_labels_valid(split):
    labels = read(split, "expected-results.json")
    claims = read(split, "claims.json")
    assert [l["claim_id"] for l in labels] == [c["claim_id"] for c in claims]
    for label in labels:
        decision = CoverageDecision(label["coverage_decision"])
        route = Route(label["route"])
        FraudRisk(label["fraud_risk"])
        assert all(c.startswith("C-0") for c in label["required_citations"])
        if decision is CoverageDecision.COVERED:
            assert route is Route.AUTOMATIC and label["eligible_amount_eur"] >= 0
        else:
            assert label["eligible_amount_eur"] is None


@pytest.mark.parametrize("split", SPLITS)
def test_cases_load_with_only_expected_ingest_errors(split):
    meta = {m["claim_id"]: m for m in read(split, "cases-meta.json")}
    results = load_claims(EVAL / split)
    assert len(results) == len(meta)
    for result in results:
        template = meta[result.claim.claim_id]["template"]
        assert bool(result.errors) == (template in INGEST_ERROR_TEMPLATES), (template, result.errors)


def test_splits_do_not_share_cases():
    dev = {c["incident"]["description"] + str(c["estimated_amount_eur"]) for c in read("dev", "claims.json")}
    heldout = {c["incident"]["description"] + str(c["estimated_amount_eur"]) for c in read("heldout", "claims.json")}
    assert not dev & heldout
