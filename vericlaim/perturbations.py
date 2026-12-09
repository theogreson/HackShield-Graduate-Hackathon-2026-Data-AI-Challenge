"""Perturbation scenarios: break one thing in CLM-SYN-001 and run the whole pipeline.

Each scenario works on a temporary copy of the data, so the repository is never
modified. Used by the tests and by ``python -m vericlaim run-synthetic`` (report).
"""

from __future__ import annotations

import datetime as dt
import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from vericlaim import orchestrator
from vericlaim.agents.base import AgentResult
from vericlaim.arbiter import arbitrate
from vericlaim.ingest import REPO_ROOT, IngestResult, load_claims
from vericlaim.orchestrator import RunResult
from vericlaim.schemas import ErrorState

BASE_CLAIM = "CLM-SYN-001"


@dataclass
class Perturbation:
    name: str
    what: str
    expected_route: str
    expected_decision: str
    expected_error: ErrorState | None  # an error state the run must record
    run: Callable[[Path], RunResult]  # gets a temporary copy of data/


def _copy_data(tmp: Path) -> Path:
    data = tmp / "data"
    for name in ("synthetic-dataset", "sample-claim"):
        shutil.copytree(REPO_ROOT / "data" / name, data / name)
    return data


def _base(data: Path) -> IngestResult:
    return next(r for r in load_claims(data / "synthetic-dataset") if r.claim.claim_id == BASE_CLAIM)


def _missing_document(data: Path) -> RunResult:
    (data / "sample-claim/repair-estimate.txt").unlink()
    return orchestrator.run(_base(data))


def _contradictory_date(data: Path) -> RunResult:
    ingested = _base(data)
    ingested.claim.incident.date = dt.date(2026, 11, 24)  # the estimate is dated 2026-11-18
    return orchestrator.run(ingested)


def _unreadable_image(data: Path) -> RunResult:
    svg = data / "sample-claim/damage-left-side.svg"
    svg.write_bytes(svg.read_bytes()[:400])  # truncated XML
    return orchestrator.run(_base(data))


def _malformed_output(data: Path) -> RunResult:
    return orchestrator.run(_base(data), doc_extractor=lambda text, attempt: {"amount_eur": "garbled"})


def _invented_citation(times: int) -> Callable[[Path], RunResult]:
    def run(data: Path) -> RunResult:
        def arbiter(store, attempt):
            d = arbitrate(store)
            return d.model_copy(update={"citations": [*d.citations, "ev-invented"]}) if attempt <= times else d
        return orchestrator.run(_base(data), arbiter=arbiter)
    return run


def _agent_crash(data: Path) -> RunResult:
    def broken(claim, store) -> AgentResult:
        raise RuntimeError("image model unavailable")
    steps = [(n, broken if n == "image_agent" else f, c) for n, f, c in orchestrator.pipeline_steps()]
    return orchestrator.run(_base(data), steps=steps)


PERTURBATIONS = [
    Perturbation("missing_document", "repair estimate file deleted", "human_review", "undetermined",
                 ErrorState.INVALID_INPUT, _missing_document),
    Perturbation("contradictory_date", "incident moved after the estimate date", "fraud_review", "undetermined",
                 ErrorState.NEEDS_HUMAN_REVIEW, _contradictory_date),
    Perturbation("unreadable_image", "damage photo truncated", "human_review", "undetermined",
                 ErrorState.LOW_QUALITY, _unreadable_image),
    Perturbation("malformed_agent_output", "document agent output invalid twice", "human_review", "undetermined",
                 ErrorState.EXTRACTION_FAILED, _malformed_output),
    Perturbation("invented_citation_once", "arbiter cites a non-existent evidence once", "automatic", "covered",
                 None, _invented_citation(1)),
    Perturbation("invented_citation_twice", "arbiter cites a non-existent evidence twice", "human_review",
                 "undetermined", ErrorState.CITATION_INVALID, _invented_citation(2)),
    Perturbation("model_unavailable", "image agent raises on every call", "human_review", "undetermined",
                 ErrorState.EXTRACTION_FAILED, _agent_crash),
]


def run_perturbation(p: Perturbation) -> RunResult:
    with tempfile.TemporaryDirectory(prefix="vericlaim-") as tmp:
        return p.run(_copy_data(Path(tmp)))


def passed(p: Perturbation, result: RunResult) -> bool:
    d = result.decision
    ok = d.route == p.expected_route and d.decision == p.expected_decision
    return ok and (p.expected_error is None or p.expected_error in d.error_states)
