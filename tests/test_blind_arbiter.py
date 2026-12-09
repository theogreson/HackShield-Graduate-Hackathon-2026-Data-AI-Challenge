"""ARCHITECTURE.md minimal test: run the arbiter with the raw files unavailable -> same decision."""

import builtins
import io
import os
import pathlib
import shutil
from pathlib import Path

import pytest

from tests.pipeline import build_store
from vericlaim.arbiter import arbitrate
from vericlaim.ingest import load_claim, load_claims
from vericlaim.schemas import EvidenceStore

ROOT = Path(__file__).resolve().parents[1]


def no_file_access(monkeypatch):
    """Any attempt to touch the filesystem during arbitration fails the test."""
    def forbidden(*args, **kwargs):
        raise AssertionError(f"the arbiter touched the filesystem: {args[:1]}")

    for target, name in [(builtins, "open"), (io, "open"), (os, "stat"), (os, "listdir"), (os, "scandir")]:
        monkeypatch.setattr(target, name, forbidden)
    for name in ("open", "read_text", "read_bytes", "exists", "is_file", "is_dir", "iterdir", "stat"):
        monkeypatch.setattr(pathlib.Path, name, forbidden)


@pytest.mark.parametrize("claim_id", ["CLM-SYN-001", "CLM-SYN-002", "CLM-SYN-003", "CLM-SYN-004"])
def test_same_decision_with_raw_files_gone(claim_id, tmp_path, monkeypatch):
    # Copy the dataset so its files can really be deleted after the agents ran.
    data = tmp_path / "data"
    shutil.copytree(ROOT / "data/synthetic-dataset", data / "synthetic-dataset")
    shutil.copytree(ROOT / "data/sample-claim", data / "sample-claim")
    result = next(r for r in load_claims(data / "synthetic-dataset") if r.claim.claim_id == claim_id)
    store = build_store(result)
    expected = arbitrate(store)

    # Only the serialized store crosses the boundary, as in production.
    payload = store.model_dump_json()
    shutil.rmtree(data)
    assert not any(Path(a.path).exists() for a in result.claim.attachments)

    reloaded = EvidenceStore.model_validate_json(payload)
    no_file_access(monkeypatch)
    assert arbitrate(reloaded) == expected


def test_sample_claim_blind(monkeypatch):
    store = build_store(load_claim(ROOT / "data/sample-claim"))
    expected = arbitrate(store)
    reloaded = EvidenceStore.model_validate_json(store.model_dump_json())
    no_file_access(monkeypatch)
    assert arbitrate(reloaded) == expected


def test_arbiter_takes_only_the_store():
    import inspect

    params = list(inspect.signature(arbitrate).parameters)
    assert params == ["store"]


def test_guard_really_blocks_file_access(monkeypatch):
    no_file_access(monkeypatch)
    with pytest.raises(AssertionError, match="touched the filesystem"):
        (ROOT / "PLAN.md").read_text()
    with pytest.raises(AssertionError, match="touched the filesystem"):
        open(ROOT / "PLAN.md")
