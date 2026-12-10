"""Boundary probes: the outcomes the report quotes are pinned here."""

import pytest

from eval.probes import FIXED, PROBES, run_probe
from vericlaim.ingest import REPO_ROOT


@pytest.fixture(scope="module")
def results():
    return {p.name: run_probe(p) for p in PROBES}


@pytest.mark.parametrize("probe", PROBES, ids=lambda p: p.name)
def test_probe_outcome_is_the_documented_one(results, probe):
    d = results[probe.name].decision
    assert d.route == probe.expected_route, (probe.name, d.explanation)


def test_specific_rules_and_signals(results):
    def sig(name):
        return [s.id for s in results[name].store.fraud.signal_details]
    assert sig("inflated_x1.45") == ["amount_gap"] and results["inflated_x1.45"].decision.rule == 5
    assert "amount_overclaim" in sig("inflated_x1.50")
    assert "estimate_before_incident" in sig("date_typo_one_day")
    assert "zone_mismatch" in sig("zone_contradiction")
    assert results["english_estimate"].decision.eligible_amount_eur == 1550
    for name in ("total_without_colon", "real_photo"):
        assert results[name].decision.rule == 3
    for name in ("estimate_free_text_date", "estimate_no_date", "estimate_impossible_date"):
        d = results[name].decision
        assert d.rule == 5 and d.eligible_amount_eur is None and "extraction_failed" in d.error_states, name


def test_fixed_probes_never_pay_without_reading_everything(results):
    for p in PROBES:
        d = results[p.name].decision
        if d.route == "automatic" and d.decision == "covered":
            assert d.error_states == [], p.name
    assert {p.name for p in PROBES if p.verdict == FIXED} == {"english_estimate", "backdated_english_estimate"}


def test_probes_never_touch_the_repository():
    est = REPO_ROOT / "data/sample-claim/repair-estimate.txt"
    before = est.read_bytes()
    run_probe(next(p for p in PROBES if p.name == "english_estimate"))
    assert est.read_bytes() == before and not (REPO_ROOT / "data/sample-claim/photo.jpg").exists()
