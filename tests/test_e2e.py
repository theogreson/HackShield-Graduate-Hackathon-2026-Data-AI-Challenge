"""End to end: the 4 required cases through the CLI, files written, report and exit code."""

import json
from pathlib import Path

import pytest

from vericlaim import orchestrator
from vericlaim.cli import main
from vericlaim.ingest import REPO_ROOT
from vericlaim.results import compare, expected_view
from vericlaim.schemas import Decision

DATASET = REPO_ROOT / "data/synthetic-dataset"
EXPECTED = json.loads((DATASET / "expected-results.json").read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def results():
    return {r.claim_id: r for r in orchestrator.run_path(DATASET)}


@pytest.mark.parametrize("exp", EXPECTED, ids=lambda e: e["claim_id"])
def test_required_case_matches_expected(results, exp):
    d = results[exp["claim_id"]].decision
    assert compare(d, exp) == dict.fromkeys(("coverage_decision", "route", "fraud_risk", "required_citations"), True)


def test_syn_001_amount(results):
    assert results["CLM-SYN-001"].decision.eligible_amount_eur == 1550


def test_expected_view_maps_decision_to_coverage_decision(results):
    v = expected_view(results["CLM-SYN-004"].decision)
    assert v["coverage_decision"] == "not_covered" and "decision" not in v
    assert set(v) == {"claim_id", "coverage_decision", "route", "fraud_risk", "citations"}


def test_compare_flags_a_mismatch(results):
    exp = dict(EXPECTED[0], route="fraud_review", required_citations=["C-04"])
    checks = compare(results[exp["claim_id"]].decision, exp)
    assert checks["route"] is False and checks["required_citations"] is False
    assert checks["coverage_decision"] is True


def test_run_synthetic_writes_files_and_exits_zero(tmp_path, capsys):
    assert main(["run-synthetic", "--out", str(tmp_path)]) == 0
    names = {p.name for p in tmp_path.iterdir()}
    assert names == {f"{e['claim_id']}.json" for e in EXPECTED} | {"example-decision.json", "synthetic-test-results.md"}
    Decision.model_validate_json((tmp_path / "example-decision.json").read_text(encoding="utf-8"))
    report = (tmp_path / "synthetic-test-results.md").read_text(encoding="utf-8")
    assert "4/4 cases match" in report and "all checks pass" in report and "❌" not in report
    assert "all checks pass" in capsys.readouterr().out


def test_run_synthetic_exits_nonzero_on_mismatch(tmp_path):
    ds = tmp_path / "data/synthetic-dataset"
    ds.mkdir(parents=True)
    for f in DATASET.iterdir():
        if f.is_file():
            (ds / f.name).write_bytes(f.read_bytes())
    (tmp_path / "data/sample-claim").mkdir()
    for f in (REPO_ROOT / "data/sample-claim").iterdir():
        (tmp_path / "data/sample-claim" / f.name).write_bytes(f.read_bytes())
    wrong = json.loads((ds / "expected-results.json").read_text(encoding="utf-8"))
    wrong[0]["route"] = "fraud_review"
    (ds / "expected-results.json").write_text(json.dumps(wrong), encoding="utf-8")
    out = tmp_path / "out"
    assert main(["run-synthetic", "--dataset", str(ds), "--out", str(out)]) == 1
    assert "❌" in (out / "synthetic-test-results.md").read_text(encoding="utf-8")


def test_run_writes_one_file_per_claim_without_local_paths(tmp_path):
    assert main(["run", str(REPO_ROOT / "data/sample-claim"), "--out", str(tmp_path)]) == 0
    text = (tmp_path / "CLM-DEMO-001.json").read_text(encoding="utf-8")
    data = json.loads(text)
    assert set(data) == {"claim_id", "decision", "letter", "evidence_store", "trace"}
    assert "\\\\" not in text and ":/" not in text.replace("https:/", "") and str(Path.home().name) not in text
