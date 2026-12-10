"""Orchestrator: fixed order, timing, retry, rollback, and always a decision."""

import json
import re
import threading
from pathlib import Path

import pytest

from vericlaim import orchestrator
from vericlaim.agents.base import AgentResult
from vericlaim.ingest import load_claims
from vericlaim.schemas import Decision, ErrorState, Evidence, SourceType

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
    assert set(data) == {"claim_id", "decision", "letter", "letter_withheld_citations", "evidence_store", "trace"}
    assert [s["step"] for s in data["trace"]["steps"]] == ORDER


def test_to_dict_without_timings_is_stable():
    a, b = (orchestrator.run(syn("CLM-SYN-001")).to_dict(timings=False) for _ in range(2))
    assert a == b and "total_seconds" not in a["trace"]
    assert all("seconds" not in s for s in a["trace"]["steps"])


def test_real_oserror_path_is_scrubbed():
    """An OSError message shows the path through repr(): doubled backslashes on Windows."""
    missing = ROOT / "data" / "no-such-file.txt"

    def step(claim, store):
        missing.read_text(encoding="utf-8")
    result = orchestrator.run(syn("CLM-SYN-001"), steps=steps_with("image_agent", step))
    trace, err = result.step("image_agent"), result.store.error_states[-1]
    assert "FileNotFoundError" in trace.message and "no-such-file.txt" in trace.message
    text = json.dumps(result.to_dict())
    for leaked in (str(ROOT), ROOT.as_posix(), str(ROOT).replace("\\", "\\\\"), str(Path.home())):
        assert leaked not in trace.message and leaked not in err.message
    # the user name as a path component (on CI it is "runner", which "runner_up_score" contains)
    assert not re.search(rf'[\\/]{re.escape(Path.home().name)}(?:[\\/"]|$)', text)


def test_arbiter_that_raises_still_gives_a_rule0_decision():
    def arbiter(store, attempt):
        raise RuntimeError("model client exploded")
    result = orchestrator.run(syn("CLM-SYN-001"), arbiter=arbiter)
    assert result.decision.rule == 0 and result.decision.route == "human_review"
    assert result.step("arbiter").status == "crashed" and result.letter
    assert ErrorState.NEEDS_HUMAN_REVIEW in result.decision.error_states


@pytest.mark.parametrize("exc", [UnicodeDecodeError("utf-8", b"\xff", 0, 1, "bad"), OSError("gone"),
                                 ValueError("no clauses")])
def test_unloadable_contract_gives_a_rule0_decision(monkeypatch, exc):
    def boom():
        raise exc
    monkeypatch.setattr(orchestrator, "contract_clause_ids", boom)
    result = orchestrator.run(syn("CLM-SYN-001"))
    assert result.decision.rule == 0 and result.decision.citations[0] == "C-03"
    assert any("contract clauses could not be loaded" in e.message for e in result.store.error_states)


def test_empty_clause_set_does_not_crash():
    result = orchestrator.run(syn("CLM-SYN-001"), clause_ids=set())
    assert result.decision.route == "human_review" and result.decision.citations[0] == "C-03"


def test_letter_crash_keeps_the_decision(monkeypatch):
    def boom(decision, store):
        raise KeyError("template")
    monkeypatch.setattr(orchestrator, "draft_letter", boom)
    result = orchestrator.run(syn("CLM-SYN-001"))
    assert result.decision.decision == "covered" and result.letter == ""
    assert result.step("letter").status == "crashed"


def test_accepted_regeneration_is_ok_not_failed():
    from vericlaim.arbiter import arbitrate

    def arbiter(store, attempt):
        d = arbitrate(store)
        return d if attempt == 2 else Decision.model_validate(d.model_dump() | {"citations": ["ev-invented"]})
    result = orchestrator.run(syn("CLM-SYN-001"), arbiter=arbiter)
    trace = result.step("arbiter")
    assert trace.status == "ok" and trace.attempts == 2 and trace.rejected_outputs == 1
    assert result.decision.decision == "covered"


def test_steps_and_doc_extractor_together_are_refused():
    with pytest.raises(ValueError):
        orchestrator.run(syn("CLM-SYN-001"), steps=orchestrator.pipeline_steps(), doc_extractor=lambda *a: {})


def test_empty_steps_list_runs_no_agent():
    result = orchestrator.run(syn("CLM-SYN-001"), steps=[])
    assert [s.step for s in result.steps] == ["ingest", "arbiter", "letter"]


# --- the four specialists run at the same time ---------------------------------------


def test_the_specialists_form_one_parallel_group():
    names = [[n for n, _, _ in g] for g in orchestrator._groups(orchestrator.pipeline_steps(), parallel=True)]
    assert names == [["form_agent", "policy_agent", "doc_agent", "image_agent"],
                     ["contract_rag"], ["fraud"], ["consistency"]]
    one_by_one = orchestrator._groups(orchestrator.pipeline_steps(), parallel=False)
    assert all(len(g) == 1 for g in one_by_one) and len(one_by_one) == 7


def test_the_specialists_really_run_at_the_same_time():
    """Each specialist waits until all four have started: run one by one, the first
    would wait for the others until the timeout, then crash."""
    barrier = threading.Barrier(len(orchestrator.PARALLEL), timeout=10)

    def waiting(fn):
        def step(claim, store):
            barrier.wait()
            return fn(claim, store)
        return step
    steps = [(n, waiting(f) if n in orchestrator.PARALLEL else f, needs)
             for n, f, needs in orchestrator.pipeline_steps()]
    result = orchestrator.run(syn("CLM-SYN-001"), steps=steps)
    assert all(result.step(n).status == "ok" and result.step(n).attempts == 1 for n in orchestrator.PARALLEL)
    assert result.decision.decision == "covered" and [s.step for s in result.steps] == ORDER


def test_parallel_run_is_the_one_by_one_run_on_every_claim():
    """Same evidence in the same order, same errors, same trace, same decision and letter."""
    claims = [c for folder in ("data/synthetic-dataset", "eval/dev", "eval/heldout")
              for c in load_claims(ROOT / folder)]
    assert len(claims) == 64
    for item in claims:
        parallel = orchestrator.run(item).to_dict(timings=False)
        assert parallel == orchestrator.run(item, parallel=False).to_dict(timings=False), item.claim.claim_id


@pytest.mark.parametrize("name", sorted(orchestrator.PARALLEL))
def test_parallel_run_is_the_one_by_one_run_when_a_specialist_crashes(name):
    runs = []
    for parallel in (True, False):
        step, _ = crashing(times=2)
        runs.append(orchestrator.run(syn("CLM-SYN-001"), steps=steps_with(name, step),
                                     parallel=parallel).to_dict(timings=False))
    assert runs[0] == runs[1] and runs[0]["decision"]["rule"] == 0


def test_two_specialists_writing_one_id_keep_the_first_and_record_an_error():
    def writer(claim, store):
        store.add(Evidence(evidence_id="ev-form-same", source_type=SourceType.FORM, claim="x", confidence=1))
        return AgentResult("writer")
    steps = [("form_agent", writer, True), ("policy_agent", writer, True)]
    result = orchestrator.run(syn("CLM-SYN-001"), steps=steps)
    assert [e.evidence_id for e in result.store.evidences] == ["ev-form-same"]
    assert any("policy_agent wrote ev-form-same" in e.message for e in result.store.error_states)
    assert result.decision.route == "human_review"
