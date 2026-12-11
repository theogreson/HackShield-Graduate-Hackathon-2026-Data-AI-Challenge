# Checklist de rendu

## A remettre

- [x] depot lisible avec instructions d'installation ; [README.md](README.md#vericlaim--team-2bsy)
- [x] prototype executable sur au moins un dossier complet ; `python -m vericlaim run data/sample-claim`
- [x] schema ou contrat de l'EvidenceStore ; [vericlaim/schemas.py](vericlaim/schemas.py), still valid against [contracts/evidence-store.schema.json](contracts/evidence-store.schema.json)
- [x] au moins une decision avec citations verifiables ; [results/example-decision.json](results/example-decision.json)
- [x] score de fraude et explication des signaux ; `fraud_score` and `fraud_signals` in the decision, `evidence_store.fraud.signal_details` in every `results/CLM-*.json`
- [x] cas d'erreur ou de revue humaine ; `python -m vericlaim demo --case missing-file`, [results/metrics.md](results/metrics.md) (perturbations)
- [x] evaluation avec protocole et chiffres ; [eval/README.md](eval/README.md), [results/metrics.md](results/metrics.md), [results/final-test.md](results/final-test.md) (200 fresh cases, 95 % intervals), report sections 7–11
- [x] limites, cout, latence et risques ; [README.md](README.md#latency-cost-limits-and-risks), report section 12
- [x] presentation de 5 a 8 minutes ; [docs/demo-script.md](docs/demo-script.md) ; [video de demonstration : le pipeline (3 min)](https://drive.google.com/file/d/1bZc1aAI4ZjmzdGa04dfQ2PPp4r_e658_/view?usp=sharing) ; [video du portail de revue (2 min)](https://drive.google.com/file/d/1xQdlRSvDNA85y3JvJjAc6-f-uBiyAqJ8/view?usp=sharing) ; [demo en ligne](https://vericlaim-2bsy.streamlit.app/)
- [x] aucune donnee personnelle ni secret dans le depot.

## Format de demonstration

1. Presenter le dossier entrant.
2. Montrer les sorties des specialistes.
3. Montrer l'EvidenceStore et les identifiants de preuves.
4. Afficher la decision, les citations et le score de fraude.
5. Executer un cas degrade et expliquer le comportement attendu.

`python -m vericlaim demo --pause` follows these five steps for the normal, suspect and missing-file
cases. The review portal (`streamlit run portal/app.py`, see the README) shows the same steps in a
browser, for any claim, and lets you change a claim and run it again.

## Questions de soutenance

- Quelle partie est deterministe et quelle partie est probabiliste ?
- Comment empechez-vous l'arbitre d'utiliser une piece brute ?
- Comment detectez-vous une citation inventee ?
- Quels cas doivent obligatoirement etre transmis a un humain ?
- Qu'avez-vous mesure, et quelles erreurs restent non mesurees ?

## Our answers (team 2bsy)

**1. Deterministic or probabilistic?** Everything is deterministic: regular expressions, a pixel
analysis of the SVG photos, BM25 retrieval over the contract clauses, fixed fraud weights and a rule
table. No model is sampled and no LLM is called, so the same claim always gives the same decision. The
confidences are fixed per kind of extraction and compared with a 0.6 threshold. They are not
calibrated probabilities. The one learned component is the optional VehiDE damage model for real
photos (YOLOv8n-seg). Its inference is deterministic too, but its output is a statistical estimate, so
its readings get a fixed confidence of 0.5, below the threshold, and never decide on their own.

**2. How is the arbiter kept away from raw files?** `arbitrate(store)` in
[vericlaim/arbiter.py](vericlaim/arbiter.py) takes only the EvidenceStore. It gets no path and no
file. [tests/test_blind_arbiter.py](tests/test_blind_arbiter.py) checks this three ways:
- the arbiter's signature takes only the store;
- every file read is blocked while it runs;
- it gives the same decision after the claim's raw files are deleted.

**3. How is an invented citation caught?** Every decision goes through `decide` in
[vericlaim/citations.py](vericlaim/citations.py). Each citation must be an evidence id that exists in
the store or a clause id that exists in the contract. A decision with an unknown citation is rejected
and regenerated once. If it fails again, it is replaced by a safe human-review decision citing C-03,
and a `citation_invalid` error state is recorded. On the 40 held-out cases, 0 of 203 citations were
invalid. `python scripts/traceability_check.py` runs the jury's five-step check (cited ids, ids in the
store, what each citation says, blind arbiter, clauses in the contract) on a random decision; `--all`
runs it on all 44.

**4. Which cases must go to a person?** The arbiter sends a claim to human review, never to an
automatic payout or refusal, when:
- rule 0: the store can't support a decision (a crashed or unfinished step, a missing incident date,
  a policy that isn't found, or coverage that can't be checked);
- rule 3: key evidence is missing (no photo, no estimate, no amount);
- rule 4: the fraud score is at or above the 0.5 threshold, or the documents contradict each other
  (this goes to fraud review);
- rule 5: the case is ambiguous (this includes a description that names a home, a boat, a device or
  luggage and no vehicle), a confidence is below 0.6 (this includes every claim whose photo was read
  by the damage model), an attachment was only partly read (this includes an estimate with two
  different totals), or a claim-form field is invalid (a negative or non-numeric amount, an empty
  description);
- the citation validator: a decision still has an invented citation after one regeneration.

The letter to the customer never mentions fraud.

**5. What did we measure, and what isn't measured?** These numbers are in
[results/metrics.md](results/metrics.md) and the report:
- on 40 held-out and 20 dev synthetic cases: decision, route, fraud and amount accuracy;
- a final test on 200 fresh cases, drawn once with a seed fixed before the run and never tuned on:
  200 / 200 all four fields correct, 95 % interval 98.1-100 %
  ([results/final-test.md](results/final-test.md));
- citation validity, and the human-review rate;
- fraud precision, recall and F1;
- errors per pipeline stage, and latency per stage;
- 7 degraded scenarios;
- the VehiDE damage model on VehiDE's validation split, which it never trained on (precision, recall
  and mAP per damage type, in [results/vehide/metrics.json](results/vehide/metrics.json)): the only
  numbers measured against labels we did not write.

The 12 boundary probes in [eval/probes.py](eval/probes.py) show where the rules break:
- a false positive, from a one-day date typo;
- threshold edges;
- capability gaps that fail safe.

The 21 attacks in [eval/attacks.py](eval/attacks.py) ([results/attacks.md](results/attacks.md)) cover
the three adversarial tests the project sheet suggests:
- **prompt injection** in the estimate, a PDF, the description and the photo caption: no decision changes,
  because no language model reads the claim;
- **out-of-domain claims**: a home, boat or phone claim on an auto policy now goes to a person;
- **fairness**: four identities written into all 44 claims, and a claim filed by a broker: no decision changes.

Three of them found real bugs, all fixed: an invisible second total in a PDF estimate was paid
automatically (9550 EUR for an 1850 EUR repair), a non-car claim was paid as a car claim, and an
estimate listing item totals before the grand total sent an honest claim to fraud review.

What isn't measured:
- **Real-world accuracy.** All cases are synthetic, and the labels come from the same rule table as the
  arbiter, so the 100 % shows the rules are implemented as written.
- **The damage model on real insurance claims.** It is measured on VehiDE's photos only, and it gives
  no car part and no severity, so a claim with a real photo always goes to a person.
- **Estimates that don't use "label: value" lines.**
- **The fraud base rate and how well the confidences are calibrated.**
- **How a human reviewer handles the cases we send them.**
- **Forged photos, a real photo of another car, and coordinated claims.** The attacks change only text,
  documents and the SVG caption.
