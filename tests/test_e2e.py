"""End to end: the 4 required cases through the CLI, files written, report and exit code."""

import json
import re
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


def copy_dataset(tmp_path):
    ds = tmp_path / "data/synthetic-dataset"
    ds.mkdir(parents=True)
    for f in DATASET.iterdir():
        if f.is_file():
            (ds / f.name).write_bytes(f.read_bytes())
    (tmp_path / "data/sample-claim").mkdir()
    for f in (REPO_ROOT / "data/sample-claim").iterdir():
        (tmp_path / "data/sample-claim" / f.name).write_bytes(f.read_bytes())
    return ds


def test_run_synthetic_exits_nonzero_on_mismatch(tmp_path):
    ds = copy_dataset(tmp_path)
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
    assert set(data) == {"claim_id", "decision", "letter", "letter_withheld_citations", "evidence_store", "trace"}
    assert "total_seconds" not in data["trace"]  # committed files only change with decisions
    assert "\\\\" not in text and ":/" not in text.replace("https:/", "")
    # the user name as a path component (on CI it is "runner", which "runner_up_score" contains)
    assert not re.search(rf'[\\/]{re.escape(Path.home().name)}(?:[\\/"]|$)', text)



@pytest.mark.parametrize("argv", [["run", str(REPO_ROOT / "data/sample-claim"), "-v"],
                                  ["-v", "run", str(REPO_ROOT / "data/sample-claim")]])
def test_verbose_flag_before_or_after_the_command(argv, tmp_path, capsys):
    """The README says "add -v": it works after the command as well as before it."""
    assert main([*argv, "--out", str(tmp_path)]) == 0
    assert "CLM-DEMO-001" in capsys.readouterr().out


@pytest.mark.parametrize("command", ["run", "demo"])
def test_a_path_that_does_not_exist_is_a_clear_error(command, tmp_path, capsys):
    """A typo in the path used to be decided as a claim called UNKNOWN; now it is an error."""
    assert main([command, str(tmp_path / "nowhere")]) == 2
    assert "no such file or folder" in capsys.readouterr().err
    assert not list(tmp_path.iterdir())


def test_an_empty_dataset_says_so(tmp_path, capsys):
    (tmp_path / "claims.json").write_text("[]", encoding="utf-8")
    assert main(["run", str(tmp_path), "--out", str(tmp_path / "out")]) == 1
    assert "no claim in" in capsys.readouterr().err


def test_run_synthetic_reports_a_case_that_did_not_run(tmp_path, capsys):
    ds = copy_dataset(tmp_path)
    expected = json.loads((ds / "expected-results.json").read_text(encoding="utf-8"))
    expected.append(dict(expected[0], claim_id="CLM-SYN-999"))
    (ds / "expected-results.json").write_text(json.dumps(expected), encoding="utf-8")
    out = tmp_path / "out"
    assert main(["run-synthetic", "--dataset", str(ds), "--out", str(out)]) == 1
    report = (out / "synthetic-test-results.md").read_text(encoding="utf-8")
    assert "`CLM-SYN-999` | — | not run" in report and "4/5 cases match" in report
    assert "CLM-SYN-999: not run" in capsys.readouterr().out


def test_run_synthetic_does_not_claim_an_example_it_did_not_write(tmp_path, capsys):
    ds = copy_dataset(tmp_path)
    claims = json.loads((ds / "claims.json").read_text(encoding="utf-8"))
    rows = claims if isinstance(claims, list) else claims["claims"]
    rows[:] = [c for c in rows if c["claim_id"] != "CLM-SYN-001"]
    (ds / "claims.json").write_text(json.dumps(claims), encoding="utf-8")
    out = tmp_path / "out"
    main(["run-synthetic", "--dataset", str(ds), "--out", str(out)])
    assert not (out / "example-decision.json").exists()
    assert "example-decision.json" not in capsys.readouterr().out
