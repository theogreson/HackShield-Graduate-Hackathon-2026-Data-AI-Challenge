"""Results are published: no absolute or machine-specific path may reach them."""

import json
import re
from pathlib import Path

from vericlaim.agents import doc_agent, form_agent, policy_agent
from vericlaim.ingest import display_path, load_claim, load_claims, parse_claim

ROOT = Path(__file__).resolve().parents[1]
ABSOLUTE = re.compile(r"[A-Za-z]:[\\/]|\\|/Users/|/home/")


def full_store(result):
    store = result.new_store()
    for agent in (form_agent, policy_agent, doc_agent):
        agent.run(result.claim, store)
    return store


def assert_clean(store):
    dumped = json.dumps(store.to_contract_dict())
    assert not ABSOLUTE.search(dumped), dumped


def test_absolute_claim_path_gives_repo_relative_refs():
    result = load_claim((ROOT / "data/sample-claim").resolve())
    assert result.claim.source_ref == "data/sample-claim/claim.json"
    store = full_store(result)
    assert store.get("ev-form-incident-date").source_ref == "data/sample-claim/claim.json#/incident/date"
    assert store.get("ev-pdf-estimate-amount").source_ref == "repair-estimate.txt#Montant total TTC"
    assert_clean(store)


def test_synthetic_and_eval_sets_are_clean():
    for path in [ROOT / "data/synthetic-dataset", ROOT / "eval/dev"]:
        for result in load_claims(path.resolve()):
            assert_clean(full_store(result))


def test_absolute_attachment_path_is_not_kept(tmp_path):
    est = (ROOT / "data/sample-claim/repair-estimate.txt").resolve()
    data = {"claim_id": "CLM-A", "policy": {"policy_id": "P"},
            "incident": {"date": "2026-11-17", "description": "x"},
            "attachments": [str(est), str(tmp_path / "missing.pdf")]}
    result = parse_claim(data, tmp_path, "claim.json")
    assert [a.ref for a in result.claim.attachments] == ["data/sample-claim/repair-estimate.txt", "missing.pdf"]
    assert_clean(full_store(result))


def test_errors_outside_repo_show_only_file_name(tmp_path):
    result = load_claim(tmp_path / "nowhere")
    assert result.errors[0].message == "file not found: nowhere"
    assert result.errors[0].source_ref == "nowhere"


def test_display_path():
    assert display_path(ROOT / "data" / "sample-claim" / "claim.json") == "data/sample-claim/claim.json"
    assert display_path("data/sample-claim/claim.json") == "data/sample-claim/claim.json"
