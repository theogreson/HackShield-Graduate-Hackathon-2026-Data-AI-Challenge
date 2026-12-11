# Model card: VeriClaim (team 2bsy)

VeriClaim has two parts. They are documented separately because they behave differently:

1. **The decision pipeline.** It is deterministic: the extractors, the contract search (BM25), the fraud score, the consistency check, the blind arbiter (a fixed rule table) and the citation validator. Nothing in it is learned from data, and the same claim always gives the same decision.
2. **The VehiDE damage model.** This is the only learned model: YOLOv8n-seg, fine-tuned on VehiDE. It reads real photos, and its readings only inform a person.

No language model is used anywhere: there is no API call and no key.

Every number below is read from `results/`, and `tests/test_cards.py` fails if one goes stale.

## 1. The decision pipeline

| | |
| :--- | :--- |
| Input | A claim form, the policy, the repair estimate (`.txt` or `.pdf`) and photos, as in `data/synthetic-dataset/`. |
| Output | Decision (`covered`, `not_covered`, `undetermined`), route (`automatic`, `human_review`, `fraud_review`), fraud score and risk, eligible amount, confidence, cited evidence ids and contract clauses, and a draft letter. |
| How it decides | The arbiter reads only the EvidenceStore and applies rules 0 to 6, where the first rule that matches wins. Only rules 1, 2 and 6 decide on their own, and each cites the evidence it rests on. Everything uncertain goes to a person: an unreadable input, missing evidence, a contradiction, a fraud score at or above 0.5, or a confidence below 0.6. |
| Intended use | Triage of car-insurance claims by a claims team. The output is a draft for a person to review, not a final insurance decision. |
| Not for | Home, health or other non-car claims: these are detected by a word list and sent to a person, not handled. Not for automatic accusations of fraud: a fraud signal only sends a claim to a person, and the letter never mentions fraud. |

### Performance

These are measured on synthetic claims that we generated ([eval/README.md](eval/README.md)). Our labels and the arbiter share one rule table, so these numbers show that the rules are applied as written. **They are not real-world accuracy.** The boundary probes (`eval/probes.py`) show where the rules break.

| Set | Result |
| :--- | :--- |
| Held-out set: 40 cases, frozen before any rule existed | 100 % all four fields correct (decision, route, fraud risk, required clauses); 0 invalid citations among 203; fraud review precision 1.00, recall 1.00 |
| Final test: 200 fresh cases, drawn once (seed 20261211) | 100 % all four fields correct (95 % interval 98.1-100 %); 0 wrong decisions, 0 crashes; 50 / 50 fraud cases flagged (95 % interval 92.9-100 %) |
| Attacks (`results/attacks.md`) | 21 / 21 attacks handled as expected (injection, tampering, out-of-domain claims, identity); 0 of 220 decisions changed by an identity or an injected instruction, over 44 claims |
| Time and cost | mean 95 ms per claim, p95 195 ms, on one local CPU; 0 EUR per claim |

### Fairness

The claimant's name, age, sex or job is never an input to a rule. The identity sweep adds 4 invented identities to each of the 44 claims, and the decision is identical every time. The broker-reported variant is identical too. All the names in it are invented.

### Known limits

- **Document formats.** The estimate extractor needs "label: value" lines in French or English. Anything else is sent to a person, but it is not read.
- **Fixed thresholds.** The fraud weights and thresholds are fixed a priori, with no base rate. Confidence is the lowest fixed confidence among the cited evidences, not a probability.
- **Synthetic photos only.** The pixel rules read only the synthetic photo style. Real photos go through the damage model below.
- **Attacks not tested:** forged photos, a real photo of another car, and coordinated claims.

## 2. The VehiDE damage model

| | |
| :--- | :--- |
| Model | YOLOv8n-seg (instance segmentation), pretrained on COCO, fine-tuned on VehiDE's 7 damage types: scratch, dent, tear, missing part, broken lamp, puncture, broken glass |
| File | `models/vehide-yolov8n-seg.pt` (6.9 MB), trained by `models/vehide_train.ipynb` |
| Training | One Kaggle Tesla T4 GPU, 121 minutes, 67 epochs, 640 px, seed 0 |
| Protocol | VehiDE's train split cut once at random: 10,447 photos to train, 1,160 to pick the best epoch. VehiDE's own validation split (2,322 photos, 6,030 damage outlines) is used only for the numbers below, never in training. |
| Used by | `vericlaim/agents/photo_model.py`, called by the image agent for real photos when `ultralytics` is installed |

### Performance on VehiDE's validation split (never used in training)

| | Precision | Recall | mAP50 | mAP50-95 |
| :--- | ---: | ---: | ---: | ---: |
| Boxes | 0.57 | 0.44 | 0.45 | 0.28 |
| Outlines (masks) | 0.55 | 0.42 | 0.41 | 0.22 |

Box AP50 by damage type:

| Damage type | Box AP50 |
| :--- | ---: |
| broken glass | 0.78 |
| missing part | 0.63 |
| broken lamp | 0.53 |
| puncture | 0.44 |
| scratch | 0.28 |
| tear | 0.27 |
| dent | 0.24 |

On CPU, inference takes 82 ms per photo on average (p95 90 ms) on Kaggle's 4-core CPU. Detections are kept from confidence 0.25, Ultralytics' default operating point, which was fixed before training.

### How the pipeline uses it, and why it never decides

- **Advisory only.** The model is good at damage with clear edges (glass, lamps, missing parts) and weak on scratches, dents and tears, which are the most common types.
- **No part, no severity.** VehiDE labels damage, not car parts. A reading therefore cannot confirm or contradict the declared zone, and it feeds no zone or severity comparison.
- **Always a person.** The evidence's confidence is fixed at 0.5, below the arbiter's 0.6 threshold, so a claim with a real photo always goes to a person (rule 5), with the model's findings in the explanation.
- **"Not established", never "intact".** A photo where the model finds nothing is recorded as "not established", because the model misses damage.
- **Without the model**, a real photo is recorded as `extraction_failed`. The tests stub the model, so the results do not depend on what is installed.

### Limits and licence

- **Not measured on claims.** It is measured on VehiDE's photos, not on insurance-claim photos: no labelled set of real claims was available.
- **Licences.** VehiDE is Apache 2.0, according to its Kaggle page. The weights were produced with Ultralytics, which is AGPL-3.0: check that licence before any commercial use.

## Reproduce

```bash
python -m eval.run_eval      # held-out and dev metrics -> results/metrics.md
python -m eval.final_test    # the 200-case final test -> results/final-test.md
python -m eval.attacks       # attacks and sweeps -> results/attacks.md
```

To reproduce the VehiDE numbers, run `models/vehide_train.ipynb` on Kaggle with a GPU (about 2 h 15 min). It writes `results/vehide/metrics.json`.
