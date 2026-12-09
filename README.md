# VeriClaim Hackathon

VeriClaim est un prototype de tri et d'arbitrage de sinistres d'assurance. Le systeme recoit un dossier de sinistre automobile et produit une decision traceable, un score de risque de fraude et un projet de lettre.

Ce depot est le kit de depart des equipes. Il contient le sujet, le perimetre recommande, les contrats d'echange, un dossier de demonstration et la grille d'evaluation.

## Demarrage rapide

1. Lire [BRIEF.md](BRIEF.md), puis choisir un niveau d'ambition.
2. Prendre connaissance du contrat [contracts/evidence-store.schema.json](contracts/evidence-store.schema.json).
3. Executer la chaine sur [data/sample-claim](data/sample-claim/).
4. Mesurer le resultat avec [EVALUATION.md](EVALUATION.md).
5. Pour noter les equipes, suivre [EVALUATOR_GUIDE.md](EVALUATOR_GUIDE.md).
6. Completer [SUBMISSION.md](SUBMISSION.md) avant la soutenance.
7. Pour le workflow des branches et les acces directs, suivre [COLLABORATION.md](COLLABORATION.md).
8. Pour les resultats et metriques a fournir, suivre [RESULTS_EXPECTATIONS.md](RESULTS_EXPECTATIONS.md).

## Travail demande aux equipes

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

## Dataset principal recommande

Le projet recommande **VehiDE** pour l'analyse des dommages automobiles. Il contient environ 13 945 photos haute resolution et plus de 32 000 instances annotees. La page du dataset indique une licence Apache 2.0. Les instructions de telechargement reproductibles sont dans [data/vehide/README.md](data/vehide/README.md).

Les images ne sont pas incluses dans GitHub en raison de leur taille ; chaque equipe les telecharge localement.

Le pack de cas synthetiques inclut aussi des declarations, polices, clauses de contrat et resultats attendus pour tester le flux complet : [data/synthetic-dataset/README.md](data/synthetic-dataset/README.md).



## Principes non negociables

- Les donnees de demonstration sont synthetiques : ne jamais deposer de donnees personnelles reelles.
- L'arbitre ne lit que l'EvidenceStore, jamais les pieces brutes.
- Toute affirmation de decision doit citer un `evidence_id` existant.
- Une sortie invalide doit etre rejetee explicitement et rester observable.
- Les secrets restent dans un fichier `.env` local et ne sont jamais commites.

## Structure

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

## Services optionnels

Une implementation locale est acceptable. Les services suivants sont facultatifs : un fournisseur LLM, Supabase pour la persistance et Langfuse pour la tracabilite. Les equipes doivent documenter leurs choix et les limites de leur prototype.

## Licence des donnees

Chaque equipe doit verifier la licence des jeux de donnees externes utilises et l'indiquer dans sa presentation. Le dossier `data/sample-claim` est synthetique et fourni uniquement pour la demonstration.
## How to run (team 2bsy)

Requires Python 3.11+ (tested on 3.11, 3.12 and 3.13). No API key and no native libraries are needed.

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate    Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
pytest
```

On Windows, run `python` (the venv's interpreter) and **not** `python3`, which starts the system Python from the Microsoft Store without our packages.

To check one phase of [PLAN.md](PLAN.md) (its tests, then a short readable demo):

```bash
python scripts/check_phase.py 2      # one phase
python scripts/check_phase.py all    # every phase built so far
```

Run the system:

```powershell
python -m vericlaim run data/sample-claim         # one claim -> results/CLM-DEMO-001.json
python -m vericlaim run data/synthetic-dataset    # every claim of a dataset
python -m vericlaim run-synthetic                 # the 4 required cases + perturbations
python -m vericlaim demo                          # readable walk-through of the 3 demo cases
```

Each `results/<claim_id>.json` holds the decision, the draft letter, the evidence store and a per-step trace.
`run-synthetic` also writes `results/example-decision.json` and
[results/synthetic-test-results.md](results/synthetic-test-results.md) (expected vs obtained, perturbations,
latency) and exits non-zero if any case does not match. Add `-v` to see rejected outputs and retries.

`demo` prints, per claim, the pipeline steps, every agent's evidences with their ids (`*` = cited by the
decision), the error states, the consistency issues and fraud signals with the evidence they compare, and
the decision with each citation resolved to what it says. It writes nothing. Without a path it plays the
three demo cases: normal (`CLM-SYN-001`), suspect (`CLM-SYN-003`) and a missing repair estimate (on a
temporary copy). Options: `--case normal|suspect|missing-file`, `--claim <id>` with a dataset path,
`--letter`, `--full` (every retrieved clause), `--pause` (Enter between cases), `--no-color`. The 5–8 minute
presentation is in [docs/demo-script.md](docs/demo-script.md).

Dev and held-out metrics: `python -m eval.run_eval` → [results/metrics.md](results/metrics.md).

## Team workflow (team 2bsy)

| Who | GitHub | Owns |
| :--- | :--- | :--- |
| Nassim Ouali | @NassimOUALI | Software dev: ingestion, form/policy/document agents, held-out set, arbiter + citation validator, orchestrator, CLI, demo |
| Samna Wadia | @theogreson | AI / RAG / ML: contract RAG, image agent + VehiDE, fraud score + consistency, LLM explainer, evaluation |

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
