"""Boundary probes: one hand-made change to CLM-SYN-001 each, to find real failure modes.

The held-out set has no wrong decision: its labels come from the same rule table the
arbiter implements. These probes ask what a claims handler would expect instead, and
record what the pipeline does, including where the two disagree. Each one runs on a
temporary copy of ``data/``; ``tests/test_probes.py`` pins every outcome, so the report
that quotes them stays true.

    python -m eval.probes
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from vericlaim import orchestrator
from vericlaim.orchestrator import RunResult
from vericlaim.perturbations import _base, _copy_data

# verdicts
CORRECT = "correct"
FALSE_POSITIVE = "false positive"
BOUNDARY = "boundary"
SAFE_GAP = "capability gap, safe"
FIXED = "bug found and fixed"


@dataclass
class Probe:
    name: str
    change: str  # what is changed in CLM-SYN-001
    handler_view: str  # what a claims handler would expect
    expected_route: str  # what the pipeline does (pinned by the tests)
    verdict: str
    comment: str
    run: Callable[[Path], RunResult]


def _declared(amount: float) -> Callable[[Path], RunResult]:
    def run(data: Path) -> RunResult:
        item = _base(data)
        item.claim.declared_amount_eur = amount
        return orchestrator.run(item)
    return run


def _incident_on(day: dt.date) -> Callable[[Path], RunResult]:
    def run(data: Path) -> RunResult:
        item = _base(data)
        item.claim.incident.date = day
        return orchestrator.run(item)
    return run


def _description(text: str) -> Callable[[Path], RunResult]:
    def run(data: Path) -> RunResult:
        item = _base(data)
        item.claim.incident.description = text
        return orchestrator.run(item)
    return run


def _estimate(text: str) -> Callable[[Path], RunResult]:
    def run(data: Path) -> RunResult:
        (data / "sample-claim/repair-estimate.txt").write_text(text, encoding="utf-8")
        return orchestrator.run(_base(data))
    return run


def _real_photo(data: Path) -> RunResult:
    from PIL import Image

    Image.new("RGB", (640, 400), (120, 120, 120)).save(data / "sample-claim/photo.jpg")
    claims_file = data / "synthetic-dataset/claims.json"
    claims = json.loads(claims_file.read_text(encoding="utf-8"))
    claims[0]["attachments"][0] = "../sample-claim/photo.jpg"
    claims_file.write_text(json.dumps(claims), encoding="utf-8")
    return orchestrator.run(_base(data))


_ENGLISH = "REPAIR ESTIMATE\nArea: front left fender and front left door\nTotal amount incl. VAT: 1850 EUR\n"

PROBES = [
    Probe("inflated_x1.45", "declared amount 2680 EUR vs estimate 1850 EUR (x1.45)",
          "suspicious, worth a look", "human_review", BOUNDARY,
          "One weak signal (amount_gap, +0.2) stays below the 0.5 threshold: human review, not fraud review. "
          "At x1.50 it becomes a material contradiction. The cliff is a fixed design choice, not fitted.",
          _declared(2680)),
    Probe("inflated_x1.50", "declared amount 2775 EUR (x1.50)", "fraud review", "fraud_review", CORRECT,
          "amount_overclaim (+0.5) reaches the threshold on its own.", _declared(2775)),
    Probe("date_typo_one_day", "incident moved to 2026-11-19, one day after the estimate (2026-11-18)",
          "probably a typo: ask the customer", "fraud_review", FALSE_POSITIVE,
          "estimate_before_incident (+0.5) does not care about the size of the gap, so a one-day typo is "
          "treated like a backdated claim. Safe (a person decides, nothing is refused), but it costs a "
          "fraud-team review.", _incident_on(dt.date(2026, 11, 19))),
    Probe("zone_contradiction", "description says 'Rear bumper hit while parking.', photo shows the left side",
          "fraud review", "fraud_review", CORRECT,
          "zone_mismatch (+0.5): disjoint body regions.", _description("Rear bumper hit while parking.")),
    Probe("french_description", "description in French: 'Choc lateral sur la portiere avant gauche'",
          "covered", "automatic", CORRECT,
          "The bilingual zone vocabulary maps the French words to front_left_door.",
          _description("Choc lateral sur la portiere avant gauche en se garant.")),
    Probe("english_estimate", "estimate rewritten with English labels ('Estimate date:', 'Area:')",
          "covered", "automatic", FIXED,
          "Before the fix the date was not extracted and the claim was still paid automatically. "
          "Now the labels are read.", _estimate(_ENGLISH + "Estimate date: 2026-11-18\n")),
    Probe("backdated_english_estimate", "English estimate dated 2026-11-01, before the incident",
          "fraud review", "fraud_review", FIXED,
          "Before the fix: covered, automatic, 1550 EUR paid. The date was lost, so the "
          "estimate-before-incident check never ran, and the arbiter ignored the recorded "
          "extraction_failed. Now: fraud review.", _estimate(_ENGLISH + "Estimate date: 2026-11-01\n")),
    Probe("estimate_free_text_date", "English estimate with the date in words ('Issued on 1st November 2026')",
          "human review", "human_review", SAFE_GAP,
          "The date cannot be read. Before the fix: covered, automatic, 1550 EUR paid. Since the fix, any "
          "attachment read only in part blocks an automatic payout (rule 5).",
          _estimate(_ENGLISH + "Issued on 1st November 2026\n")),
    Probe("estimate_no_date", "English estimate with no date line at all",
          "human review", "human_review", SAFE_GAP,
          "Nothing to check the incident date against. Before the fix: covered, automatic, 1550 EUR paid. "
          "Now: human review (rule 5).", _estimate(_ENGLISH)),
    Probe("estimate_impossible_date", "English estimate dated 31/02/2026 (a day that does not exist)",
          "human review", "human_review", SAFE_GAP,
          "The date is rejected as invalid, not guessed. Before the fix: covered, automatic, 1550 EUR paid. "
          "Now: human review (rule 5).", _estimate(_ENGLISH + "Estimate date: 31/02/2026\n")),
    Probe("total_without_colon", "estimate total written 'TOTAL 1850 EUR' (no colon)",
          "covered", "human_review", SAFE_GAP,
          "The regex extractor needs 'label: value'. No amount means key evidence is missing (rule 3), so "
          "the claim goes to a person instead of being guessed.",
          _estimate("DEVIS\nZone: portiere avant gauche\nTOTAL 1850 EUR\nDate du devis: 2026-11-18\n")),
    Probe("real_photo", "the damage photo replaced by a real-camera JPEG",
          "covered, if the photo shows the damage", "human_review", SAFE_GAP,
          "Without the optional VehiDE damage model, a JPEG gives extraction_failed and no usable photo "
          "(rule 3). With it, this uniform test image is rejected as blank (low_quality): rule 3 again. A real "
          "damage photo is read by the model, but its readings stay below the 0.6 confidence threshold, so a "
          "person decides.", _real_photo),
]


def run_probe(probe: Probe) -> RunResult:
    with tempfile.TemporaryDirectory(prefix="vericlaim-") as tmp:
        return probe.run(_copy_data(Path(tmp)))


def run_all() -> list[tuple[Probe, RunResult]]:
    return [(p, run_probe(p)) for p in PROBES]


def main() -> int:
    logging.basicConfig(level=logging.ERROR, format="%(message)s")
    ok = True
    for p, r in run_all():
        d = r.decision
        match = d.route == p.expected_route
        ok &= match
        print(f"{'OK ' if match else 'BAD'} {p.name:<28} {d.decision} / {d.route} (rule {d.rule}, "
              f"fraud {d.fraud_risk} {d.fraud_score:g})  [{p.verdict}]")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
