"""Test helper: run every stage that fills the store, in pipeline order (Phase 9 replaces it)."""

from vericlaim import consistency, fraud
from vericlaim.agents import contract_rag, doc_agent, form_agent, image_agent, policy_agent


def malformed(text, attempt):
    return {"amount_eur": "not a number"}


def build_store(result, perturbation=None):
    store = result.new_store()
    if result.claim is None:
        return store
    for agent in (form_agent, policy_agent, image_agent):
        agent.run(result.claim, store)
    bad = perturbation and perturbation.get("type") == "malformed_agent_output"
    doc_agent.run(result.claim, store, extractor=malformed if bad else doc_agent.regex_extract)
    contract_rag.run(result.claim, store)
    fraud.run(result.claim, store)
    consistency.run(result.claim, store)
    return store
