# VeriClaim — team 2bsy

<p align="center"><img src="docs/banner.svg" width="900" alt="VeriClaim, team 2bsy: three sources, one blind arbiter, every citation checked. Final test 200 of 200 fresh cases, 0 invalid citations among 1005, 21 of 21 attacks pass, about 100 ms and 0 EUR per claim"></p>

<p align="center">
  <a href="https://vericlaim-2bsy.streamlit.app/"><img src="https://img.shields.io/badge/%E2%96%B6%20live%20demo-vericlaim--2bsy.streamlit.app-2ea043?style=for-the-badge&labelColor=0a1428" alt="Open the live demo"></a>
</p>
<p align="center">
  <a href="https://drive.google.com/file/d/1xQdlRSvDNA85y3JvJjAc6-f-uBiyAqJ8/view?usp=sharing"><img src="https://img.shields.io/badge/%E2%96%B6%20portal%20video-2%20min-f6cf3f?style=for-the-badge&labelColor=0a1428" alt="Watch the 2-minute portal video"></a>
  <a href="https://drive.google.com/file/d/1bZc1aAI4ZjmzdGa04dfQ2PPp4r_e658_/view?usp=sharing"><img src="https://img.shields.io/badge/%E2%96%B6%20pipeline%20video-3%20min-f6cf3f?style=for-the-badge&labelColor=0a1428" alt="Watch the 3-minute pipeline video"></a>
  <a href="docs/report/report.pdf"><img src="https://img.shields.io/badge/report-PDF-3d6ee8?style=for-the-badge&labelColor=0a1428" alt="Read the report (PDF)"></a>
  <a href="#review-portal"><img src="https://img.shields.io/badge/review%20portal-Streamlit-e6ecf8?style=for-the-badge&labelColor=0a1428" alt="The review portal"></a>
  <a href="#for-the-jury"><img src="https://img.shields.io/badge/jury-start%20here-2ea043?style=for-the-badge&labelColor=0a1428" alt="For the jury: start here"></a>
</p>
<p align="center">
  <img src="https://img.shields.io/badge/python-3.11%20%7C%203.12%20%7C%203.13-3d6ee8" alt="Python 3.11, 3.12 and 3.13">
  <a href="https://github.com/theogreson/HackShield-Graduate-Hackathon-2026-Data-AI-Challenge/actions/workflows/tests.yml?query=branch%3ABRANCH_2bsy"><img src="https://github.com/theogreson/HackShield-Graduate-Hackathon-2026-Data-AI-Challenge/actions/workflows/tests.yml/badge.svg?branch=BRANCH_2bsy" alt="Tests: CI on Linux, macOS and Windows"></a>
  <img src="https://img.shields.io/badge/tested%20on-Linux%20%C2%B7%20macOS%20%C2%B7%20Windows-3d6ee8" alt="Tested on Linux, macOS and Windows">
  <img src="https://img.shields.io/badge/API%20key-none-2ea043" alt="No API key">
  <img src="https://img.shields.io/badge/decisions-deterministic%2C%20cited-2ea043" alt="Deterministic, cited decisions">
  <img src="https://img.shields.io/badge/data-synthetic%20only-8fa3c8" alt="Synthetic data only">
</p>

> AXA HackShield Graduate Hackathon 2026, Data & AI challenge. **Jury: start with [For the jury](#for-the-jury)**, then the two demo videos, [the pipeline (3 min)](https://drive.google.com/file/d/1bZc1aAI4ZjmzdGa04dfQ2PPp4r_e658_/view?usp=sharing) and [the review portal (2 min)](https://drive.google.com/file/d/1xQdlRSvDNA85y3JvJjAc6-f-uBiyAqJ8/view?usp=sharing), and the report, [docs/report/report.pdf](docs/report/report.pdf). The organizers' starter-kit README is kept unchanged at the end: [The organizers' starter kit](#the-organizers-starter-kit-vericlaim-hackathon).

Our submission is a deterministic multi-agent pipeline that turns a car claim (form, repair estimate,
photos, policy) into a decision a claims handler can check line by line. It outputs a coverage
decision and a route, an explainable fraud score, the citations (evidence ids and contract clauses)
and a draft letter. The arbiter is **blind**: its only input is the EvidenceStore. Anything the evidence
cannot settle goes to a person. It has every item of the brief's advanced level: a multimodal chain,
parallel orchestration (the four specialists run at the same time), the blind arbiter, and a review
portal with an evaluation dashboard ([portal/](portal/)).

**Why a claims team would want it**

- **It never pays or refuses on a guess.** On 200 fresh claims it decided 70 without a person and got none of
  them wrong; every claim it could not settle went to a person, with the reason and the evidence already gathered.
- **Every sentence can be checked.** Each statement of a decision cites an evidence id or a contract clause, and a
  validator rejects any citation that does not exist: 0 invalid among 1,005 on the final test. The arbiter never
  sees the raw files, so an instruction hidden in a claim cannot reach it: 0 of 220 injection or identity
  variants change a decision.
- **It is fast, free and private.** About 100 ms per claim on one CPU, 0 EUR, no API key, nothing sent anywhere.

<img src="docs/portal.gif" width="820" alt="The review portal in eight steps: a claim decided live with a 3D car marking each source's damage zone, the fraud-review claim file, the sources compared, the evidence trail down to the line of the file, what would change the decision, an attack run live, the final test with its intervals, and what it could mean for a claims team">

_The [review portal](#review-portal), on the synthetic claims: see where each source places the damage, read why, follow every citation to its file line, see what would change the decision, run an attack live, check the metrics and what they could mean for a claims team._

**At a glance** (from `results/`; `tests/test_readme.py` checks every number below against those files)

| What | Result |
| :--- | :--- |
| The 4 required cases | 4 / 4: decision, route, fraud risk and required clauses as expected |
| Held-out set: 40 cases, frozen before any rule existed | 100 % all four fields correct; 0 invalid citations among 203 |
| Final test: 200 fresh cases, drawn once, nothing tuned on them | 100 % all four fields correct (95 % interval 98.1-100 %); 0 wrong decisions, 0 crashes |
| Fraud review, high versus not high (held-out) | precision 1.00, recall 1.00 |
| Degraded inputs (missing file, unreadable photo, invented citation...) | 7 / 7 handled as designed, 0 crashes |
| Attacks: prompt injection, tampering, out-of-domain, fairness | 21 / 21 pass; 3 bugs found and fixed; 0 of 220 identity or injection variants change a decision |
| Real-photo damage model, on VehiDE's validation split (never trained on) | outline mAP50 0.41, box mAP50 0.45 |
| Time and cost per claim | about 100 ms on one CPU, 0 EUR: no API key, no LLM |

The cases are synthetic (the final test's too) and their labels follow the arbiter's rule table, so a perfect score shows the
rules and the error handling work as designed, not real-world fraud detection (report section 8).
VehiDE's are the only labels we did not write.

| Read | For |
| :--- | :--- |
| [docs/report/report.pdf](docs/report/report.pdf) | the report: architecture, protocol, results, examples, fraud, limits |
| [results/metrics.md](results/metrics.md) | every metric, held-out and dev |
| [results/final-test.md](results/final-test.md) | the final test: 200 fresh cases, with 95 % intervals |
| [results/synthetic-test-results.md](results/synthetic-test-results.md) | the 4 required cases and 7 perturbations |
| [results/attacks.md](results/attacks.md) | 21 attacks: prompt injection, tampered estimates, non-car claims, the claimant's identity, other layouts |
| [results/example-decision.json](results/example-decision.json) | one decision file (`CLM-SYN-001`) |
| [portal/app.py](portal/app.py) | the review portal: 3D source comparison, evidence trail, what-ifs, attack lab, metrics ([below](#review-portal)) |
| [MODEL_CARD.md](MODEL_CARD.md) | the decision pipeline and the VehiDE damage model: intended use, performance, limits, licence |
| [DATA_CARD.md](DATA_CARD.md) | every dataset: origin, splits, what it can and cannot measure, privacy |
| [SUBMISSION.md](SUBMISSION.md) | the checklist, with our answers to the defense questions |
| [Demo video: the pipeline (3 min)](https://drive.google.com/file/d/1bZc1aAI4ZjmzdGa04dfQ2PPp4r_e658_/view?usp=sharing) | a suspicious claim, a missing file, a real photo read by our damage model, the traceability check |
| [Demo video: the review portal (2 min)](https://drive.google.com/file/d/1xQdlRSvDNA85y3JvJjAc6-f-uBiyAqJ8/view?usp=sharing) | a claim decided live, the sources compared, the evidence trail to the file line, a claim changed and rerun, an attack run live, the final test |
| [docs/demo-script.md](docs/demo-script.md) | the 5–8 minute demo |
| [PLAN.md](PLAN.md) | design decisions and the phase-by-phase plan |

## For the jury

After the [install](#install-and-run) (one `pip install`, no API key), three commands cover your test sequence:

```bash
python -m vericlaim run-synthetic           # the 4 required cases + 7 perturbations, compared with the expected results
python -m vericlaim demo                    # a normal, a suspicious and a missing-file claim, step by step, with evidence ids
python scripts/traceability_check.py        # the guide's 5-step traceability check on a random decision (--all: all 44)
```

**In a browser, nothing to install:** the [live demo](https://vericlaim-2bsy.streamlit.app/) (Streamlit Community Cloud; the first visit can take
about 30 s while the app wakes up). Locally: `pip install -r portal/requirements.txt`, then `streamlit run portal/app.py`.
The [review portal](#review-portal) runs the same pipeline live: open any claim, click a citation to see
the evidence or the clause, change a claim and rerun it.

**Your own perturbed test.** Copy the data, break something in the copy, and run it (results go to the
copy, not to `results/`):

```bash
python -c "import shutil; shutil.copytree('data', 'my-test')"
# edit my-test/synthetic-dataset/claims.json: remove an attachment, change a date, point to a missing or broken file
python -m vericlaim run my-test/synthetic-dataset --out my-test/out
```

Each claim ends with a decision, a plain-language reason, and the recorded error states in
`my-test/out/<claim_id>.json`. A claim that cannot be decided goes to a person; nothing crashes.

| Criterion (points) | Where it is | How to check it |
| :--- | :--- | :--- |
| Prototype works and complete (25) | the full chain in [vericlaim/orchestrator.py](vericlaim/orchestrator.py): the four specialists run in parallel, merged in a fixed order; a crashed step retried once then recorded as an error state; one JSON file per claim | `run-synthetic` (exit code 1 on any mismatch); the perturbed test above; report sections 7–8 |
| Multimodal approach (20) | form (JSON), repair estimate (`.txt`/`.pdf`, [doc_agent](vericlaim/agents/doc_agent.py)), photos (SVG pixel rules in [image_agent](vericlaim/agents/image_agent.py); real photos through our VehiDE model, [photo_model](vericlaim/agents/photo_model.py)), contract ([contract_rag](vericlaim/agents/contract_rag.py)); conflicts between them in [comparisons.py](vericlaim/comparisons.py): amount, dates, damage zone, severity, a description that names no vehicle | `python -m vericlaim demo --case suspect`; report sections 3, 5 and 5.1 (VehiDE test metrics) |
| Fraud and decision (15) | [fraud.py](vericlaim/fraud.py): fixed weights, each signal with its reason and evidence ids, review threshold 0.5; the [arbiter](vericlaim/arbiter.py)'s rule table; a person decides every uncertain case | report section 10 (precision, recall, confusion matrix, score distribution) and 9.2 (a false positive and the other failure modes) |
| Evaluation and metrics (15) | held-out set frozen before any rule existed ([eval/heldout](eval/heldout), hash-checked), dev set, a final test on 200 fresh cases drawn once with 95 % intervals, 7 perturbations, failure rate per agent, 12 boundary probes, 21 attacks (prompt injection, tampering, out-of-domain, fairness) with two sweeps over all 44 claims: 0 of 220 decisions changed | `python -m eval.run_eval` → [results/metrics.md](results/metrics.md); `python -m eval.final_test` → [results/final-test.md](results/final-test.md); `python -m eval.probes`; `python -m eval.attacks` → [results/attacks.md](results/attacks.md); report sections 7–9 |
| Traceability (10) | schema [contracts/evidence-store.schema.json](contracts/evidence-store.schema.json) and [schemas.py](vericlaim/schemas.py); the validator that rejects a citation not in the store or the contract ([citations.py](vericlaim/citations.py)); the blind arbiter, `arbitrate(store)` | `python scripts/traceability_check.py --all`; [tests/test_blind_arbiter.py](tests/test_blind_arbiter.py) |
| Code and docs (10) | more than 550 tests, run on Linux, macOS and Windows by [CI](.github/workflows/tests.yml), the schemas, every error state and design choice documented ([PLAN.md](PLAN.md), the report) | `pytest` |
| Presentation (5) | the demo videos ([pipeline](https://drive.google.com/file/d/1bZc1aAI4ZjmzdGa04dfQ2PPp4r_e658_/view?usp=sharing), [portal](https://drive.google.com/file/d/1xQdlRSvDNA85y3JvJjAc6-f-uBiyAqJ8/view?usp=sharing)), the report, the [review portal](#review-portal), the `demo` command, [SUBMISSION.md](SUBMISSION.md) with our answers to the defense questions | |

The numbers come from synthetic cases we generated: they show the rules and the error handling work as
designed, not real-world fraud detection. The report says this up front (section 8); the VehiDE metrics
are the only ones measured against labels we did not write.

## Install and run

Requires Python 3.11+ (tested on 3.11, 3.12 and 3.13). No API key is needed. On **macOS and Linux**,
install the Cairo library first: `pycairo` (it renders the SVG photos) has a prebuilt wheel only for
Windows, so pip compiles it there.

```bash
brew install cairo pkg-config                          # macOS
sudo apt-get install -y libcairo2-dev pkg-config       # Debian / Ubuntu  (Fedora: sudo dnf install cairo-devel pkgconf)
```

Then, on every system (Windows needs nothing else):

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate    Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
pytest
```

On Windows, run `python` (the venv's interpreter) and **not** `python3`, which starts the system Python
from the Microsoft Store without our packages.

**Optional: real photos.** Real photos (`.jpg`, `.png`) are read by the damage model we trained on VehiDE
(`models/vehide-yolov8n-seg.pt`, YOLOv8n-seg) when Ultralytics is installed. It brings PyTorch (about
1 GB; on Linux without a GPU, install the CPU build first:
`pip install torch --index-url https://download.pytorch.org/whl/cpu`).

```bash
pip install ultralytics
```

Without it, a real photo is recorded as `extraction_failed` and the claim goes to a person. With it, the
model's findings (damage types, confidence, share of the photo) are attached as evidence, and the claim
still goes to a person: a model reading never pays a claim on its own. The tests switch the model off,
so they give the same results either way.

```bash
python -m vericlaim demo                          # readable walk-through: normal, suspect and missing-file cases
python -m vericlaim run data/sample-claim         # one claim -> results/CLM-DEMO-001.json
python -m vericlaim run data/synthetic-dataset    # every claim of a dataset
python -m vericlaim run-synthetic                 # the 4 required cases + perturbations (exit code 1 on a mismatch)
```

Each `results/<claim_id>.json` holds the decision, the draft letter, the evidence store and a per-step
trace. Add `-v` to see rejected outputs and retries.

`demo` prints, per claim, the pipeline steps, every agent's evidences with their ids (`*` = cited by the
decision), the error states, the consistency issues and fraud signals with the evidence they compare, and
the decision with each citation resolved to what it says. It writes nothing. Options:
`--case normal|suspect|missing-file`, `--claim <id>` with a dataset path, `--letter`, `--full` (every
retrieved clause), `--pause` (Enter between cases), `--no-color`.

## Review portal

A claims handler's view of the same pipeline, in the browser: **[live demo](https://vericlaim-2bsy.streamlit.app/)**, or locally (Streamlit, optional):

```bash
pip install -r portal/requirements.txt    # requirements.txt + Streamlit
streamlit run portal/app.py               # opens http://localhost:8501
```

![Compare sources on CLM-SYN-003: a 3D car with the claim form, repair estimate, photo and policy panels, each quoting the file line it was read from](docs/portal.png)

- **Overview**: one claim decided live when the page opens, a 3D car (drawn by the portal itself, no
  library, no network) marking where each source places the damage, and the headline figures read
  from `results/`.
- **Claims queue**: the required cases, the held-out and dev sets or the sample claim, each run live,
  with the route, fraud score, rule and whether it matches its label. Select a row to open the claim file.
- **Claim file**: the decision and why; every citation opens on the evidence it names or the contract
  clause; the claim form, photo and estimate; fraud signals and consistency issues with their evidence
  ids; the full EvidenceStore by agent; the pipeline trace and error states; the draft letter; the
  decision JSON. A claim sent to a person gets a reviewer form; the log can be downloaded. Also in the
  claim file: a replay of the run step by step from its trace; **Compare sources** (the 3D car, or 2D,
  with one panel per source quoting the line it was read from); the **evidence trail** from the
  decision to the rule, the citation and its file line (a JSON field by its line number:
  `claims.json · line 22 (/estimated_amount_eur)`); **tamper with this claim**; and **what would
  change this?**, each change run through the real pipeline.
- **Test a claim**: change a required case (date, type, description, amount, policy, the estimate text,
  remove or upload a photo) and see what changes in the decision. It runs on a temporary copy of
  `data/`; the repository is never modified.
- **Attack lab**: the stored attacks (injection, tampering, out-of-domain claims, identity) with their
  verdicts; any of them can be run live, with the untouched and attacked decisions side by side.
- **Evaluation**: the held-out metrics, the final test with its 95 % intervals, routes, fraud confusion
  matrix, time per step, the degraded inputs, the 21 attacks and the VehiDE model, read from `results/`.
  At the end, what it could mean for a claims team: the final test's share decided without a person and
  the hours per 1,000 claims for the minutes per claim set on a slider (an assumption, labelled as one).

Nothing leaves the machine: no API key, no external call. `tests/test_portal.py` checks every page
(skipped when Streamlit is not installed).

## Reproduce every number

```bash
python -m vericlaim run-synthetic     # results/synthetic-test-results.md, example-decision.json, CLM-*.json
python -m eval.run_eval               # results/metrics.md + metrics.json (held-out headline, dev separately)
python -m eval.probes                 # the 12 boundary probes quoted in the report
python -m eval.attacks                # results/attacks.md + attacks.json: the 21 attacks and the 2 sweeps (~30 s)
python -m eval.final_test             # results/final-test.md + .json: 200 fresh cases, 95 % intervals (~25 s)
python scripts/traceability_check.py --all   # the jury's traceability check on all 44 decisions
python docs/report/build.py           # regenerates the report's tables and charts, then the PDF (needs XeLaTeX)
python scripts/check_phase.py all     # every phase: its tests, then a short readable demo
```

The damage model is trained and measured on Kaggle (free GPU) with
[models/vehide_train.ipynb](models/vehide_train.ipynb), whose `metrics.json` output is committed as
[results/vehide/metrics.json](results/vehide/metrics.json).

The held-out set (`eval/heldout/`, 40 cases) was frozen before any decision rule existed; a test fails if
one of its files changes. We tuned only on `eval/dev/` (20 cases). See [eval/README.md](eval/README.md).

## Architecture

```mermaid
flowchart LR
  C["Claim file<br/>form, estimate, photos, policy"] --> I["Ingestion<br/>and validation"]
  I --> F["Form agent"] & P["Policy agent"] & D["Document agent"] & G["Image agent"]
  F & P & D & G --> E[("EvidenceStore")]
  E <--> R["Contract RAG, fraud score,<br/>consistency auditor"]
  E --> A{{"Blind arbiter<br/>reads only the store"}}
  A --> V["Citation validator"]
  V -- "rejected: regenerate once" --> A
  V --> O["Decision, route, letter"]
```

<details><summary>The same diagram as text</summary>

```text
claim ─> ingestion ─┬─> form agent ─────┐
                    ├─> policy agent ───┤
                    ├─> document agent ─┼─> EvidenceStore <─> contract RAG, fraud score, consistency auditor
                    └─> image agent ────┘          │
                                                   v
                     blind arbiter (reads only the store) ─> citation validator ─> decision, route, letter
                          ^                                        │
                          └──────── rejected: regenerate once ─────┘
```
</details>

The coordinator is code (`vericlaim/orchestrator.py`). The four specialists read only the claim, so they
run at the same time, each on its own empty store, and their evidence is merged in a fixed order: the
result is exactly that of a one-by-one run (a test compares the two on all 64 claims). Every step is
timed; a crashed step is retried once and then recorded as an error state in the store. The arbiter (`vericlaim/arbiter.py`)
applies a fixed rule table (first match wins, coverage before fraud): 0 input or pipeline error,
1 excluded, 2 outside the policy period, 3 key evidence missing, 4 fraud signals or contradictions,
5 ambiguous (including a description that names no vehicle), low confidence, an attachment only partly
read (including two different totals in one estimate) or an invalid claim-form field, 6 covered. The validator
(`vericlaim/citations.py`) rejects any citation that is not in the store or the contract.

**Deterministic and probabilistic parts.** Everything is deterministic: regular expressions, a pixel
analysis of the SVG photos, BM25 retrieval with negation-aware exclusion checks, fixed fraud weights and
a rule table. The same input always gives the same decision. No model is sampled and no LLM is called.
Confidences are fixed per kind of extraction and compared with a threshold (0.6); they are not
calibrated probabilities. The one learned component is the optional VehiDE damage model for real
photos: its output is a statistical estimate, so its readings get a fixed confidence of 0.5 and never
decide on their own.

## Data and licences

- `data/sample-claim/` and `data/synthetic-dataset/`: the organizers' synthetic demo data.
- `eval/dev/` and `eval/heldout/`: synthetic cases we generated (`eval/generate_cases.py`, 20 templates).
- VehiDE (Apache 2.0): trains and tests the damage model for real photos. No VehiDE photo is in this
  repository; the notebook reads them on Kaggle.
- No personal data anywhere: every name, policy and amount is invented.
- Libraries: Pydantic (MIT), rank-bm25 (Apache 2.0), pypdf (BSD-3), NumPy (BSD-3), Pillow (MIT-CMU),
  svglib (LGPL-3.0), ReportLab and rlPyCairo (BSD), pycairo (LGPL-2.1 or MPL-1.1), jsonschema (MIT),
  pytest (MIT). Optional, for real photos: Ultralytics (AGPL-3.0) and PyTorch (BSD-3).

## Latency, cost, limits and risks

- **Latency**: about 100 ms per claim on average and about 200 ms at p95 on one local CPU; the SVG
  rasterization in the image agent is about 95 % of it ([results/metrics.md](results/metrics.md)).
- **Cost**: no model API is called, so 0 tokens and 0 EUR per claim; only local CPU time.
- **Impact** (an illustration, not a forecast): on the final test, 70 of the 200 claims (35 %) were
  decided without a person, with 0 wrong decisions; that share comes from our template mix, not from a
  real portfolio. If a person needs M minutes to read such a claim from scratch (our assumption, not a
  measurement), 1,000 claims at that share free about 58 hours for M = 10, 175 for 30 and 350 for 60,
  less the time to sign off the draft letters. A claim sent to a person arrives with the reason and
  every cited evidence; how much review time that saves was not measured.
- **Limits**: the pixel analysis reads only the synthetic rendering style; real photos are read by the
  damage model, which names damage types but not the car part or the severity, so a claim with a real
  photo always goes to a person; the estimate extractor needs "label: value" lines in French or English; the fraud weights
  and thresholds are fixed a priori with no base rate; the evaluation is circular (labels and arbiter
  share one rule table), so the headline 100 % shows the rules are implemented as written, not
  real-world performance. The boundary probes (`eval/probes.py`) show the real failure modes.
- **Attacks** (`eval/attacks.py`, report section 9.3): no language model reads the claim, so an
  instruction hidden in the estimate, a PDF, the description or a photo caption has nothing to obey; the
  claimant's identity changes no decision on any of the 44 claims. Three bugs were found and fixed: a
  second, invisible total in a PDF estimate used to be paid automatically (9550 EUR for an 1850 EUR
  repair); a kitchen fire, boat or phone described on an auto policy used to be paid as a car claim;
  and an estimate listing item totals before the grand total was read as the first item, which sent an
  honest claim to fraud review. A last jury-style audit (every command of this README, 29 hand-broken
  claims, every portal page) found a fourth: a theft or glass claim, which the policy lists but the
  contract has no clause for, was paid under the collision clause C-01. A coverage clause must now name
  the coverage it grants, so such a claim goes to a person; no metric changed.
  Not tested: forged photos and coordinated claims.
- **Risks**: an automatic payout that should have been checked is the costly error, so every uncertain
  case goes to a person, including any claim with an attachment read only in part, two different
  totals in one estimate, a description that names no vehicle, or an invalid claim-form field (a
  negative amount, an empty description). A fraud signal is
  never presented as proof: the letter never mentions fraud.

## Team workflow (team 2bsy)

| Who | GitHub | Owns |
| :--- | :--- | :--- |
| Nassim Ouali | @NassimOUALI | Software dev: ingestion, form/policy/document agents, held-out set, arbiter + citation validator, orchestrator, CLI, demo |
| Samna Wadia | @theogreson | AI / RAG / ML: contract RAG, image agent, VehiDE damage model, fraud score + consistency, evaluation (LLM explainer: planned, not done) |

Full split and phases: [PLAN.md](PLAN.md).

**Rule: one branch per feature.** Nobody commits directly on `BRANCH_2bsy` (the team's main branch on the `private` remote). Each feature lives on its own branch, conflicts are fixed on that branch, and only tested work is merged.

```bash
# 1. Start from an up-to-date team branch
git checkout BRANCH_2bsy
git pull private BRANCH_2bsy

# 2. Create the feature branch: feat/<phase>-<topic>, fix/<topic>, docs/<topic>, eval/<topic>
git checkout -b feat/p2-ingestion

# 3. Work in small commits (one per PLAN.md checkbox) and push the branch
git add <files>
git commit -m "feat: load synthetic claims into the Claim model"
git push -u private feat/p2-ingestion

# 4. Before merging, bring in your teammate's work and fix conflicts HERE, not on BRANCH_2bsy
git fetch private
git merge private/BRANCH_2bsy
#    ...resolve conflicts, then: git add <files> && git commit
pytest
git push

# 5. Open a PR into BRANCH_2bsy, merge when pytest is green, then delete the branch
gh pr create --base BRANCH_2bsy --fill
git checkout BRANCH_2bsy && git pull private BRANCH_2bsy
git branch -d feat/p2-ingestion
```

Rules:
- Never force-push `BRANCH_2bsy`, and never push to `main`.
- Keep branches short (a few hours at most) so conflicts stay small. Merge often.
- If two features touch the same shared file (e.g. `vericlaim/schemas.py`), the first to merge wins and the other merges `BRANCH_2bsy` into their branch before continuing.
- Never commit `.env`, API keys, VehiDE images, weights over 50 MB or real personal data.

---

## The organizers' starter kit: VeriClaim Hackathon

_The organizers' original README, kept unchanged (headings one level down)._

VeriClaim est un prototype de tri et d'arbitrage de sinistres d'assurance. Le systeme recoit un dossier de sinistre automobile et produit une decision traceable, un score de risque de fraude et un projet de lettre.

Ce depot est le kit de depart des equipes. Il contient le sujet, le perimetre recommande, les contrats d'echange, un dossier de demonstration et la grille d'evaluation.

### Demarrage rapide

1. Lire [BRIEF.md](BRIEF.md), puis choisir un niveau d'ambition.
2. Prendre connaissance du contrat [contracts/evidence-store.schema.json](contracts/evidence-store.schema.json).
3. Executer la chaine sur [data/sample-claim](data/sample-claim/).
4. Mesurer le resultat avec [EVALUATION.md](EVALUATION.md).
5. Pour noter les equipes, suivre [EVALUATOR_GUIDE.md](EVALUATOR_GUIDE.md).
6. Completer [SUBMISSION.md](SUBMISSION.md) avant la soutenance.
7. Pour le workflow des branches et les acces directs, suivre [COLLABORATION.md](COLLABORATION.md).
8. Pour les resultats et metriques a fournir, suivre [RESULTS_EXPECTATIONS.md](RESULTS_EXPECTATIONS.md).

### Travail demande aux equipes

Construire un prototype qui transforme un dossier de sinistre automobile en decision exploitable et verifiable.

Le prototype doit au minimum :

- recevoir et valider un dossier de sinistre ;
- analyser au moins deux modalites, par exemple formulaire + image ou formulaire + document ;
- produire des conclusions structurees dans l'EvidenceStore ;
- rechercher les clauses pertinentes du contrat et citer les preuves utilisees ;
- calculer un score de risque de fraude avec des signaux explicables ;
- prendre une decision ou orienter le dossier vers une revue humaine ;
- gerer au moins un fichier manquant, une information contradictoire ou une sortie invalide ;
- fournir une demonstration, des tests et des mesures ;
- documenter les choix techniques, les limites, la latence et le cout estime.

Les equipes peuvent choisir le niveau de base, intermediaire ou avance decrit dans [BRIEF.md](BRIEF.md). Elles doivent privilegier une chaine complete et mesuree plutot qu'une couverture superficielle de toutes les modalites.

### Dataset principal recommande

Le projet recommande **VehiDE** pour l'analyse des dommages automobiles. Il contient environ 13 945 photos haute resolution et plus de 32 000 instances annotees. La page du dataset indique une licence Apache 2.0. Les instructions de telechargement reproductibles sont dans [data/vehide/README.md](data/vehide/README.md).

Les images ne sont pas incluses dans GitHub en raison de leur taille ; chaque equipe les telecharge localement.

Le pack de cas synthetiques inclut aussi des declarations, polices, clauses de contrat et resultats attendus pour tester le flux complet : [data/synthetic-dataset/README.md](data/synthetic-dataset/README.md).



### Principes non negociables

- Les donnees de demonstration sont synthetiques : ne jamais deposer de donnees personnelles reelles.
- L'arbitre ne lit que l'EvidenceStore, jamais les pieces brutes.
- Toute affirmation de decision doit citer un `evidence_id` existant.
- Une sortie invalide doit etre rejetee explicitement et rester observable.
- Les secrets restent dans un fichier `.env` local et ne sont jamais commites.

### Structure

```text
BRIEF.md                 Sujet et objectifs
ARCHITECTURE.md          Architecture cible et flux de demo
DATASETS.md              Donnees autorisees et regles de confidentialite
EVALUATION.md            Mesures et grille de notation
SUBMISSION.md            Checklist de rendu des equipes
EVALUATOR_GUIDE.md       Procedure de notation commune
contracts/               Contrats JSON de l'interface entre agents
data/sample-claim/       Dossier synthetique de demonstration
data/synthetic-dataset/  Cas, polices et contrat synthetiques
data/vehide/             Instructions pour le dataset image principal
```

### Services optionnels

Une implementation locale est acceptable. Les services suivants sont facultatifs : un fournisseur LLM, Supabase pour la persistance et Langfuse pour la tracabilite. Les equipes doivent documenter leurs choix et les limites de leur prototype.

### Licence des donnees

Chaque equipe doit verifier la licence des jeux de donnees externes utilises et l'indiquer dans sa presentation. Le dossier `data/sample-claim` est synthetique et fourni uniquement pour la demonstration.
