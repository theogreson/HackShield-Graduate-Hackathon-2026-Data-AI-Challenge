"""A partly read attachment never leads to an automatic payout (found by probing, Phase 12).

Before the fix, an English-labelled estimate ("Estimate date:") lost its date, the doc
agent recorded ``extraction_failed``, and the arbiter still paid automatically, even when
the estimate was dated before the incident (the C-04 pattern the date check exists for).
All runs use a temporary copy of ``data/``.
"""

import tempfile
from pathlib import Path

import pytest

from vericlaim import orchestrator
from vericlaim.perturbations import _base, _copy_data


def run_with_estimate(text):
    with tempfile.TemporaryDirectory(prefix="vericlaim-") as tmp:
        data = _copy_data(Path(tmp))
        (data / "sample-claim/repair-estimate.txt").write_text(text, encoding="utf-8")
        return orchestrator.run(_base(data))


ENGLISH = "REPAIR ESTIMATE\nArea: front left fender and front left door\nTotal amount incl. VAT: 1850 EUR\n"


def test_english_estimate_is_read_and_still_covered():
    d = run_with_estimate(ENGLISH + "Estimate date: 2026-11-18\n").decision
    assert (d.decision, d.route, d.eligible_amount_eur) == ("covered", "automatic", 1550)
    assert d.error_states == []


def test_backdated_english_estimate_goes_to_fraud_review():
    d = run_with_estimate(ENGLISH + "Estimate date: 2026-11-01\n").decision  # incident is 2026-11-17
    assert d.route == "fraud_review" and d.fraud_risk == "high"
    assert "ev-pdf-estimate-date" in d.citations


@pytest.mark.parametrize("date_line", ["", "Issued on 1st November 2026\n", "Estimate date: 31/02/2026\n"])
def test_unreadable_estimate_date_is_never_paid_automatically(date_line):
    d = run_with_estimate(ENGLISH + date_line).decision
    assert d.route == "human_review" and d.decision == "undetermined" and d.rule == 5
    assert "extraction_failed" in d.error_states
    assert "could not be fully read" in d.explanation and "no estimate date found" in d.explanation
    assert d.eligible_amount_eur is None
