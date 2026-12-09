"""Phase 10: the evaluation runner and its metrics.

Only invariants are asserted on the frozen held-out set (no crash, no invalid
citation): its scores are reported, never used as a test target to tune against.
"""

import json

import pytest

from eval import run_eval
from eval.run_eval import _extractor_for, blame, evaluate, extraction_checks, p95, prf, render, run_split
from vericlaim.citations import contract_clause_ids
from vericlaim.comparisons import ESTIMATE_AMOUNT
from vericlaim.fraud import HIGH_THRESHOLD


@pytest.fixture(scope="module")
def dev():
    return run_split("dev")


@pytest.fixture(scope="module")
def dev_metrics(dev):
    return evaluate(dev, contract_clause_ids(), HIGH_THRESHOLD)


# --- small statistics


def test_p95_nearest_rank():
    assert p95([]) == 0.0
    assert p95([5.0]) == 5.0
    assert p95(list(map(float, range(1, 21)))) == 19.0  # ceil(0.95 * 20) = 19th value
    assert p95([3.0, 1.0, 2.0]) == 3.0


def test_prf_handles_empty_classes():
    assert prf(0, 0, 0) == {"precision": None, "recall": None, "f1": None, "tp": 0, "fp": 0, "fn": 0}
    r = prf(3, 1, 1)
    assert (r["precision"], r["recall"], r["f1"]) == (0.75, 0.75, 0.75)
    assert prf(0, 2, 0)["f1"] is None  # precision 0, recall undefined


# --- the perturbation the generator asks for


def test_extractor_for_malformed_doc_output():
    garbled = _extractor_for({"type": "malformed_agent_output", "agent": "doc_agent", "times": 2})
    assert garbled("text", 1) == garbled("text", 2) == {"amount_eur": "garbled"}
    assert _extractor_for(None) is None
    with pytest.raises(ValueError):
        _extractor_for({"type": "malformed_agent_output", "agent": "image_agent", "times": 1})


def test_malformed_doc_case_gets_extraction_failed(dev):
    case = next(c for c in dev if c.template == "malformed_doc_output")
    assert "extraction_failed" in case.decision.error_states
    assert case.result.step("doc_agent").rejected_outputs == 2
    assert case.correct


# --- metrics on the dev set (the tuning set)


def test_dev_metrics_shape_and_invariants(dev, dev_metrics):
    d = dev_metrics["decision"]
    assert d["cases"] == len(dev) == 20
    assert d["decisions_with_invalid_citation"] == 0
    assert d["citations_resolving"] == 1.0
    assert sum(r["expected"] for r in d["per_route"].values()) == 20
    assert dev_metrics["operations"]["crashes"] == 0
    assert dev_metrics["operations"]["cost"]["llm_calls"] == 0
    confusion = dev_metrics["fraud"]["confusion"]
    assert sum(n for row in confusion.values() for n in row.values()) == 20


def test_dev_set_is_fully_matched(dev_metrics):
    """Dev is the tuning set: a regression here means a rule or an agent changed behavior."""
    assert dev_metrics["decision"]["all_four_fields"] == 1.0
    assert dev_metrics["wrong_decisions"] == []


def test_weak_signals_stay_below_threshold(dev_metrics):
    weak = {r["template"] for r in dev_metrics["fraud"]["below_threshold_with_signals"]}
    assert {"hedged_wording_only", "severity_mismatch_only"} <= weak
    assert all(r["obtained"] == "low" for r in dev_metrics["fraud"]["below_threshold_with_signals"])


def test_extraction_skips_unreadable_or_missing_estimates(dev):
    for template in ("missing_estimate", "unreadable_estimate", "missing_file_referenced", "malformed_doc_output"):
        case = next(c for c in dev if c.template == template)
        assert not [r for r in extraction_checks(case) if r["agent"] == "doc_agent"], template
    clean = next(c for c in dev if c.template == "clean_collision")
    fields = {r["field"] for r in extraction_checks(clean)}
    assert {"estimate_amount", "estimate_date", "estimate_zones", "image_view", "image_zone"} <= fields


def test_blame_points_at_the_agent_that_extracted_wrong(dev):
    case = next(c for c in dev if c.template == "clean_collision")
    original = case.store.get(ESTIMATE_AMOUNT).attributes["amount_eur"]
    try:
        case.store.get(ESTIMATE_AMOUNT).attributes["amount_eur"] = original + 1000
        assert blame(case).startswith("doc_agent: estimate_amount")
    finally:
        case.store.get(ESTIMATE_AMOUNT).attributes["amount_eur"] = original
    wrong_label = dict(case.expected, rule=4, fraud_risk="high", route="fraud_review")
    assert blame(run_eval.Case(case.claim_id, case.template, wrong_label, case.meta, case.result)).startswith("fraud")


def test_report_starts_with_validity_statement(dev_metrics):
    text = render({"splits": {"dev": dev_metrics}})
    first_section = text.split("\n## ")[0]
    assert "Validity statement" in first_section
    assert "do **not** measure real-world" in first_section
    assert "Dev set" in text and "Held-out" not in text.split("Validity")[0]


# --- held-out: invariants only


def test_heldout_runs_without_crash_or_invalid_citation():
    cases = run_split("heldout")
    assert len(cases) == 40
    m = evaluate(cases, contract_clause_ids(), HIGH_THRESHOLD)
    assert m["decision"]["decisions_with_invalid_citation"] == 0
    assert m["operations"]["crashes"] == 0


def test_main_writes_markdown_and_json(tmp_path):
    assert run_eval.main(["--split", "dev", "--no-perturbations", "--out", str(tmp_path)]) == 0
    data = json.loads((tmp_path / "metrics.json").read_text(encoding="utf-8"))
    assert set(data["splits"]) == {"dev"}
    md = (tmp_path / "metrics.md").read_text(encoding="utf-8")
    assert md.startswith("# VeriClaim metrics")
    assert str(tmp_path) not in md  # no absolute paths in published results
