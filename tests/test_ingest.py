import datetime as dt
from pathlib import Path

from vericlaim.ingest import load_claim, load_claims
from vericlaim.schemas import AttachmentKind

ROOT = Path(__file__).resolve().parents[1]
SAMPLE_DIR = ROOT / "data/sample-claim"
SYNTH_DIR = ROOT / "data/synthetic-dataset"


def by_id(results):
    return {r.claim.claim_id: r for r in results}


def test_sample_claim_loads_cleanly():
    result = load_claim(SAMPLE_DIR)
    assert result.ok, result.errors
    claim = result.claim
    assert claim.claim_id == "CLM-DEMO-001"
    assert claim.source_format == "sample"
    assert claim.incident.date == dt.date(2026, 11, 17)
    assert claim.incident.type is None  # not given in the sample format
    assert claim.declared_amount_eur == 1850
    assert claim.declared_at.year == 2026
    # Embedded policy: POL-SYN-001 is not in policies.json.
    assert claim.policy.policy_id == "POL-SYN-001"
    assert claim.policy.coverage == ["dommages collision"]
    assert claim.policy.deductible_eur == 300
    assert claim.policy.effective_from is None


def test_sample_attachment_types():
    claim = load_claim(SAMPLE_DIR).claim
    assert len(claim.attachments_of(AttachmentKind.IMAGE)) == 3
    [doc] = claim.attachments_of(AttachmentKind.DOCUMENT)
    assert doc.ref == "repair-estimate.txt"
    assert doc.declared_type == "pdf"  # declared "pdf", is a .txt: accepted as a document
    assert Path(doc.path).is_file()


def test_synthetic_claims_load_cleanly():
    results = by_id(load_claims(SYNTH_DIR))
    assert sorted(results) == ["CLM-SYN-001", "CLM-SYN-002", "CLM-SYN-003", "CLM-SYN-004"]
    for result in results.values():
        assert result.ok, (result.claim.claim_id, result.errors)
        assert result.claim.source_format == "synthetic"


def test_synthetic_policy_lookup_and_fields():
    results = by_id(load_claims(SYNTH_DIR))
    c3 = results["CLM-SYN-003"].claim
    assert c3.policy.policy_id == "POL-SYN-AUTO-003"
    assert c3.policy.effective_from == dt.date(2026, 6, 1)
    assert c3.policy.deductible_eur == 750
    assert c3.declared_amount_eur == 9800
    assert c3.incident.type == "collision"
    c4 = results["CLM-SYN-004"].claim
    assert c4.incident.type == "mechanical_failure"
    assert c4.policy.coverage == ["third_party_liability"]


def test_synthetic_attachments_inferred_from_extension():
    results = by_id(load_claims(SYNTH_DIR))
    c1 = results["CLM-SYN-001"].claim
    assert [a.kind for a in c1.attachments] == [AttachmentKind.IMAGE, AttachmentKind.DOCUMENT]
    assert all(a.exists and a.declared_type is None for a in c1.attachments)
    # SYN-002 has no repair estimate: that is missing evidence, not an ingest error.
    c2 = results["CLM-SYN-002"].claim
    assert c2.attachments_of(AttachmentKind.DOCUMENT) == []
    assert results["CLM-SYN-002"].errors == []


def test_new_store_carries_claim_id():
    store = load_claim(SAMPLE_DIR).new_store()
    assert store.claim_id == "CLM-DEMO-001"
    assert store.evidences == [] and store.error_states == []
