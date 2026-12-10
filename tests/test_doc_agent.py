import json
from pathlib import Path

import pytest

from vericlaim.agents import doc_agent
from vericlaim.ingest import load_claim, load_claims, parse_claim
from vericlaim.schemas import ErrorState

ROOT = Path(__file__).resolve().parents[1]
ESTIMATE = (ROOT / "data/sample-claim/repair-estimate.txt").read_text(encoding="utf-8")


def claim_with(tmp_path, name, content):
    path = tmp_path / name
    if isinstance(content, bytes):
        path.write_bytes(content)
    else:
        path.write_text(content, encoding="utf-8")
    data = {"claim_id": "CLM-T", "policy": {"policy_id": "P"}, "incident": {"date": "2026-11-17", "description": "x"},
            "attachments": [{"type": "pdf", "path": name}]}
    return parse_claim(data, tmp_path, "claim.json")


def run(result, **kw):
    store = result.new_store()
    return store, doc_agent.run(result.claim, store, **kw)


def states(store):
    return [e.state for e in store.error_states]


def test_sample_estimate():
    store, res = run(load_claim(ROOT / "data/sample-claim"))
    assert not res.failed and res.rejected_outputs == 0
    amount = store.get("ev-pdf-estimate-amount")
    assert amount.attributes["amount_eur"] == 1850
    assert amount.source_ref == "repair-estimate.txt#Montant total TTC"  # as in the organizers' sample store
    assert store.get("ev-pdf-estimate-date").attributes["estimate_date"] == "2026-11-18"
    zone = store.get("ev-pdf-estimate-zone").attributes
    assert zone["zones"] == ["front_left_fender", "front_left_door"]
    assert store.error_states == []


def test_synthetic_syn002_has_no_document():
    result = next(r for r in load_claims(ROOT / "data/synthetic-dataset") if r.claim.claim_id == "CLM-SYN-002")
    store, res = run(result)
    assert store.evidences == [] and store.error_states == [] and not res.failed


@pytest.mark.parametrize("raw, value", [
    ("1850", 1850), ("1 850,00", 1850), ("1850.00", 1850), ("1.850,00", 1850), ("1,850.00", 1850),
    ("1850,5", 1850.5), ("12 345", 12345), ("1 850,00", 1850)])
def test_parse_amount(raw, value):
    assert doc_agent.parse_amount(raw) == value


def test_french_date_and_formats(tmp_path):
    text = ESTIMATE.replace("1850 EUR", "1 850,00 EUR").replace("2026-11-18", "18/11/2026")
    store, _ = run(claim_with(tmp_path, "devis.txt", text))
    assert store.get("ev-pdf-estimate-amount").attributes["amount_eur"] == 1850
    assert store.get("ev-pdf-estimate-date").attributes["estimate_date"] == "2026-11-18"


def test_real_pdf(tmp_path):
    from reportlab.pdfgen import canvas

    pdf = tmp_path / "devis.pdf"
    c = canvas.Canvas(str(pdf))
    for i, line in enumerate(ESTIMATE.splitlines()):
        c.drawString(50, 800 - 20 * i, line)
    c.save()
    store, res = run(claim_with(tmp_path, "devis.pdf", pdf.read_bytes()))
    assert not res.failed
    assert store.get("ev-pdf-estimate-amount").attributes["amount_eur"] == 1850


@pytest.mark.parametrize("name, content", [
    ("empty.txt", ""),
    ("blank.txt", "   \n\n"),
    ("garbage.txt", bytes(range(256)) * 3),
    ("corrupt.pdf", b"%PDF-1.4\n" + bytes(range(200))),
])
def test_unreadable_file_is_low_quality(tmp_path, name, content):
    store, res = run(claim_with(tmp_path, name, content))
    assert res.failed and store.evidences == []
    assert states(store) == [ErrorState.LOW_QUALITY]
    assert store.error_states[0].stage == "doc_agent"


def test_heldout_style_unreadable_cases():
    meta = json.loads((ROOT / "eval/dev/cases-meta.json").read_text(encoding="utf-8"))
    ids = {m["claim_id"] for m in meta if m["template"] == "unreadable_estimate"}
    for result in load_claims(ROOT / "eval/dev"):
        if result.claim.claim_id in ids:
            store, res = run(result)
            assert res.failed and ErrorState.LOW_QUALITY in states(store)


def test_text_without_fields_is_extraction_failed(tmp_path):
    store, res = run(claim_with(tmp_path, "note.txt", "Bonjour, voici une lettre sans montant ni date."))
    assert res.failed and store.evidences == []
    assert states(store) == [ErrorState.EXTRACTION_FAILED, ErrorState.EXTRACTION_FAILED]


def test_malformed_output_rejected_then_regenerated(tmp_path):
    calls = []

    def flaky(text, attempt):
        calls.append(attempt)
        return {"amount_eur": "lots"} if attempt == 1 else doc_agent.regex_extract(text)

    store, res = run(claim_with(tmp_path, "devis.txt", ESTIMATE), extractor=flaky)
    assert calls == [1, 2]
    assert res.rejected_outputs == 1 and res.regenerations == 1 and not res.failed
    assert store.get("ev-pdf-estimate-amount").attributes["amount_eur"] == 1850
    assert store.error_states == []


@pytest.mark.parametrize("bad", [None, "text", {"amount_eur": -5}, {"amount_eur": 1850, "fraud": True}])
def test_malformed_output_twice_is_extraction_failed(tmp_path, bad):
    """The held-out 'malformed_agent_output' perturbation: invalid on the try and the retry."""
    store, res = run(claim_with(tmp_path, "devis.txt", ESTIMATE), extractor=lambda text, attempt: bad)
    assert res.failed and res.rejected_outputs == 2 and res.regenerations == 1
    assert store.evidences == []
    assert states(store) == [ErrorState.EXTRACTION_FAILED]


def test_zone_without_body_part(tmp_path):
    store, _ = run(claim_with(tmp_path, "devis.txt", ESTIMATE.replace("aile avant gauche et portiere avant gauche", "moteur")))
    zone = store.get("ev-pdf-estimate-zone")
    assert zone.attributes["zones"] == [] and zone.confidence < 0.9


@pytest.mark.parametrize("label", ["Date du devis", "Estimate date", "Date of estimate", "Date"])
def test_date_label_may_put_date_anywhere(label):
    out = doc_agent.regex_extract(f"Total amount incl. VAT: 1850 EUR\n{label}: 2026-11-18\nArea: front left door\n")
    assert out["estimate_date"] == "2026-11-18" and out["amount_eur"] == 1850
    assert out["zone_text"] == "front left door"


def test_validated_is_not_a_date_label():
    assert "estimate_date" not in doc_agent.regex_extract("Validated: 2026-11-18\n")


@pytest.mark.parametrize("text", [
    "Total HT: 1541.67 EUR\nTVA: 308.33 EUR\nTotal: 1850 EUR",
    "Montant HT: 1541,67 EUR\nMontant TTC: 1850 EUR",
    "Total excl. VAT: 1541.67 EUR\nTotal incl. VAT: 1850 EUR",
    "Total pieces: 800 EUR\nTotal main d'oeuvre: 1050 EUR\nTotal: 1850 EUR",
    "Total parts: 800 EUR\nTotal labour: 1050 EUR\nTotal due: 1850 EUR",
    "Montant total: 1850 EUR\nTotal pieces: 800 EUR",
])
def test_the_grand_total_wins_over_tax_free_and_item_totals(text):
    out = doc_agent.regex_extract(text)
    assert out["amount_eur"] == 1850 and out["conflicts"] == {}


def test_two_different_grand_totals_are_a_conflict(tmp_path):
    store, res = run(claim_with(tmp_path, "devis.txt", ESTIMATE + "\nMontant total TTC: 9850 EUR\n"))
    amount = store.get("ev-pdf-estimate-amount")
    assert amount.confidence == doc_agent.CONFLICT_CONFIDENCE < 0.6
    assert amount.attributes["conflict"] == "two different totals: 1850 EUR, 9850 EUR"
    assert "a person must check which is right" in amount.claim
    assert states(store) == [ErrorState.EXTRACTION_FAILED]


def test_the_same_total_written_twice_is_not_a_conflict():
    assert doc_agent.regex_extract("Total: 1850 EUR\nTotal: 1 850,00 EUR")["conflicts"] == {}


def test_two_different_estimate_dates_are_a_conflict():
    out = doc_agent.regex_extract("Total: 1850 EUR\nDate du devis: 2026-11-18\nDate du devis: 2026-11-10\n")
    assert out["estimate_date"] == "2026-11-18"
    assert out["conflicts"]["estimate_date"] == "two different values for 'Date du devis': 2026-11-10, 2026-11-18"
    other = doc_agent.regex_extract("Total: 1850 EUR\nDate du devis: 2026-11-18\nDate de validite: 2026-12-18\n")
    assert other["conflicts"] == {}  # another label is another date
