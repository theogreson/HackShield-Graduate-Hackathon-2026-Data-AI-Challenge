"""Each perturbation of CLM-SYN-001 ends in the expected route, with its error state recorded."""

import pytest

from vericlaim.ingest import REPO_ROOT
from vericlaim.perturbations import PERTURBATIONS, passed, run_perturbation


def _snapshot():
    return {p: p.stat().st_mtime_ns for p in (REPO_ROOT / "data").rglob("*") if p.is_file()}


@pytest.mark.parametrize("p", PERTURBATIONS, ids=lambda p: p.name)
def test_perturbation(p):
    r = run_perturbation(p)
    assert passed(p, r), (r.decision.route, r.decision.decision, r.decision.error_states)
    assert r.decision.citations  # always a decision with a citation, never a crash


def test_perturbations_never_touch_the_repository():
    before = _snapshot()
    for p in PERTURBATIONS:
        run_perturbation(p)
    assert _snapshot() == before


def test_invented_citation_is_rejected_then_regenerated():
    p = next(p for p in PERTURBATIONS if p.name == "invented_citation_once")
    r = run_perturbation(p)
    assert "ev-invented" not in r.decision.citations
    assert r.citation_report.rejected_outputs == 1 and r.citation_report.regenerations == 1
    assert not r.citation_report.fell_back
