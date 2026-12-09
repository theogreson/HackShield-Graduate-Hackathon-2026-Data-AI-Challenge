"""Result files: claim ids from input data become safe, unique file names."""

import pytest

from vericlaim import orchestrator
from vericlaim.ingest import REPO_ROOT
from vericlaim.results import safe_stem, write_run

RESULT = orchestrator.run_path(REPO_ROOT / "data/sample-claim")[0]


@pytest.mark.parametrize("claim_id, stem", [
    ("CLM-SYN-001", "CLM-SYN-001"),
    ("../../vericlaim/__init__", "vericlaim___init"),
    ("..\\..\\x", "x"),
    ("CLM:1", "CLM_1"),
    ("", "UNKNOWN"),
    ("...", "UNKNOWN"),
    ("CON", "_CON"),
    ("nul.txt", "_nul.txt"),
])
def test_safe_stem(claim_id, stem):
    assert safe_stem(claim_id) == stem


def test_hostile_claim_id_stays_inside_out(tmp_path, monkeypatch):
    out = tmp_path / "results"
    monkeypatch.setattr(RESULT, "claim_id", "../../escape")
    path = write_run(RESULT, out)
    assert path.parent == out and path.exists()
    assert not (tmp_path / "escape.json").exists()


def test_colliding_ids_are_not_overwritten(tmp_path, monkeypatch):
    monkeypatch.setattr(RESULT, "claim_id", "UNKNOWN")
    used: set[str] = set()
    paths = [write_run(RESULT, tmp_path, used) for _ in range(3)]
    assert [p.name for p in paths] == ["UNKNOWN.json", "UNKNOWN-2.json", "UNKNOWN-3.json"]
