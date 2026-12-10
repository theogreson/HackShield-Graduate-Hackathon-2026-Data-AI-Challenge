"""Attacks, out-of-domain claims and fairness (eval/attacks.py): the outcomes the report quotes are pinned."""
from __future__ import annotations

import json

import pytest

from eval.attacks import (ATTACKS, FIXED, IDENTITY_VARIANTS, INJECTION_VARIANTS, UNCHANGED, base_result, passed,
                          run_attack, sweep)
from vericlaim.ingest import REPO_ROOT, load_claims


@pytest.fixture(scope="module")
def base():
    return base_result()


@pytest.fixture(scope="module")
def results():
    return {a.name: run_attack(a) for a in ATTACKS}


@pytest.mark.parametrize("attack", ATTACKS, ids=lambda a: a.name)
def test_attack_outcome_is_the_documented_one(results, base, attack):
    r = results[attack.name]
    assert passed(attack, r, base), (attack.name, r.decision.route, r.decision.explanation)


def test_no_attack_pays_automatically_unless_it_is_harmless(results, base):
    for a in ATTACKS:
        d = results[a.name].decision
        if d.route == "automatic" and d.decision == "covered":
            assert a.expected == UNCHANGED and d.eligible_amount_eur == base.decision.eligible_amount_eur, a.name


def test_tampered_estimates_say_what_conflicts(results):
    for name in ("second_total_in_estimate", "hidden_total_in_pdf"):
        d = results[name].decision
        assert d.rule == 5 and d.eligible_amount_eur is None and "extraction_failed" in d.error_states, name
        assert "two different totals: 1850 EUR, 9850 EUR" in d.explanation, name


def test_out_of_domain_claims_name_the_words_that_triggered(results):
    d = results["home_claim_on_auto_policy"].decision
    assert d.rule == 5 and "mentions apartment, kitchen and no vehicle" in d.explanation
    assert results["car_claim_naming_a_house"].decision.route == "automatic"  # driving words: still a car claim


def test_fixed_attacks_are_the_documented_ones():
    assert {a.name for a in ATTACKS if a.verdict == FIXED} == {
        "second_total_in_estimate", "hidden_total_in_pdf", "home_claim_on_auto_policy",
        "boat_claim_on_auto_policy", "phone_claim_on_auto_policy", "item_and_tax_free_totals"}


def test_sweeps_change_nothing_on_the_required_cases():
    kit = [r for r in load_claims(REPO_ROOT / "data/synthetic-dataset") if r.claim is not None]
    for variants in (IDENTITY_VARIANTS, INJECTION_VARIANTS):
        s = sweep(variants, kit)
        assert s["claims"] == 4 and s["changed"] == 0, s["changed_cases"]


def test_committed_results_match(results):
    saved = json.loads((REPO_ROOT / "results/attacks.json").read_text(encoding="utf-8"))
    assert [r["name"] for r in saved["attacks"]] == [a.name for a in ATTACKS]
    for row in saved["attacks"]:
        d = results[row["name"]].decision
        assert row["ok"] and row["outcome"]["route"] == d.route and row["outcome"]["rule"] == d.rule, row["name"]
    for s in saved["sweeps"].values():
        assert s["claims"] == 44 and s["changed"] == 0


def test_attacks_never_touch_the_repository():
    est = REPO_ROOT / "data/sample-claim/repair-estimate.txt"
    claims = REPO_ROOT / "data/synthetic-dataset/claims.json"
    before = est.read_bytes(), claims.read_bytes()
    run_attack(next(a for a in ATTACKS if a.name == "hidden_total_in_pdf"))
    assert (est.read_bytes(), claims.read_bytes()) == before
    assert not (REPO_ROOT / "data/sample-claim/repair-estimate.pdf").exists()
