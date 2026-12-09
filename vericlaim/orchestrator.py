"""Deterministic orchestrator: one fixed graph, always run to the end.

    ingest -> form -> policy -> document -> image -> contract RAG -> fraud -> consistency
           -> arbiter + citation validator -> letter

The coordinator is code (ARCHITECTURE.md): no model decides which steps run. Every
step is timed. A step that raises is retried once; if it raises again, whatever it
wrote is rolled back and an ``orchestrator`` error is recorded in the store, which the
blind arbiter turns into a human review (rule 0). A missing or unreadable claim still
produces a decision.
"""

from __future__ import annotations

import logging
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable

from vericlaim import consistency, fraud
from vericlaim.agents import contract_rag, doc_agent, form_agent, image_agent, policy_agent
from vericlaim.agents.base import AgentResult
from vericlaim.citations import SAFE_CLAUSE, Arbiter, CitationReport, contract_clause_ids, decide, safe_decision
from vericlaim.ingest import REPO_ROOT, IngestResult, load_claim, load_claims
from vericlaim.letter import draft_letter, withheld_citations
from vericlaim.schemas import Claim, Decision, ErrorState, EvidenceStore

STAGE = "orchestrator"
log = logging.getLogger("vericlaim.orchestrator")

Step = Callable[[Claim | None, EvidenceStore], AgentResult]


@dataclass
class StepTrace:
    step: str
    status: str  # ok | failed (ran, produced nothing usable) | crashed | skipped
    seconds: float
    attempts: int = 1
    rejected_outputs: int = 0
    regenerations: int = 0
    message: str | None = None


@dataclass
class RunResult:
    claim_id: str
    store: EvidenceStore
    decision: Decision
    letter: str
    steps: list[StepTrace]
    citation_report: CitationReport
    seconds: float

    def step(self, name: str) -> StepTrace:
        return next(s for s in self.steps if s.step == name)

    def to_dict(self, *, timings: bool = True) -> dict[str, Any]:
        """Everything a reviewer needs, JSON-ready. ``timings=False`` drops wall-clock
        times, so committed result files only change when a decision changes."""
        steps = [asdict(s) | {"seconds": round(s.seconds, 4)} for s in self.steps]
        if not timings:
            for s in steps:
                del s["seconds"]
        trace: dict[str, Any] = {"total_seconds": round(self.seconds, 4)} if timings else {}
        trace |= {"steps": steps, "citation_validation": asdict(self.citation_report)}
        return {
            "claim_id": self.claim_id,
            "decision": self.decision.model_dump(mode="json"),
            "letter": self.letter,
            "letter_withheld_citations": withheld_citations(self.decision),
            "evidence_store": self.store.to_contract_dict(),
            "trace": trace,
        }


def _scrub(text: str) -> str:
    """Exception messages may hold absolute paths: keep them out of results (decision 11).
    OSError messages show the filename through repr(), so on Windows every backslash is
    doubled: scrub that form too. The repo root goes first, as it sits inside home."""
    for base, repl in ((REPO_ROOT, "."), (Path.home(), "~")):
        native = str(base)
        for form in (native.replace("\\", "\\\\"), native, base.as_posix()):
            text = text.replace(form, repl)
    return text


def _run_step(name: str, fn: Step, claim: Claim | None, store: EvidenceStore) -> StepTrace:
    start = time.perf_counter()
    for attempt in (1, 2):  # first run + one retry
        n_ev, n_err = len(store.evidences), len(store.error_states)
        fraud_before, consistency_before = store.fraud, store.consistency
        try:
            result = fn(claim, store)
        except Exception as exc:  # any agent bug must not stop the graph
            # Roll back a partial write, so the retry (and the arbiter) see a clean store.
            del store.evidences[n_ev:]
            del store.error_states[n_err:]
            store.fraud, store.consistency = fraud_before, consistency_before
            message = _scrub(f"{type(exc).__name__}: {exc}")
            log.warning("orchestrator: %s raised on attempt %d: %s", name, attempt, message)
            if attempt == 1:
                continue
            store.add_error(ErrorState.EXTRACTION_FAILED, STAGE, f"{name} failed twice: {message}")
            return StepTrace(name, "crashed", time.perf_counter() - start, attempts=2, message=message)
        return StepTrace(name, "failed" if result.failed else "ok", time.perf_counter() - start, attempts=attempt,
                         rejected_outputs=result.rejected_outputs, regenerations=result.regenerations)
    raise AssertionError("unreachable")


def pipeline_steps(doc_extractor: doc_agent.Extractor | None = None) -> list[tuple[str, Step, bool]]:
    """(name, step, needs_the_claim). Order matters: the RAG reads form + policy
    evidence, and fraud/consistency read the RAG's coverage check."""
    extractor = doc_extractor or doc_agent.regex_extract
    return [
        ("form_agent", form_agent.run, True),
        ("policy_agent", policy_agent.run, True),
        ("doc_agent", lambda c, s: doc_agent.run(c, s, extractor=extractor), True),
        ("image_agent", image_agent.run, True),
        ("contract_rag", contract_rag.run, False),
        ("fraud", fraud.run, False),
        ("consistency", consistency.run, False),
    ]


def run(
    ingested: IngestResult,
    *,
    ingest_seconds: float = 0.0,
    doc_extractor: doc_agent.Extractor | None = None,
    arbiter: Arbiter | None = None,
    clause_ids: set[str] | None = None,
    steps: list[tuple[str, Step, bool]] | None = None,
) -> RunResult:
    """Run the whole graph on one ingested claim. Never raises on bad input."""
    start = time.perf_counter()
    store = ingested.new_store()
    traces = [StepTrace("ingest", "failed" if ingested.claim is None else "ok", ingest_seconds,
                        message=f"{len(ingested.errors)} input error(s)" if ingested.errors else None)]

    if steps is not None and doc_extractor is not None:
        raise ValueError("pass either steps or doc_extractor, not both: custom steps ignore doc_extractor")
    for name, fn, needs_claim in steps if steps is not None else pipeline_steps(doc_extractor):
        if needs_claim and ingested.claim is None:
            traces.append(StepTrace(name, "skipped", 0.0, attempts=0, message="no readable claim"))
            continue
        traces.append(_run_step(name, fn, ingested.claim, store))

    t0 = time.perf_counter()
    try:
        ids = clause_ids if clause_ids is not None else contract_clause_ids()
    except Exception as exc:  # unreadable, not UTF-8, unparsable...
        message = _scrub(f"{type(exc).__name__}: {exc}")
        log.warning("orchestrator: contract clauses could not be loaded: %s", message)
        store.add_error(ErrorState.EXTRACTION_FAILED, STAGE, f"contract clauses could not be loaded: {message}")
        ids = set()
    if not ids:
        ids = {SAFE_CLAUSE}  # no usable contract: only the safe fallback clause can be cited
    try:
        decision, report = decide(store, arbiter, ids)
        status = "failed" if report.fell_back else "ok"
        message = None
    except Exception as exc:  # an arbiter bug must still end in a decision
        message = _scrub(f"{type(exc).__name__}: {exc}")
        log.warning("orchestrator: arbiter raised: %s", message)
        store.add_error(ErrorState.NEEDS_HUMAN_REVIEW, STAGE, f"arbiter failed: {message}")
        report = CitationReport(fell_back=True, rejections=[f"arbiter raised: {message}"])
        decision = safe_decision(store, ids, report.rejections)
        status = "crashed"
    traces.append(StepTrace("arbiter", status, time.perf_counter() - t0,
                            attempts=1 + report.regenerations, rejected_outputs=report.rejected_outputs,
                            regenerations=report.regenerations, message=message))

    t0 = time.perf_counter()
    try:
        letter = draft_letter(decision, store)
        traces.append(StepTrace("letter", "ok", time.perf_counter() - t0))
    except Exception as exc:  # no letter is better than no decision
        message = _scrub(f"{type(exc).__name__}: {exc}")
        log.warning("orchestrator: letter raised: %s", message)
        store.add_error(ErrorState.NEEDS_HUMAN_REVIEW, STAGE, f"letter failed: {message}")
        letter = ""
        traces.append(StepTrace("letter", "crashed", time.perf_counter() - t0, message=message))

    total = ingest_seconds + time.perf_counter() - start
    return RunResult(store.claim_id, store, decision, letter, traces, report, total)


def run_path(path: str | Path, **kwargs) -> list[RunResult]:
    """Run every claim at ``path``: a claim folder, a claim JSON file, or a dataset
    folder / list file with ``claims.json`` + ``policies.json``."""
    path = Path(path)
    t0 = time.perf_counter()
    if (path.is_dir() and (path / "claims.json").exists()) or (path.is_file() and path.name == "claims.json"):
        ingested = load_claims(path)
    else:
        ingested = [load_claim(path)]
    per_claim = (time.perf_counter() - t0) / max(1, len(ingested))
    return [run(item, ingest_seconds=per_claim, **kwargs) for item in ingested]
