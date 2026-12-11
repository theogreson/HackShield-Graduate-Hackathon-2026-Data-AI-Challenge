# Data card: VeriClaim (team 2bsy)

This card lists every dataset VeriClaim uses, where it comes from, and what it can and cannot measure. **No personal data** is in this repository: every name, policy, plate and amount is invented.

## Summary

| Data | Origin | Size | Used for | In the repo |
| :--- | :--- | :--- | :--- | :--- |
| `data/sample-claim/` | Organizers, synthetic | 1 claim | Demo, tests | Yes |
| `data/synthetic-dataset/` | Organizers, synthetic | 4 required cases, 4 contracts | Required results, tests | Yes |
| `eval/dev/` | Ours, generated | 20 cases (1 per template) | Free to inspect and tune on | Yes, regenerated on every run |
| `eval/heldout/` | Ours, generated | 40 cases (2 per template) | Held-out metrics only | Yes, frozen (hashes checked by a test) |
| Final test | Ours, generated | 200 cases (10 per template, seed 20261211) | One scored run, nothing tuned | **No**: drawn into a temporary folder by `python -m eval.final_test` |
| Attack variants | Ours, built from `CLM-SYN-001` and the 44 claims | 21 attacks and 220 sweep variants | Robustness and fairness | No: built in a temporary copy by `python -m eval.attacks` |
| VehiDE | Kaggle, real photos | 13,929 photos used (10,447 train, 1,160 epoch pick, 2,322 test) | Training and measuring the damage model | **No**: the notebook reads it on Kaggle |

## Our generated claims (`eval/generate_cases.py`)

- **Templates.** There are 20 templates, one per situation the rule table must handle: clean claims, exclusions, outside the policy period, missing or unreadable files, a malformed agent output, a date or amount contradiction, a zone mismatch, several signals at once, and weak signals alone. [eval/README.md](eval/README.md) gives the label of every template and the rule that sets it.
- **Labels.** Labels come from the arbiter's rule table, written before the rules were coded. They do not come from running our code.
- **Photos.** Photos are 1200×700 SVGs in the organizers' style. Damage is a red box: its position gives the zone, and its area gives the severity. Half of the photos carry a French caption naming the zone, and half carry none.
- **Estimates.** Estimates are `.txt` files with French labels and one layout. Some are deliberately empty, or a corrupt `.pdf`.
- **Ids.** Case ids are shuffled, so an id does not reveal its template.

### The three splits

| Split | When it was made | Rule |
| :--- | :--- | :--- |
| dev (20) | Any time | Tune on it freely. |
| held-out (40) | Frozen before any decision, fraud or consistency rule existed | Never tuned on, never edited. `eval/heldout/MANIFEST.sha256` and `tests/test_eval_sets.py` fail if a file changes. |
| final (200) | Seed fixed before its first and only scored run | Never written to the repo, never tuned on. |

### What these sets can and cannot measure

- **They measure** whether the pipeline applies its rules and handles degraded inputs as designed.
- **They do not measure** real-world accuracy or fraud detection:
  - the labels and the arbiter share one rule table, so the evaluation is circular;
  - the mix of templates is not a real fraud base rate (65 % of held-out claims go to a person because most templates are degraded or suspect on purpose);
  - the photo cases are partly circular, since the image agent recovers the rule that drew the boxes.
- **Known gaps.** Every estimate uses French labels and one layout, so the sets do not measure robustness to other document formats.
- **Not covered:** real claim photos, real documents, other languages and non-car claims.

## VehiDE

| | |
| :--- | :--- |
| Source | Kaggle, "VehiDE dataset: automatic vehicle damage detection" (link in `data/vehide/README.md`) |
| Licence | Apache 2.0, according to its Kaggle page |
| Content | Real photos of damaged cars, with polygon outlines for 7 damage types. The labels are in Vietnamese and mapped to English: `tray_son` scratch, `mop_lom` dent, `rach` tear, `mat_bo_phan` missing part, `be_den` broken lamp, `thung` puncture, `vo_kinh` broken glass. |
| Split | VehiDE's train split, cut once at random (seed 0): 10,447 photos to train and 1,160 to pick the best epoch. VehiDE's own validation split (2,322 photos, 6,030 outlines) is used only as the test set. |
| Cleaning | 16 photos that the image library cannot decode, and 7 degenerate outlines, are left out. |
| Labels | VehiDE labels the damage, not the car part or the severity, so the model cannot place a damage on the car. |
| Not in the repo | No VehiDE photo is committed: the organizers' instructions say not to, and the notebook reads them on Kaggle. Only the metrics (`results/vehide/metrics.json`) and the trained weights are committed. |

## Privacy and safety

- **No personal data.** All claims, policies, plates and amounts are synthetic, and the identity names in the fairness sweep are invented.
- **Photos.** The real photos we used to try the demo are not committed.
- **No secrets.** No API key and no Kaggle token are committed.
