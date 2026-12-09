# VeriClaim — Team Plan

Target: **Intermediate level** (two modalities, EvidenceStore, contract RAG with citations, explainable fraud score, human review), with a few **Advanced** items (blind arbiter, small review UI) if time allows.

Guiding rule from the brief: a complete, measured chain beats shallow coverage. Every phase below ends with something runnable and tested.

## Git workflow

- Team main branch: `BRANCH_2bsy` on the `PRIVATE` remote. Never push to `origin`/`upstream`.
- One short-lived branch per step: `git checkout -b feat/<step> BRANCH_2bsy`, merge back when its tests pass.
- **Commit after every checkbox** below (small, working, tested). Message style: `feat: ...`, `test: ...`, `fix: ...`, `docs: ...`, `eval: ...`.
- Before pushing: `git pull --rebase PRIVATE BRANCH_2bsy`, then `pytest`, then `git push`.
- Never commit `.env`, API keys, VehiDE images, or real personal data.

## Target layout

```text
vericlaim/
  schemas.py        Pydantic: Claim, Policy, Evidence, EvidenceStore, Decision, error states
  ingest.py         load + validate a claim folder
  agents/
    form_agent.py   form fields -> evidences
    doc_agent.py    repair estimate -> evidences (amount, date, zone)
    image_agent.py  damage images -> evidences (zone, severity)
    contract_rag.py clause retrieval -> contract evidences (C-01..C-05)
  fraud.py          rule-based signals + weighted score
  consistency.py    cross-evidence auditor
  arbiter.py        reads ONLY the EvidenceStore -> Decision
  citations.py      validator: every cited id must exist
  letter.py         draft decision letter
  orchestrator.py   deterministic pipeline, retries, error states
  cli.py            python -m vericlaim run <claim>
tests/
eval/               metrics scripts + held-out cases
results/            example-decision.json, metrics report
```

## Phase 0 — Setup (½ day)

- [ ] `pyproject.toml`/`requirements.txt` (pydantic, pytest, rank-bm25 or scikit-learn, optional fastapi/streamlit), package skeleton → **commit**
- [ ] Extend `.gitignore` with `data/vehide/*` (keep its README), `results/runs/` → **commit**
- [ ] Empty `pytest` passing, team README section "How to run" → **commit**

## Phase 1 — Contracts and schemas

- [ ] Pydantic models mirroring `contracts/evidence-store.schema.json` (id pattern `^ev-...`, confidence 0–1, enums) → **commit**
- [ ] `Decision` model matching `RESULTS_EXPECTATIONS.md` (`decision`, `route`, `fraud_score`, `citations`, `confidence`, `needs_human_review`, `explanation`) → **commit**
- [ ] Error states enum: `invalid_input`, `low_quality`, `extraction_failed`, `citation_invalid`, `needs_human_review` → **commit**
- [ ] Test: `data/sample-claim/expected-evidence-store.json` validates; a bad id is rejected → **commit**

## Phase 2 — Ingestion and validation

- [ ] Load the sample claim format and the synthetic format (`claims.json` + `policies.json`) into one `Claim` model → **commit**
- [ ] Check required fields, attachment existence, supported file types; missing file → flagged, not crash → **commit**
- [ ] Tests: valid claim, missing attachment (CLM-SYN-002 style), unsupported type → **commit**

## Phase 3 — Specialist agents (2 modalities minimum)

Each agent reads only its own files and writes `Evidence` objects with `source_ref` and confidence.

- [ ] **Form agent** (deterministic): incident date, type, declared amount, policy dates in force → **commit**
- [ ] **Document agent**: extract amount, date, damaged zone from the repair estimate (regex first; optional LLM fallback with schema validation + one retry, rejected output logged as `extraction_failed`) → **commit**
- [ ] **Image agent v1**: synthetic SVGs → zone + severity (parse title/desc/red regions) → **commit**
- [ ] **Image agent v2** (stretch): VehiDE-based damage detector or vision LLM on real photos; report accuracy on a VehiDE sample → **commit**
- [ ] Tests per agent, including unreadable/empty file → `low_quality` → **commit**

## Phase 4 — Contract RAG with citations

- [ ] Split `auto-policy-synthetic.md` into clauses `C-01..C-05` → **commit**
- [ ] Retrieval (BM25/TF-IDF, embeddings optional) keyed on incident type + coverage; write `source_type="contract"` evidences that cite the clause id → **commit**
- [ ] Coverage check: incident type vs policy `coverage` list (CLM-SYN-004: mechanical failure on liability-only policy → C-02) → **commit**
- [ ] Test: right clauses retrieved for each of the 4 cases → **commit**

## Phase 5 — Fraud score (explainable)

- [ ] Rule signals, each with a weight and a human-readable reason citing evidence ids, e.g.:
  - declared amount ≠ estimate amount (CLM-SYN-003: 9800 vs 1850)
  - incident date outside policy period / estimate dated before incident
  - declared damage zone ≠ image/estimate zone
  - "major damage" claimed but images show limited damage
  - high amount relative to product → **commit**
- [ ] Score = bounded weighted sum (0–1), review threshold documented; wording never says "fraud", only "signal" (C-04) → **commit**
- [ ] Tests: CLM-SYN-001 low, CLM-SYN-003 high → **commit**

## Phase 6 — Consistency auditor

- [ ] Compare evidences across sources → `consistent` / `ambiguous` / `inconsistent` + issue list → **commit**
- [ ] Test with a perturbed claim (changed date) → **commit**

## Phase 7 — Blind arbiter + citation validator

- [ ] Arbiter takes **only** the EvidenceStore (no file paths available); rules:
  - missing key evidence → `human_review` (C-03)
  - fraud score ≥ threshold or inconsistent → `fraud_review` (C-04), no accusation
  - excluded / not in coverage → `not_covered` (C-02)
  - else `covered`, eligible = estimate − deductible (C-01, C-05) → **commit**
- [ ] Citation validator: any cited id not in the store → `citation_invalid`, decision blocked → **commit**
- [ ] Test: run arbiter with raw files deleted/unavailable → same decision → **commit**
- [ ] Optional LLM arbiter/explainer constrained to cite ids, validated by the same validator → **commit**

## Phase 8 — Orchestrator, letter, CLI

- [ ] Deterministic orchestrator: validate → agents → RAG → fraud → consistency → arbiter → letter; per-step timing, retries, error states recorded → **commit**
- [ ] Letter draft (template-based, cites clauses) → **commit**
- [ ] CLI: `python -m vericlaim run data/sample-claim` and `run-synthetic` writes `results/<claim_id>.json` + `results/example-decision.json` → **commit**

## Phase 9 — Required tests

- [ ] End-to-end tests for the 4 cases match `expected-results.json` (decision, route, fraud risk, required citations) → **commit**
- [ ] Perturbation tests: missing image, contradictory date, invalid LLM/agent output, invented citation → **commit**

## Phase 10 — Evaluation and metrics

- [ ] Build a **held-out** set (≈20–40 new synthetic cases, never used for tuning) with labels → **commit**
- [ ] `eval/run_eval.py`: decision accuracy, routing precision, review/abstention rate, % decisions without valid citation (must be 0), fraud P/R/F1 + confusion matrix, score distribution, extraction exact match, schema errors, latency mean/p95, failure rate per agent, estimated cost per claim → **commit**
- [ ] Save `results/metrics.md` (+ charts) with false positive/negative examples → **commit**

## Phase 11 — Demo (stretch: review portal)

- [ ] Streamlit/FastAPI page: pick a claim → specialist outputs → EvidenceStore with ids → decision, citations, fraud signals → human-review queue → **commit**
- [ ] Demo script: one normal case (SYN-001), one suspect case (SYN-003), one degraded case (missing file) → **commit**

## Phase 12 — Documentation and submission

- [ ] README: install, run, architecture, deterministic vs probabilistic parts, datasets + licenses (VehiDE Apache 2.0) → **commit**
- [ ] Limits, risks, latency and cost section; answers to the defense questions in `SUBMISSION.md` → **commit**
- [ ] Tick `SUBMISSION.md` checklist; 5–8 min presentation → **commit**
- [ ] Final submission to the organizer repo as a `team-XX` branch (separate, deliberate step)

## Suggested split between the two teammates

| Teammate A | Teammate B |
| --- | --- |
| Phase 1 schemas, Phase 2 ingestion | Phase 4 contract RAG |
| Phase 3 form + document agents | Phase 3 image agent (+ VehiDE stretch) |
| Phase 5 fraud, Phase 6 consistency | Phase 7 arbiter + citation validator |
| Phase 10 evaluation | Phase 8 orchestrator/CLI, Phase 11 demo |

Sync points: after Phase 1 (shared schemas, both depend on them) and before Phase 9 (end-to-end tests).
