# Manual check: do the citations support the conclusion? (team 2bsy)

`results/metrics.md` checks automatically that every citation **exists** (100 %, 0 invalid). It cannot check whether a citation **supports** the decision. This file is the manual check on a sample: the first held-out case for each arbiter rule (7 decisions, 35 citations), read by a person on 2026-12-09.

A citation is counted as supporting when it states a fact the conclusion depends on, or the clause the conclusion applies. It is counted as context when it is true and relevant but the conclusion does not rest on it.

| Case | Rule | Decision | Citations | Supporting | Context only | Notes |
| :--- | :-: | :--- | ---: | ---: | ---: | :--- |
| `CLM-HO-001` (multi_signal) | 4 | undetermined / fraud_review / high | 8 | 8 | 0 | C-01, C-04 and the six evidences behind the three material signals (amount, date, severity) and the hedge. |
| `CLM-HO-002` (fraud_signal_but_missing_image) | 3 | undetermined / human_review / unknown | 4 | 4 | 0 | C-03 plus the evidence that *is* present (estimate, declared amount, date). Showing what exists supports "the photo is what is missing". |
| `CLM-HO-005` (clean_collision) | 6 | covered / automatic / low | 9 | 9 | 0 | Coverage check, period check, estimate, deductible, policy coverage, photo, C-01, C-05: every step of the amount 2380 − 750 = 1630 EUR is cited. |
| `CLM-HO-006` (excluded_with_contradiction) | 1 | not_covered / automatic / low | 4 | 4 | 0 | C-02, the coverage check, the declared type `mechanical_failure`, the policy coverage. |
| `CLM-HO-008` (severity_mismatch_only) | 5 | undetermined / human_review / low | 4 | 3 | 1 | C-03, declared damage ("major") and the photo ("minor") support the doubt. `ev-form-incident-date` is context. |
| `CLM-HO-010` (outside_period_with_fraud_signal) | 2 | not_covered / automatic / high | 4 | 4 | 0 | C-01, period check, incident date, policy period support **not_covered**. See finding 1. |
| `CLM-HO-013` (unknown_policy) | 0 | undetermined / human_review / unknown | 2 | 1 | 1 | C-03 supports the review. The reason (policy not found) is an error state, not an evidence, so nothing can be cited for it; `ev-form-incident-date` is context. |
| **Total** | | | **35** | **33 (94 %)** | **2** | |

## Findings

1. **Rule 2 reports `fraud_risk: high` without citing the evidence behind it.** `CLM-HO-010` is refused because it is outside the period, which is fully cited. But the `high` fraud risk rests on the estimate being dated before the incident, and `ev-pdf-estimate-date` is not in the citations. The signal is listed in `fraud_signals`, so it is visible, just not cited. Fix: add the fraud signals' evidence ids to the rule 2 citations when the risk is high. This does not change any decision.
2. **Rules 0 and 5 always cite `ev-form-incident-date`**, even when the conclusion does not depend on it. It is harmless but it is not support. In rule 0 it also gives the decision confidence 1.0, because confidence is the lowest confidence among cited evidences. A confidence of 1.0 on an "we cannot decide" case reads oddly.
3. **Cosmetic:** the rule 5 explanation ends with a double full stop ("…shows minor damage..") because the consistency issue already ends with one.

None of these changes a decision, a route or a fraud risk. They concern how well the citations explain the decision.

**Status (after the check):** all three are fixed in `vericlaim/arbiter.py`. Rule 2 with a high risk now also cites the signals' evidence (`CLM-HO-010` gains `ev-pdf-estimate-date`); its confidence stays that of the not-covered basis. Rule 0 reports confidence 0.0, like the validator's fallback. Rule 5 reports the confidence it computed instead of the 1.0 from the incident date, and its explanation ends with a single full stop. `ev-form-incident-date` is still cited in rules 0 and 5 as context. The counts in the table above are the check as it was done, before the fix.
