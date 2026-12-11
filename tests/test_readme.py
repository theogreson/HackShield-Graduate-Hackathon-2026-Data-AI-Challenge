"""The README's "At a glance" numbers are the ones in results/: a stale number fails here."""
from __future__ import annotations

import json
import re

from vericlaim.ingest import REPO_ROOT

README = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
GLANCE = README[README.index("**At a glance**"):README.index("| Read | For |")]


def _json(rel: str) -> dict:
    return json.loads((REPO_ROOT / rel).read_text(encoding="utf-8"))


def row(what: str) -> str:
    line = next(line for line in GLANCE.splitlines() if line.startswith(f"| {what}"))
    return line.split("|")[2].strip()


def test_required_cases():
    expected = _json("data/synthetic-dataset/expected-results.json")
    assert row("The 4 required cases").startswith(f"{len(expected)} / {len(expected)}:")


def test_heldout_numbers():
    h = _json("results/metrics.json")["splits"]["heldout"]
    d = h["decision"]
    assert f"Held-out set: {d['cases']} cases" in GLANCE
    assert row("Held-out set") == (f"{d['all_four_fields'] * 100:.0f} % all four fields correct; "
                                   f"{d['decisions_with_invalid_citation']} invalid citations among {d['citations_total']}")
    f = h["fraud"]["high_vs_not_high"]
    assert row("Fraud review") == f"precision {f['precision']:.2f}, recall {f['recall']:.2f}"
    ms = h["operations"]["latency_ms"]["mean"]
    assert 50 <= ms <= 150, "the README says about 100 ms per claim"
    assert h["operations"]["crashes"] == 0


def test_final_test():
    f = _json("results/final-test.json")
    a = f["all_four_fields"]
    lo, hi = a["ci95"]
    assert f"Final test: {f['cases']} fresh cases" in GLANCE
    assert row("Final test") == (f"{a['rate'] * 100:.0f} % all four fields correct "
                                 f"(95 % interval {lo * 100:.1f}-{hi * 100:.0f} %); "
                                 f"{len(f['wrong_decisions'])} wrong decisions, {f['crashes']} crashes")


def test_impact():
    """The impact illustration (Latency, cost, limits and risks) uses the final test's automatic share."""
    f = _json("results/final-test.json")
    auto, n = f["routes"]["automatic"]["precision"]["n"], f["cases"]
    hours = [round(1000 * auto / n * minutes / 60) for minutes in (10, 30, 60)]
    assert (f"on the final test, {auto} of the {n} claims ({100 * auto / n:.0f} %) were\n"
            f"  decided without a person, with {len(f['wrong_decisions'])} wrong decisions") in README.replace("\r\n", "\n")
    assert (f"free about {hours[0]} hours for M = 10, {hours[1]} for 30 and {hours[2]} for 60"
            in " ".join(README.split()))


def test_degraded_inputs():
    p = _json("results/metrics.json")["perturbations"]
    assert row("Degraded inputs").startswith(f"{sum(x['ok'] for x in p)} / {len(p)} handled as designed, 0 crashes")


def test_attacks():
    a = _json("results/attacks.json")
    n, ok = len(a["attacks"]), sum(x["ok"] for x in a["attacks"])
    sw = a["sweeps"]
    variants = sw["identity"]["variants"] + sw["injection"]["variants"]
    changed = sw["identity"]["changed"] + sw["injection"]["changed"]
    assert row("Attacks").startswith(f"{ok} / {n} pass;")
    assert f"{changed} of {variants} identity or injection variants change a decision" in row("Attacks")
    fixed = {x["name"] for x in a["attacks"] if x["verdict"] != "holds"}
    # three bugs: two tampering attacks share one fix, three out-of-domain attacks share another
    assert len(fixed) == 6 and "3 bugs found and fixed" in row("Attacks")


def test_damage_model():
    t = _json("results/vehide/metrics.json")["test"]
    assert row("Real-photo damage model") == (f"outline mAP50 {t['mask']['mAP50']:.2f}, "
                                              f"box mAP50 {t['box']['mAP50']:.2f}")


def test_no_number_is_left_unchecked():
    numbers = re.findall(r"\d+(?:\.\d+)?", GLANCE.split("The cases are synthetic")[0])
    assert len(numbers) == 30, numbers  # a new number needs a check above


def test_front_page_banner_and_pitch():
    """The banner (docs/banner.svg) and the pitch above the GIF say what results/ says."""
    f, att = _json("results/final-test.json"), _json("results/attacks.json")
    a, auto = f["all_four_fields"], f["routes"]["automatic"]["precision"]
    sw = att["sweeps"]
    variants = sw["identity"]["variants"] + sw["injection"]["variants"]
    changed = sw["identity"]["changed"] + sw["injection"]["changed"]
    passing = sum(x["ok"] for x in att["attacks"])
    banner = (REPO_ROOT / "docs/banner.svg").read_text(encoding="utf-8")
    for text in (f"{a['k']} / {a['n']}</text>", f"{f['decisions_with_invalid_citation']} / {f['citations_total']}</text>",
                 f"{passing} / {len(att['attacks'])}</text>", "≈100 ms · 0 EUR</text>",
                 f"Final test {a['k']} of {a['n']} fresh cases, {f['decisions_with_invalid_citation']} invalid citations "
                 f"among {f['citations_total']}, {passing} of {len(att['attacks'])} attacks pass"):
        assert text in banner, text
    pitch = " ".join(README[README.index("**Why a claims team would want it**"):README.index("docs/portal.gif")].split())
    assert a["k"] == a["n"] and not f["wrong_decisions"]
    assert (f"On {f['cases']} fresh claims it decided {auto['n']} without a person and got none of them wrong"
            in pitch and auto["k"] == auto["n"])
    assert f"{f['decisions_with_invalid_citation']} invalid among {f['citations_total']:,} on the final test" in pitch
    assert f"{changed} of {variants} injection or identity variants change a decision" in pitch
    assert "About 100 ms per claim" in pitch  # the latency itself is checked by test_heldout_numbers
