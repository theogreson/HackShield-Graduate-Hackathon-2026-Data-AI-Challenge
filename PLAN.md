# VeriClaim — Team 2bsy Plan

**Team:** 2bsy — Samna Wadia (**@theogreson**, AI / RAG / ML), Nassim Ouali (**@NassimOUALI**, software dev)
**Target:** **Intermediate level** (two modalities, EvidenceStore, contract RAG with citations, explainable fraud score, human review) plus a **truly blind arbiter** (mandatory for us). VehiDE model, Streamlit UI and LLM are **stretch goals** (the VehiDE model was done on Thu Dec 10, Phase 6).

Guiding rule from the brief: a complete, measured chain beats shallow coverage. Every phase ends with something runnable and tested.

### Priority gate

| Priority | Scope | Rule |
| :--- | :--- | :--- |
| **P0** | End-to-end flow: Phases 1–5, 7–9; the **4 required cases pass** | Nothing else gets attention until this is green |
| **P1** | Phase 10 evaluation, CLI demo, Phase 12 README + PDF report | Required deliverables |
| **Stretch** | Phase 6 VehiDE model, Streamlit UI, local LLM | **Only after the 4 cases pass.** Exception: launching the Kaggle training run (it trains unattended) if a teammate is idle |

---

## Deadline and timeline

The window closes **"December 11 at midnight"**. 48 h from the Dec 9 00:00 opening = **Fri Dec 11 00:00**, i.e. **Thursday night**. We plan for that; if the organizers confirm Friday 23:59, the extra day is buffer, not scope.

| When | Goal |
| :--- | :--- |
| **Wed Dec 9** | Phases 0–5 done; held-out set frozen (Phase 3); *optional:* VehiDE training launched on Kaggle if a teammate is idle |
| **Thu Dec 10, morning** | Phases 7–9: fraud, consistency, arbiter, orchestrator; the 4 required cases pass end-to-end |
| **Thu Dec 10, 12:00** | **Feature freeze** — only fixes, eval, docs after this |
| **Thu Dec 10, afternoon** | Phase 10 evaluation, Phase 11 demo |
| **Thu Dec 10, evening** | Phase 12 README + PDF report |
| **Thu Dec 10, 22:00** | **Final push to the public fork** + check it on GitHub |

---

## Git workflow

| Remote | Repo | Use |
| :--- | :--- | :--- |
| `private` | `theogreson/hackshield-private` | **Daily work.** `BRANCH_2bsy` tracks it, so plain `git push` goes here. |
| `origin` | `theogreson/HackShield-Graduate-Hackathon-2026-Data-AI-Challenge` (public fork) | **Submission only**: checkpoint pushes and the final push. Visible to other teams. |
| `upstream` | `BendaoudHamza/HackShield-Graduate-Hackathon-2026-Data-AI-Challenge` | Organizers' starter repo — fetch only, never push. |

- Team branch: **`BRANCH_2bsy`** (email format `BRANCH_<squad name>`). Never push to `main`.
- **One branch per feature, always.** Nobody commits directly on `BRANCH_2bsy`; it only receives merges of tested feature branches. Name: `feat/<phase>-<topic>` (e.g. `feat/p2-ingestion`, `feat/p5-contract-rag`), or `fix/<topic>`, `docs/<topic>`, `eval/<topic>`.
- **Commit after every checkbox** on the feature branch (small, working, tested). Style: `feat:`, `test:`, `fix:`, `docs:`, `eval:`.
- **Push the feature branch** to `private` as you go: `git push -u private feat/<phase>-<topic>`.
- **Resolve conflicts on the feature branch, never on `BRANCH_2bsy`:** `git fetch private` → `git merge private/BRANCH_2bsy` → fix conflicts → `pytest` → push.
- **Merge** through a PR into `BRANCH_2bsy` on the private repo (the other teammate takes a quick look when possible), only with `pytest` green. Delete the branch after merging.
- **No force-push** on `BRANCH_2bsy`, ever. Step-by-step commands are in the README, section "Team workflow".
- **Submission** = `git push origin BRANCH_2bsy` (the fork). *Not* the old `team-XX` flow from `COLLABORATION.md`, which the kickoff email replaced.
- Never commit `.env`, API keys, VehiDE images or weights over 50 MB, or real personal data.

---

## Key design decisions (agree before coding)

1. **Decision output has two axes**. Field names follow `RESULTS_EXPECTATIONS.md`:
   - `decision`: `covered` | `not_covered` | `undetermined`. This is the same value `expected-results.json` calls `coverage_decision`; the eval script maps `decision → coverage_decision`, and one test checks that mapping. Documented in the README.
   - `route`: `automatic` | `human_review` | `fraud_review`
2. **Fraud risk is a category plus a score**: `fraud_risk` ∈ `low` | `high` | `unknown`, plus `fraud_score` ∈ [0, 1]. `unknown` = key evidence missing (nothing to compare against). Never say "fraud", only "fraud signals" (C-04).
3. **Arbiter rule order** (first match wins). Coverage and exclusions come **before** fraud:

   | # | Condition | decision | route | fraud_risk | Cite |
   | - | :--- | :--- | :--- | :--- | :--- |
   | 0 | Unrecoverable input / pipeline error | `undetermined` | `human_review` | `unknown` | **C-03** + error state |
   | 1 | Incident type excluded or not in policy coverage | `not_covered` | `automatic` | `low` | the coverage check's clause: **C-02** when excluded (+ coverage evidence) |
   | 2 | Incident date outside policy period | `not_covered` | `automatic` | from score | **C-01** |
   | 3 | Key evidence missing (no estimate or no damage evidence) | `undetermined` | `human_review` | `unknown` | **C-03** |
   | 4 | `fraud_score ≥ threshold` or consistency = `inconsistent` | `undetermined` | `fraud_review` | `high` | **C-01 + C-04** |
   | 5 | Consistency `ambiguous` or confidence < threshold | `undetermined` | `human_review` | from score | C-03 / issue list |
   | 6 | Otherwise | `covered` | `automatic` | `low` | **C-01 + C-05** + evidence ids |

   Eligible amount (rule 6) = estimate − deductible, floored at 0.
   **Rule 0 always cites C-03** (missing evidence requires human review). `Decision.citations` needs at least one entry and an unreadable claim leaves nothing in the store to cite, so without this the arbiter could not build a decision and would crash.

   **Why the two `not_covered` rules report fraud risk differently** (both are frozen in the held-out labels; the report explains this):
   - Rule 1, excluded type (e.g. mechanical failure): the fraud signals compare *damage* evidence (declared zone and severity vs photo, declared amount vs estimate, estimate date vs incident). For a claim type the policy does not cover, those comparisons do not apply, so no fraud assessment is made: `fraud_risk = low`. Mismatches are still listed as consistency issues, visible to anyone reading the case.
   - Rule 2, outside the policy period: this is an ordinary damage claim, so the signals do apply and are reported as computed (`high` when a material contradiction exists). A date contradiction is directly relevant here, since backdating an incident into the policy period is the pattern C-04 targets. The refusal stays automatic, because C-01 already rules out payment.

   The arbiter reads the contract RAG's check evidences for rules 1–2 (`ev-contract-coverage-check`: `in_scope | excluded | not_in_policy | unknown`; `ev-contract-period-check`: `in_period | outside_period | unknown`, where `unknown` ≠ outside, since the sample policy has no dates) and gets clause ids from `clause_for(store, topic)` instead of hard-coding them.
4. **Citations mix two namespaces**: evidence ids (`ev-…`) must exist in the EvidenceStore; clause ids (`C-01`…`C-05`) must exist in the contract. The validator checks both.
5. **Invalid output policy**: reject → log (observable) → regenerate once → if still invalid, set `citation_invalid` / `extraction_failed` and route to `human_review`. Count rejections and regenerations as metrics.
6. **LLM**: the core is deterministic (rules + small models), so it is reproducible with no key. An optional **local LLM** (Ollama via LiteLLM, as the project sheet suggests) for the letter and explanations, with a deterministic fallback when it is unavailable. *(Confirm together.)*
7. **Bilingual zone vocabulary**: claims are in English, the estimate and image text in French. Normalize every zone to one canonical list (`front_left_door`, `front_left_fender`, `front_bumper`, `rear`, …). A zone matches when it is in the same area or overlaps (estimate "fender + door" vs image "door" = consistent).
8. **Truly blind arbiter: one input only.** The fraud aggregator and the consistency auditor **write their results into the EvidenceStore's `fraud` and `consistency` fields** (already in the starter schema). The arbiter's **only** input is the EvidenceStore, as `ARCHITECTURE.md` requires. No side inputs, no paths.
   - Pipeline errors are written to the store too, as an extra `error_states[{state, stage, message, source_ref}]` field, so the blind arbiter can apply rules 0 and 3 without any side input.
   - The starter schema types `fraud.signals` and `consistency.issues` as **lists of strings**. Keep them as readable strings and add extra fields: `fraud.risk`, `fraud.signal_details[{id, weight, reason, evidence_ids}]`, `consistency.issue_details[{reason, evidence_ids}]`. The starter schema doesn't forbid additional properties, so the store **still validates against `contracts/evidence-store.schema.json`**. A test checks this.
9. **Honest claims about results.** The held-out cases are synthetic and generated by us: they test whether rules and perturbation handling behave as designed, **not real-world insurance performance**. No real fraud base rate exists in them. VehiDE metrics (if done) are the only externally labelled numbers. The report says this explicitly.
10. **`confidence`** = the lowest confidence among the evidences (`ev-*`) the decision cites; 0 when it cites none (rule 0). Rule 5 compares it with a documented threshold.
11. **Paths in results are repo-relative with `/`.** `source_ref` values and messages never contain an absolute or machine-specific path (no local folder or user name in published results); a file outside the repo shows only its name. Done at ingestion, so every caller is safe.

---

## Target layout

```text
vericlaim/
  schemas.py        Pydantic: Claim, Policy, Evidence, EvidenceStore, Decision, ErrorState
  zones.py          FR/EN -> canonical damage-zone vocabulary
  ingest.py         load + validate both claim formats
  agents/
    form_agent.py   claim form -> evidences
    doc_agent.py    repair estimate (.txt/.pdf) -> amount, date, zone
    image_agent.py  images -> zone + severity (SVG rasterize / VehiDE model)
    policy_agent.py policy record -> coverage, dates, deductible (source_type="contract")
    contract_rag.py clause retrieval -> contract evidences (C-01..C-05)
  fraud.py          signals + weighted score + risk category
  consistency.py    cross-evidence auditor
  arbiter.py        reads ONLY the EvidenceStore -> Decision (rule table above)
  citations.py      validator for ev-* and C-* ids
  letter.py         draft decision letter
  orchestrator.py   deterministic pipeline, timing, retries, error states
  cli.py            python -m vericlaim run <claim> | run-synthetic | eval
tests/
eval/
  generate_cases.py synthetic case + perturbation generator
  heldout/          frozen held-out cases + labels (never used for tuning)
  run_eval.py       metrics
results/            example-decision.json, synthetic-test-results.md, metrics.md, charts
docs/
  report/           PDF report source + final PDF
models/             README, Kaggle training notebook, VehiDE weights (vehide-yolov8n-seg.pt, 7 MB, committed)
```

---

## Phase 0 — Setup (Wed, ~1 h)

- [x] `requirements.txt` (pydantic, pytest, rank-bm25, pypdf, cairosvg or svglib, pillow, numpy; optional ultralytics, streamlit) + package skeleton → **commit**
- [x] `.gitignore`: `data/vehide/*` + `!data/vehide/README.md`, `results/runs/`, `models/*.pt`, `.venv/` → **commit**
- [x] Empty `pytest` passing; README section "How to run (team 2bsy)" → **commit**

## Phase 1 — Schemas and shared interfaces (Wed) · **sync point**

- [x] Pydantic models mirroring `contracts/evidence-store.schema.json` (id pattern `^ev-[a-z0-9-]+$`, confidence 0–1, `source_type` enum: form/image/pdf/audio/contract) → **commit**
- [x] `Decision` model: `claim_id`, `decision`, `route`, `needs_human_review`, `fraud_score`, `fraud_risk`, `fraud_signals`, `eligible_amount_eur`, `citations`, `confidence`, `explanation`, `error_states` → **commit**
- [x] `ErrorState` enum: `invalid_input`, `low_quality`, `extraction_failed`, `citation_invalid`, `needs_human_review` → **commit**
- [x] **Extended EvidenceStore `fraud` / `consistency` fields** (design decision 8) — `fraud`: `score`, `risk`, `signals[str]`, `signal_details[{id, weight, reason, evidence_ids}]`; `consistency`: `status`, `issues[str]`, `issue_details[{reason, evidence_ids}]`. This is the shared interface, so the arbiter can be built in parallel → **commit**
- [x] Test: an extended store still validates against `contracts/evidence-store.schema.json` → **commit**
- [x] `zones.py` canonical vocabulary + FR/EN synonyms → **commit**
- [x] Tests: `data/sample-claim/expected-evidence-store.json` validates; a bad id is rejected → **commit**

## Phase 2 — Ingestion and validation (Wed)

- [x] Load **both formats** into one `Claim` model:
  - sample claim: nested `incident` / `policy`, attachments as `{type, path}`, policy embedded (`POL-SYN-001` is **not** in `policies.json`);
  - synthetic: `claims.json` + `policies.json`, attachments as **plain strings**, paths relative to `data/synthetic-dataset/`, type **inferred from extension** → **commit**
- [x] `.txt` accepted as a document (the starter's "pdf" is a `.txt`), alongside `.pdf`; images `.svg/.jpg/.png` → **commit**
- [x] Required fields, attachment existence, supported types; missing/unsupported file → flagged error state, never a crash → **commit**
- [x] Tests: valid claim, missing attachment, unsupported type, unknown policy id → **commit**

## Phase 3 — Held-out set, frozen early (Wed) · **@NassimOUALI** (not the one writing fraud rules)

- [x] `eval/generate_cases.py`: ≈30–50 synthetic cases from templates (clean collision, excluded type, missing estimate, date before incident, amount inflation, zone mismatch, severity mismatch, outside policy period, unreadable file, malformed agent output) with labels in the `expected-results.json` format: `coverage_decision`, `route`, `fraud_risk`, `required_citations` → **commit**
- [x] Split: `dev` (may tune on it) / `heldout` (**frozen, committed, never edited after this commit**) → **commit**
- [x] Document in the report that the held-out set was written before the rules were tuned, and that it measures rule behavior on synthetic cases, not real-world performance (design decision 9). Written in [eval/README.md](eval/README.md); the report copies it in Phase 12.

## Phase 4 — Specialist agents (Wed)

Each agent reads only its own files and writes `Evidence` objects with `source_ref` and confidence.

- [x] **Form agent**: incident date, type, description, declared amount → **commit**
- [x] **Policy agent**: coverage list, effective dates, deductible → `contract` evidences (no `policy` source type exists) → **commit**
- [x] **Document agent**: amount, date, zone from the estimate (regex first; optional LLM fallback with schema validation, one regeneration, rejected output logged as `extraction_failed`) → **commit**
- [x] **Image agent v1 (SVG)** · *@theogreson*: rasterize the SVG and measure the **red damage region** for zone (position on the car) and **severity** (area ratio). The SVGs contain no severity text, and the expected value is `moderate`. `<desc>`/`<title>` text only as a labelled weak hint, never as the sole source → **commit**
  - Pixels only: text elements are stripped before rendering. View = left-right symmetry (front/rear) vs asymmetry (side), side left/right by matching the organizers' left-side image and its mirror, rear = amber tail-lights. Zone = box centre on the car layout. Severity = red area vs the organizers' labelled "moderate" box (band 0.4x–2.5x, fixed a priori).
  - Dev images: view, zone and severity 18/18. Held-out not used. ~0.1 s per image.
  - Writes `ev-image-<file>` with `zones`, `severity`, `damage_found`; the caption, if any, is kept as `hint` with `agrees_with_pixels` (a disagreement lowers confidence, never changes the result).
  - Limits: synthetic rendering style only; real photos (.jpg/.png) → `extraction_failed` (needs Phase 6; done: with `ultralytics` installed they are read by the VehiDE model). Report must say the dev/held-out images come from the same generator (issue 4).
- [x] Tests per agent (form, policy, document; image agent tests come with it), including empty/unreadable file → `low_quality` → **commit**

## Phase 5 — Contract RAG with citations (Wed)

- [x] Split `contracts/auto-policy-synthetic.md` into clauses `C-01..C-05` (section-aware) → **commit**
- [x] Retrieval (BM25, embeddings optional) keyed on incident type + coverage + evidence state; write `contract` evidences citing the clause id → **commit**
- [x] Coverage check: incident type vs policy `coverage` (SYN-004: `mechanical_failure` on a liability-only policy → C-02) → **commit**
- [x] Test: the right clauses are retrieved for each of the 4 cases → **commit**

**Outputs for the arbiter** (`vericlaim/agents/contract_rag.py`), all `source_type="contract"`:
- `ev-contract-c-0X`: one per retrieved clause; `attributes.topics` says why (`coverage`, `exclusion`, `evidence_requirement`, `fraud_review`, `deductible`). Use `clause_for(store, topic)` instead of hard-coding clause ids.
- `ev-contract-coverage-check`: `status` ∈ `in_scope` | `excluded` | `not_in_policy` | `unknown`, plus `clause_id` and a readable `reason` (rules 1 and 0).
- `ev-contract-period-check`: `status` ∈ `in_period` | `outside_period` | `unknown`, plus `clause_id` (rule 2). `unknown` (e.g. the sample policy has no dates) must **not** be treated as outside.
- Negation-aware exclusions: C-02 names "collision" only in "*without* an insured collision", so a collision claim is not excluded even though BM25 ranks C-02 first for "collision excluded".

## Phase 6 — VehiDE image model · **STRETCH** · *time-boxed: 3 h of our time*

**Gate:** integrate only after the 4 required cases pass (Phase 9). Launching the Kaggle run earlier is fine if a teammate is idle; it trains unattended.
Trade-off we accept: multimodality is worth **20 pts**. Without a real vision model (SVG + text only) we likely land in the **7–14 band**; with it, 15–20 becomes reachable.

- [x] Kaggle notebook (free GPU, dataset already hosted): convert VehiDE VIA annotations → YOLO; fine-tune **YOLOv8n** (detect or seg) for a few epochs; export weights → **commit notebook** · *@theogreson* `models/vehide_train.ipynb`: YOLOv8n-seg, 7 classes, 90/10 split of VehiDE train (seed 0) to pick the epoch, VehiDE val kept as the test set; one T4, 2 h time box (67 epochs). Weights `models/vehide-yolov8n-seg.pt` (7 MB).
- [x] `image_agent` v2: run the weights on CPU for real photos → damage class, zone, severity; SVG path stays for the synthetic cases → **commit** · `vericlaim/agents/photo_model.py`: damage types, confidence and outline share only. VehiDE has no car-part or severity labels, so zone and severity stay unset and feed no comparison; confidence capped at 0.5, so a real photo always goes to a person (rule 5). Optional: without `ultralytics` a photo is `extraction_failed` as before. Tests stub the model (`tests/test_photo_model.py`).
- [x] Report mAP / precision / recall on VehiDE val + inference latency on CPU → **commit** · `results/vehide/metrics.json` → report section 5.1 and the cover (generated by `build.py`; a test checks the numbers match).
- [x] Fallback if the time box runs out: report SVG-only, document it as a limitation. · Not needed: the model was trained in time. The limitation that remains (real photos are advisory only) is in the report.

## Phase 7 — Fraud score and consistency auditor (Thu morning)

- [x] Signals, each with a weight, a readable reason and the evidence ids it rests on:
  - declared amount vs estimate amount (SYN-003: 9800 vs 1850)
  - **estimate dated before the incident** (SYN-003: 11-18 vs 11-25)
  - declared zone vs image/estimate zone (canonical zones)
  - severity mismatch ("major" vs `moderate` image)
  - incident shortly after policy start / outside the period
  - hedged wording ("alleged") — weak signal, low weight
  → **commit**
- [x] Score = bounded weighted sum (0–1); `fraud_risk` = `unknown` if key evidence is missing, else `high` if ≥ threshold, else `low`; threshold documented. Result **written into `EvidenceStore.fraud`** → **commit**
- [x] Consistency auditor: `consistent` / `ambiguous` / `inconsistent` + issues with evidence ids, **written into `EvidenceStore.consistency`** → **commit**
- [x] Tests: **all 4 cases** (001 low, 002 **unknown, not high** despite the undamaged front image, 003 high, 004 low) + a perturbed changed-date case → **commit**

**How it works** (`vericlaim/comparisons.py`, `fraud.py`, `consistency.py`; both stages read only the store):
- One list of findings feeds both stages, so the fraud score and the consistency status cannot disagree. Each finding has a fraud weight and a consistency level, fixed a priori from C-04 (not fitted):

  | Finding | Weight | Consistency |
  | :- | :- | :- |
  | `amount_overclaim` (declared ≥ 1.5x estimate) · `estimate_before_incident` · `zone_mismatch` (disjoint body regions) | 0.5 (material) | inconsistent |
  | `amount_gap` (+15–50%) · `severity_overstated` · `damage_not_visible` | 0.2 (weak) | ambiguous |
  | `recent_policy` (≤ 30 days after start) | 0.2 | — (not a contradiction) |
  | `hedged_wording` | 0.1 | — |
  | `amount_underclaim` (< 0.5x) · `severity_understated` | 0 (not in the claimant's favour) | ambiguous |

- Score = `min(1, sum of weights)`; **high at ≥ 0.5** (one material contradiction, or weak signals adding up; one weak signal never).
- Out of scope (rule 1: coverage check `excluded` **or** `not_in_policy`, `comparisons.OUT_OF_SCOPE`): score 0, risk `low`, no signals; contradictions stay listed in `consistency` with a "no fraud assessment" note. Key evidence missing (policy, estimate amount or a photo): risk `unknown`, score and signals still reported, consistency `ambiguous` (even for an empty store with nothing to attach an issue to).
- Dev set: `fraud_risk` 20/20 against the labels, consistency status coherent with every expected route. Held-out not used.

## Phase 8 — Blind arbiter + citation validator (Thu morning)

- [x] Arbiter signature is `arbitrate(store: EvidenceStore) -> Decision`: **one input**, with `fraud` and `consistency` already filled in. No paths, no file access, no side inputs. Applies the rule table above → **commit**
- [x] Citation validator: every `ev-*` exists in the store, every `C-*` exists in the contract; failure → reject, log, regenerate once, else `citation_invalid` + `human_review` → **commit**
- [x] Test: run the arbiter with raw files unavailable → same decision → **commit**
- [x] Test: an injected invented citation is rejected → **commit**
- [ ] Optional LLM explainer constrained to the same citations, checked by the same validator → **commit**

**How it works** (`vericlaim/arbiter.py`, `vericlaim/citations.py`):
- `arbitrate(store)` applies rules 0–6 in order and records which one fired in `Decision.rule`. Rule 0 also covers an incomplete pipeline (`fraud`/`consistency` missing), an orchestrator error, a missing incident date or policy, and a coverage check that came back `unknown`. A missing or unreadable attachment is rule 3, not rule 0.
- Clause ids come from the RAG (`clause_for`). Rule 1 cites the clause the coverage check returns (C-02 for an exclusion), and rule 2 cites the period check's clause. The starter ids are used only as a fallback when the RAG could not run.
- `confidence` = the lowest confidence among the cited evidences. **Rule 5 threshold: 0.6.** Covered dev cases cite evidence at ≥ 0.85; an unverifiable check (`unknown`) is 0.5.
- **The sample claim goes to human review (rule 5)**: its policy has no dates, so C-01's period condition cannot be verified (period check `unknown`, 0.5). We think that is the honest outcome; the explanation names the reason.
- Rule 6 also requires a deductible (else the amount cannot be computed) and at least one photo that shows the damage; otherwise rule 5.
- `decide(store)` wraps the arbiter: unknown `ev-*` (not in the store), unknown `C-*` (not in the contract), wrong claim id, or malformed/crashing output → rejected and logged → one regeneration → else a human-review decision with `citation_invalid`, recorded in the store. `CitationReport` counts rejections and regenerations.
- Results: the 4 required cases match `expected-results.json` (incl. required citations; SYN-001 eligible 1550 EUR); dev 20/20 on decision, route, fraud_risk, eligible amount and rule, all 7 rules exercised. Held-out not used.
- Blind test: the store is serialized, the raw files are deleted, all file access is blocked, and the decision is identical.

## Phase 9 — Orchestrator, letter, CLI, required tests (Thu morning)

- [x] Deterministic orchestrator: ingest → agents → policy/RAG → fraud → consistency → arbiter → validator → letter. Per-step timing, retries, error states recorded; the graph always runs to the end → **commit**
- [x] Letter draft (template; cites clauses and evidence ids) → **commit**
- [x] CLI: `python -m vericlaim run data/sample-claim`, `run-synthetic` → `results/<claim_id>.json`, `results/example-decision.json` → **commit**
- [x] **E2E tests for the 4 cases** match `expected-results.json`: `decision` (mapped to `coverage_decision`), `route`, `fraud_risk`, required citations (SYN-003 needs **C-01 and C-04**) → **commit**
- [x] Test the `decision → coverage_decision` mapping → **commit**
- [x] Perturbation tests: missing document, contradictory date, unreadable image, malformed agent/LLM output, invented citation → **commit**
- [x] `results/synthetic-test-results.md`: table of the 4 cases, expected vs obtained. **Required by the email.** → **commit**

## Phase 10 — Evaluation and metrics (Thu afternoon)

`eval/run_eval.py` on the **held-out** set (dev reported separately) → `results/metrics.md` + charts:

- [x] **Decision & routing**: coverage accuracy, route accuracy, precision per route, human-review/abstention rate, decisions without a valid citation (**must be 0**) → **commit**
- [x] **Fraud**: precision / recall / F1 on `high` vs not-high (`unknown` reported separately), confusion matrix, score distribution + threshold, false-positive **and false-negative** examples → **commit**
- [x] **Extraction & evidence**: exact match per extracted field, % of citations existing, % of citations that **support** the conclusion (manual check on a sample: [results/citation-support-check.md](results/citation-support-check.md)), schema errors, regenerated outputs → **commit**
- [x] **Operations**: mean and p95 latency per claim and per agent, failure rate per agent, estimated cost per claim (local = compute only; LLM tokens if used), behavior with a missing image/document/**model unavailable** → **commit**
- [x] **Errors per stage**: which agent caused each wrong decision → **commit**
- [x] **Validity statement** at the top of `results/metrics.md`: synthetic, self-generated cases; they measure rule behavior, not real-world performance (design decision 9) → **commit**

Notes from the first held-out run (2026-12-09, `python -m eval.run_eval`):

- Held-out: 40/40 on all four fields, 0 invalid citations, fraud F1 1.0, 0 crashes, mean 81 ms per claim. This is expected rather than impressive: the labels come from the same rule table the arbiter implements, on cases from the same 20 templates. It shows that the rules are implemented as written. **The held-out set gives no wrong decision and no false positive to show in the report**, which the email asks for.
- Manual citation check: 33/35 citations support their conclusion. Three non-blocking findings for the arbiter are listed in [results/citation-support-check.md](results/citation-support-check.md); none changes a decision. All three were then fixed in `vericlaim/arbiter.py` (PR #15), as the status note at the end of the check file says.
- Charts are left to the report (Phase 12): `results/metrics.json` holds every number, including the fraud scores per case.

## Phase 11 — Demo (Thu afternoon)

- [x] **CLI demo (P1, required)**: readable console output per claim (specialist outputs → EvidenceStore ids → decision, citations, fraud signals) → **commit** · `python -m vericlaim demo`
- [x] Demo script (5–8 min): normal case (SYN-001), suspect case (SYN-003), degraded case (missing file) → **commit** · [docs/demo-script.md](docs/demo-script.md)
- [x] *Stretch:* Streamlit app: pick or upload a claim → specialist outputs → EvidenceStore with ids → decision, citations (clickable to evidence/clause), fraud signals → human-review queue → metrics page → **commit** · `portal/app.py` (UI) and `portal/review.py` (no Streamlit import, tested without it); the evaluation sets run with the harness's perturbation from `cases-meta.json`, as `eval.run_eval` does; "test a claim" runs on a temporary copy of `data/`; `tests/test_portal.py` (AppTest for the pages, skipped without Streamlit)

## Phase 12 — Documentation, report, submission (Thu evening)

- [x] README: install, run, architecture, deterministic vs probabilistic parts, datasets + licenses (VehiDE Apache 2.0), how to reproduce the metrics → **commit**
- [x] Limits, risks, latency, cost; answers to the defense questions in `SUBMISSION.md` → **commit**
- [x] **PDF report** (`docs/report/`), required sections:
  1. Table: team name **2bsy**, members, emails
  2. Project description
  3. Architecture and workflow
  4. Datasets and sources (+ licenses)
  5. Models, algorithms, technologies
  6. Modifications to the starter project
  7. Test cases and experimental protocol
  8. Results and metric evaluation (opens with the validity statement: synthetic tests, not real-world performance)
  9. Examples: correct predictions, errors, false positives
  10. Fraud-detection performance
  11. Decision accuracy and human-review rate
  12. Processing time, estimated cost, limitations
  13. Challenges and future improvements
  → **commit** · `python docs/report/build.py` (numbers from `results/metrics.json`; boundary probes `python -m eval.probes`)
- [x] Tick the `SUBMISSION.md` checklist; secrets/PII scan of the repo → **commit**

**Boundary probes** (`eval/probes.py`, pinned by `tests/test_probes.py`, report section 9): 12 hand-made edge cases on `CLM-SYN-001`, judged against what a claims handler would expect rather than our rule table. They were written after the held-out set was frozen, by looking for failures, so they stay out of `eval/` and out of the headline metrics. They found one real bug: an estimate whose date could not be read (English labels, no date, a date in words, 31/02/2026) was still paid 1550 EUR automatically. Fixed in PR #17 (English labels read; any attachment read only in part now blocks an automatic payout, rule 5); the date probes were added to the report in PR #19.

**Attacks, out-of-domain claims and fairness** (`eval/attacks.py`, pinned by `tests/test_attacks.py`, report section 9.3, `results/attacks.md`): the three adversarial tests the project sheet suggests, as 21 one-change attacks on `CLM-SYN-001` plus two sweeps (4 identities, and an injected instruction, on all 44 claims: 0 of 220 decisions changed). Written after the held-out set was frozen; not in the headline metrics. Three bugs found and fixed: (1) an estimate with two different totals kept the first one silently, and a PDF with an invisible white second total above the visible one paid 9550 EUR automatically for an 1850 EUR repair; `doc_agent` now records two different values for one field as `extraction_failed` (confidence 0.5, both values named), so rule 5 sends the claim to a person; (2) a kitchen fire, a boat or a phone described on an auto policy was paid as a car claim; `form_agent` now records home, boat, device and luggage words, and `comparisons._domain` makes a description that names them and no vehicle word ambiguous (rule 5); (3) an estimate listing "Total pieces", "Total main d'oeuvre" and "Total HT" above "Total" was read as the parts alone (666.67 EUR), so an honest claim went to fraud review; `doc_agent._rank` now prefers the grand total (TTC, total due), then a plain total, then item totals, then totals before tax. No fix changed a label or a metric on the required, dev or held-out cases. A last jury-style audit (Fri 2026-12-11, from a fresh clone: every README command, 29 hand-broken claims, every portal widget) found a fourth: the policy lists `theft` and `glass`, the contract has only a collision clause, and BM25 still returned C-01 through words like "covered", so a theft claim was paid under the collision clause; `contract_rag` now drops a coverage hit whose clause does not name the coverage, the coverage check is `unknown` and rule 0 sends the claim to a person (`tests/test_contract_rag.py`). The same audit made `-v` work after the command and made a missing path or an empty dataset a clear error instead of a claim called UNKNOWN.
**Final test** (`eval/final_test.py`, pinned by `tests/test_final_test.py`, report section 8.2, `results/final-test.md`): 200 new cases from the 20 templates (10 each), seed 20261211 fixed before the first run, generated in a temporary folder so they are never in `eval/`. Scored once, with 95 % Wilson intervals: 200/200 all four fields correct (98.1-100 %), 0 wrong decisions, 0 crashes, 0 invalid citations among 1005. A 100 % on 40 cases only says the true rate is above about 91 %; on 200 it says above 98 %. Same templates and labels as dev and held-out, so it measures the variety inside each template, not new kinds of claims.
**Parallel specialists** (`vericlaim/orchestrator.py`, `tests/test_orchestrator.py`), the brief's "orchestration parallele": the form, policy, document and image agents read only the claim, never the store, so they run in threads, each on its own empty store, and their writes are merged in the fixed order; the contract RAG is the first step that reads the store. `run(..., parallel=False)` runs them one by one; a test checks that both give the same result (evidence order, errors, trace, decision, letter) on all 64 claims and when any specialist crashes, and a barrier test checks that the four overlap. Measured: no speed gain on a CPU (mean 77 ms one by one, 77-80 ms in parallel, on the 44 claims): the image agent takes about 90 of the 95 ms, and the agents are Python code that holds the interpreter lock.
- [ ] **Final submission:** `git push origin BRANCH_2bsy` by **Thu 22:00**, then open the fork on GitHub and verify the latest commit and the PDF are there.

---

## Work split

Split by profile: **@NassimOUALI** (software dev) owns the pipeline plumbing, deterministic rules and app; **@theogreson** (AI / RAG / ML) owns the models, retrieval, scoring and metrics. The held-out set is built by @NassimOUALI because @theogreson writes the fraud rules.

| @NassimOUALI — software dev | @theogreson — AI / RAG / ML |
| :--- | :--- |
| Phase 1 schemas + interfaces (**together**) | Phase 1 schemas + interfaces (**together**) |
| Phase 2 ingestion + validation | Phase 5 contract RAG (clause split, BM25/embeddings, coverage check) |
| Phase 3 held-out set + case generator (frozen before rules exist) | Phase 4 image agent v1 (SVG damage region, zone, severity) |
| Phase 4 form, policy, document agents | Phase 7 fraud score + consistency auditor (written into the store) |
| Phase 8 blind arbiter + citation validator | Phase 8 optional LLM explainer (same citation validator) |
| Phase 9 orchestrator, letter, CLI, E2E + perturbation tests | Phase 10 evaluation and metrics (held-out + dev) |
| Phase 11 CLI demo (+ Streamlit, stretch) | Phase 6 VehiDE model (stretch) |
| Phase 12 README + report (architecture, workflow, modifications) | Phase 12 report (models, datasets, results, fraud performance) |

**Sync points:** after Phase 1 (schemas + interfaces), before Phase 9 (end-to-end), Thu 12:00 feature freeze.
