"""scripts/traceability_check.py: the jury's five-step check passes on every claim, and it can fail."""
from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def tc():
    spec = importlib.util.spec_from_file_location("traceability_check", ROOT / "scripts/traceability_check.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_every_claim_passes(tc, capsys):
    assert tc.main(["--all"]) == 0
    assert "44/44 claims pass" in capsys.readouterr().out


def test_one_claim_prints_the_five_checks(tc, capsys):
    assert tc.main(["--claim", "CLM-SYN-003"]) == 0
    out = capsys.readouterr().out
    for step in ("1. Cited ids", "2. Each cited evidence id exists", "3. What each citation says",
                 "4. The arbiter did not receive the raw files", "5. Each cited clause exists"):
        assert step in out
    assert "C-04 [contract" in out and "FAIL" not in out


def test_an_arbiter_that_reads_a_file_is_caught(tc, monkeypatch):
    real = tc.arbitrate

    def peeking(store):
        (ROOT / "data/sample-claim/repair-estimate.txt").read_text(encoding="utf-8")
        return real(store)

    store = tc.run(tc.all_claims()["CLM-SYN-001"][1]).store
    monkeypatch.setattr(tc, "arbitrate", peeking)
    ok, why = tc.blind_arbiter(store)
    assert not ok and "touch the filesystem" in why
    # the guard is lifted afterwards
    assert (ROOT / "PLAN.md").exists()


def test_unknown_claim_is_refused(tc):
    assert tc.main(["--claim", "CLM-NOPE"]) == 2
