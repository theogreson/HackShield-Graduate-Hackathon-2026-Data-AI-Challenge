# VeriClaim demo script (team 2bsy, 5–8 min)

Three claims through the whole pipeline, live in a terminal: a **normal** case, a **suspect** case and a
**degraded** case (a missing file). Every number below is what the current code prints. If the output
changes, update this script.

## Before you start

- Open a terminal **at least 100 columns wide** in the repo, and activate the venv (`.venv\Scripts\activate`).
- Run `python -m vericlaim demo --no-color > demo-backup.txt` once. If something breaks live, open that
  file instead. It holds the same three cases. Don't commit it.
- Keep `results/metrics.md` open in an editor tab, for the last minute.
- Nothing in the demo writes to disk. The missing-file case deletes the estimate in a temporary copy of `data/`.

## Timeline

| Time | Part | What is on screen |
| :--- | :--- | :--- |
| 0:00–0:45 | The problem and the idea | nothing, or the architecture slide |
| 0:45–2:30 | Case 1, normal: `CLM-SYN-001` | `python -m vericlaim demo --case normal --letter` |
| 2:30–4:30 | Case 2, suspect: `CLM-SYN-003` | `python -m vericlaim demo --case suspect` |
| 4:30–6:00 | Case 3, missing file | `python -m vericlaim demo --case missing-file --letter` |
| 6:00–7:00 | Does it hold up? | `python -m vericlaim run-synthetic`, then `results/metrics.md` |
| 7:00–7:30 | Close | — |

One command per case, so each case starts on a clean screen. To play all three in a row instead, run
`python -m vericlaim demo --pause` and press Enter between cases.

---

## 0:00 — The problem and the idea (45 s)

> A car claim comes with a form, a repair estimate, photos and a policy. VeriClaim reads each source
> with a specialist agent, writes every finding into one EvidenceStore with an id, and then a **blind
> arbiter** decides from that store alone. It never opens a file, and every decision has to cite the
> ids it rests on. A citation that doesn't exist is rejected. When the evidence isn't enough, a person
> decides, not the system.

## 0:45 — Case 1, normal: `CLM-SYN-001` (1 min 45)

`python -m vericlaim demo --case normal --letter`

Point at, top to bottom:

1. **Pipeline:** ten steps, all `ok`, in a fixed order decided by code, not by a model. About 0.1–0.2 s
   in total, and most of that is the image agent.
2. **Specialist outputs:** each agent's findings, with an id and a confidence. Name three:
   - `ev-form-incident-date`: the incident is on 2026-11-17.
   - `ev-pdf-estimate-amount`: the estimate is 1850 EUR, read from the repair-estimate file.
   - `ev-image-damage-left-side`: the photo shows damage on the front left door, moderate.
   > The `*` marks what the decision cites. The five contract clauses are folded, and `--full` shows them.
3. **Consistency and fraud:** consistent, score 0, risk low.
4. **Decision:** `covered / automatic`, rule 6, **1550 EUR**.
   > That's 1850 minus the 300 EUR deductible. C-01 says it's covered and C-05 applies the deductible.
   > Each citation is printed with what it says, so you can check the reasoning line by line.
5. **Draft letter:** a draft for a claims handler, with the same references.

## 2:30 — Case 2, suspect: `CLM-SYN-003` (2 min)

`python -m vericlaim demo --case suspect`

1. **Specialist outputs:** same estimate and photo, but the form says **9800 EUR**, "major" damage, and
   uses the word "alleged".
2. **Consistency and fraud:** the important section here.
   > Three contradictions, each with the evidence ids it compares. The amount is declared at 5.3 times
   > the estimate. The estimate is dated 18 November, a week **before** the declared incident on the 25th.
   > The form says major damage, the photo shows moderate damage.
   - Four signals add up to a score of 1, above the 0.5 review threshold, so the risk is **high**.
   > Each signal has a weight and a reason. The score is a sum you can recompute, not a black box.
3. **Decision:** `undetermined / fraud_review`, rule 4, citing **C-01 and C-04**.
   > It doesn't refuse the claim and it doesn't accuse anyone. C-04 says a fraud signal is not proof,
   > so the claim goes to a person. The customer letter only says "additional checks" and never names
   > the fraud clause.

## 4:30 — Case 3, missing file (1 min 30)

`python -m vericlaim demo --case missing-file --letter`

> This is case 1 again, with its repair estimate deleted, on a temporary copy.

1. **Pipeline:** `ingest` reports one input error, and every step still runs.
2. **Specialist outputs:** the Document agent shows **no evidence written**.
3. **Error states:** `invalid_input [ingest] attachment not found: ../sample-claim/repair-estimate.txt`.
4. **Fraud:** risk **unknown**, not low. With nothing to compare against, there is nothing to judge.
5. **Decision:** `undetermined / human_review`, rule 3, citing **C-03**.
   > A missing document isn't treated as fraud (C-03 says so). The letter asks the customer for the
   > repair estimate.

## 6:00 — Does it hold up? (1 min)

`python -m vericlaim run-synthetic`

> The four required cases match `expected-results.json`. Seven perturbations break one thing each:
> a missing document, a contradictory date, an unreadable image, malformed agent output, an invented
> citation once and twice, and a model that's unavailable. Each one ends in the expected route.

Switch to `results/metrics.md`:

> On our frozen held-out set of 40 cases: all four fields correct on every case, **0 invalid
> citations**, 65 % sent to a person (as expected), and about 100 ms per claim with no API call.

Say the limit straight away, since it's the validity statement at the top of the file:

> These cases are synthetic and labelled from our own rule table, so the 100 % shows the rules are
> implemented as written. It's not real-world fraud-detection performance.

## 7:00 — Close (30 s)

> Every decision is traceable to evidence ids and clauses, checked before it's accepted, and anything
> uncertain goes to a person. Real photos are read by a damage model we trained on VehiDE, and still go
> to a person. Next steps: a car-part model so a real photo can be checked against the declared zone, and
> a harder stress set to find real failure modes.

---

## If asked

| Question | Where to show it |
| :--- | :--- |
| "Is the arbiter really blind?" | `vericlaim/arbiter.py`: `arbitrate(store)` takes only the EvidenceStore |
| "What if the model invents a citation?" | `run-synthetic` perturbations `invented_citation_once` / `_twice` |
| "What does a crash do?" | perturbation `model_unavailable`: retried once, then human review (rule 0) |
| "Another claim?" | `python -m vericlaim demo data/sample-claim` (any folder, claim JSON or dataset) |
| "The full contract text?" | add `--full` to any `demo` command |
