"""MODEL_CARD.md and DATA_CARD.md quote numbers from results/: a stale number fails here."""
from __future__ import annotations

import json

from vericlaim.ingest import REPO_ROOT

MODEL = " ".join((REPO_ROOT / "MODEL_CARD.md").read_text(encoding="utf-8").split())
DATA = " ".join((REPO_ROOT / "DATA_CARD.md").read_text(encoding="utf-8").split())


def _json(rel: str) -> dict:
    return json.loads((REPO_ROOT / rel).read_text(encoding="utf-8"))


def _n(x: int) -> str:
    return f"{x:,}"


def test_pipeline_numbers():
    h = _json("results/metrics.json")["splits"]["heldout"]
    d, f, ops = h["decision"], h["fraud"]["high_vs_not_high"], h["operations"]["latency_ms"]
    assert (f"Held-out set: {d['cases']} cases, frozen before any rule existed | "
            f"{d['all_four_fields'] * 100:.0f} % all four fields correct") in MODEL
    assert (f"{d['decisions_with_invalid_citation']} invalid citations among {d['citations_total']}; "
            f"fraud review precision {f['precision']:.2f}, recall {f['recall']:.2f}") in MODEL
    assert f"mean {ops['mean']:.0f} ms per claim, p95 {ops['p95']:.0f} ms" in MODEL


def test_final_test_numbers():
    f = _json("results/final-test.json")
    a, fr = f["all_four_fields"], f["fraud_high"]["recall"]
    assert f"Final test: {f['cases']} fresh cases, drawn once (seed {f['seed']})" in MODEL
    assert (f"{a['rate'] * 100:.0f} % all four fields correct (95 % interval "
            f"{a['ci95'][0] * 100:.1f}-{a['ci95'][1] * 100:.0f} %); {len(f['wrong_decisions'])} wrong decisions, "
            f"{f['crashes']} crashes; {fr['k']} / {fr['n']} fraud cases flagged "
            f"(95 % interval {fr['ci95'][0] * 100:.1f}-{fr['ci95'][1] * 100:.0f} %)") in MODEL
    assert f"| {f['cases']} cases ({f['per_template']} per template, seed {f['seed']})" in DATA


def test_attack_numbers():
    a = _json("results/attacks.json")
    sw = a["sweeps"]
    variants = sw["identity"]["variants"] + sw["injection"]["variants"]
    changed = sw["identity"]["changed"] + sw["injection"]["changed"]
    n, ok = len(a["attacks"]), sum(x["ok"] for x in a["attacks"])
    assert f"{ok} / {n} attacks handled as expected" in MODEL
    assert f"{changed} of {variants} decisions changed by an identity or an injected instruction" in MODEL
    assert f"{sw['identity']['variants'] // sw['identity']['claims']} invented identities to each of the " \
           f"{sw['identity']['claims']} claims" in MODEL
    assert f"{n} attacks and {variants} sweep variants" in DATA


def test_vehide_numbers():
    v = _json("results/vehide/metrics.json")
    t, img = v["test"], v["data"]["images"]
    for name, key in (("Boxes", "box"), ("Outlines (masks)", "mask")):
        m = t[key]
        assert (f"| {name} | {m['precision']:.2f} | {m['recall']:.2f} | {m['mAP50']:.2f} | "
                f"{m['mAP50_95']:.2f} |") in MODEL
    for cls, row in t["per_class"].items():
        assert f"| {cls.replace('_', ' ')} | {row['box_AP50']:.2f} |" in MODEL
    outlines = sum(v["data"]["instances"]["test"].values())
    split = (f"{_n(img['train'])} photos to train, {_n(img['val'])} to pick the best epoch. VehiDE's own "
             f"validation split ({_n(img['test'])} photos, {_n(outlines)}")
    assert split in MODEL
    assert f"{_n(img['test'])} photos, {_n(outlines)} outlines" in DATA
    assert f"{_n(sum(img.values()))} photos used ({_n(img['train'])} train, {_n(img['val'])} epoch pick, " \
           f"{_n(img['test'])} test)" in DATA
    assert f"{v['train_minutes']:.0f} minutes, {v['epochs_run']} epochs" in MODEL
    cpu = v["cpu_latency"]
    assert f"{cpu['mean_ms']:.0f} ms per photo on average (p95 {cpu['p95_ms']:.0f} ms)" in MODEL


def test_cards_are_linked_from_the_readme():
    readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    assert "(MODEL_CARD.md)" in readme and "(DATA_CARD.md)" in readme
