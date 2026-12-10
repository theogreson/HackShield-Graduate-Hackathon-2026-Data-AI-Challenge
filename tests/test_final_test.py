"""The 200-case final test (eval/final_test.py): the interval math, and the committed result is current."""
from __future__ import annotations

import json

import pytest

from eval import final_test
from eval import generate_cases as G
from vericlaim.ingest import REPO_ROOT


@pytest.mark.parametrize("k, n, lo, hi", [
    (40, 40, 0.9124, 1.0),      # the held-out set: 100 % only says "above about 91 %"
    (200, 200, 0.9812, 1.0),
    (0, 10, 0.0, 0.2775),
    (5, 10, 0.2366, 0.7634),
])
def test_wilson_interval(k, n, lo, hi):
    got = final_test.wilson(k, n)
    assert got[0] == pytest.approx(lo, abs=1e-4) and got[1] == pytest.approx(hi, abs=1e-4)


def test_the_final_split_is_never_written_to_eval():
    assert not (REPO_ROOT / "eval" / final_test.SPLIT).exists()
    assert G.SEEDS[final_test.SPLIT] == 20261211  # fixed before the first run: changing it re-draws the test


def test_committed_result_is_the_current_code_s():
    saved = json.loads((REPO_ROOT / "results/final-test.json").read_text(encoding="utf-8"))
    fresh = final_test.run()
    keep = ("seed", "cases", "all_four_fields", "rule", "routes", "fraud_high", "decisions_with_invalid_citation",
            "citations_total", "human_review_rate", "crashes", "wrong_decisions")
    assert {k: fresh[k] for k in keep} == {k: saved[k] for k in keep}
