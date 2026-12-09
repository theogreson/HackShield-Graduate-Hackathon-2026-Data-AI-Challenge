"""Orchestrator: fixed order, timing, retry, rollback, and always a decision."""

import json
from pathlib import Path

from vericlaim import orchestrator
from vericlaim.agents.base import AgentResult
from vericlaim.ingest import load_claims
from vericlaim.schemas import ErrorState, Evidence, SourceType

ROOT = Path(__file__).resolve().parents[1]
ORDER = ["ingest", "form_agent", "policy_agent", "doc_agent", "image_agent", "contract_rag", "fraud",
         "consistency", "arbiter", "letter"]


def syn(claim_id):
    return next(r for r in load_claims(ROOT / "data/synthetic-dataset") if r.claim.claim_id == claim_id)


def test_steps_run_in_order_and_are_timed():
    result = orchestrator.run(syn("CLM-SYN-001"))
    assert [s.step for s in result.steps] == ORDER
    assert all(s.status == "ok" for s in result.steps)
    assert all(s.seconds >= 0 for s in result.steps) and result.seconds > 0
    assert result.decision.decision == "covered" and "1550" in result.letter


def test_run_path_handles_every_input_shape():
    assert [r.claim_id for r in orchestrator.run_path(ROOT / "data/synthetic-dataset")] == [
        "CLM-SYN-001", "CLM-SYN-002", "CLM-SYN-003", "CLM-SYN-004"]
    assert orchestrator.run_path(ROOT / "data/sample-claim")[0].claim_id == "CLM-DEMO-001"
    assert orchestrator.run_path(ROOT / "data/sample-claim/claim.json")[0].claim_id == "CLM-DEMO-001"


def test_unreadable_claim_still_gets_a_decision(tmp_path):
    (tmp_path / "claim.json").write_text("{not json", encoding="utf-8")
    [result] = orchestrator.run_path(tmp_path)
    assert result.decision.rule == 0 and result.decision.route == "human_review"
    assert result.step("form_agent").status == "skipped" and result.step("ingest").status == "failed"
    assert result.letter


def test_missing_path_still_gets_a_decision(tmp_path):
    [result] = orchestrator.run_path(tmp_path / "nowhere")
    assert result.decision.route == "human_review"


def crashing(times):
    calls = {"n": 0}

    def step(claim, store):
        calls["n"] += 1
        # write something first: a crash must not leave a partial write behind
        store.add(Evidence(evidence_id=f"ev-partial-{calls['n']}", source_type=SourceType.FORM,
                           claim="partial", confidence=1))
        if calls["n"] <= times:
            raise RuntimeError(f"boom in {ROOT}")
        return AgentResult("flaky")
    return step, calls


def steps_with(name, fn):
    return [(n, fn if n == name else f, needs) for n, f, needs in orchestrator.pipeline_steps()]


def test_crash_once_is_retried():
    step, calls = crashing(times=1)
    result = orchestrator.run(syn("CLM-SYN-001"), steps=steps_with("image_agent", step))
    trace = result.step("image_agent")
    assert calls["n"] == 2 and trace.status == "ok" and trace.attempts == 2
    assert not result.store.has("ev-partial-1") and result.store.has("ev-partial-2")  # rolled back


def test_crash_twice_is_recorded_and_routed_to_review():
    step, _ = crashing(times=2)
    result = orchestrator.run(syn("CLM-SYN-001"), steps=steps_with("image_agent", step))
    trace = result.step("image_agent")
    assert trace.status == "crashed" and trace.attempts == 2
    assert not any(e.evidence_id.startswith("ev-partial") for e in result.store.evidences)
    err = result.store.error_states[-1]
    assert err.stage == "orchestrator" and err.state is ErrorState.EXTRACTION_FAILED
    assert str(ROOT) not in err.message and str(ROOT) not in trace.message  # no local path in results
    assert result.decision.rule == 0 and result.decision.route == "human_review"
    # the rest of the graph still ran
    assert [s.step for s in result.steps] == ORDER


def test_fraud_stage_crash_leaves_no_assessment_and_rule0():
    step, _ = crashing(times=2)
    result = orchestrator.run(syn("CLM-SYN-003"), steps=steps_with("fraud", step))
    assert result.store.fraud is None and result.decision.rule == 0


def test_to_dict_is_json_and_has_no_local_path():
    result = orchestrator.run(syn("CLM-SYN-003"))
    text = json.dumps(result.to_dict())
    assert "C:\\\\" not in text and str(ROOT.as_posix()) not in text
    data = json.loads(text)
    assert set(data) == {"claim_id", "decision", "letter", "evidence_store", "trace"}
    assert [s["step"] for s in data["trace"]["steps"]] == ORDER
