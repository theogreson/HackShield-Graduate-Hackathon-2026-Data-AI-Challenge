"""Test helper: the store as the real orchestrator builds it (before the arbiter's decision)."""

from vericlaim import orchestrator


def malformed(text, attempt):
    return {"amount_eur": "not a number"}


def build_store(result, perturbation=None):
    bad = perturbation and perturbation.get("type") == "malformed_agent_output"
    return orchestrator.run(result, doc_extractor=malformed if bad else None).store
