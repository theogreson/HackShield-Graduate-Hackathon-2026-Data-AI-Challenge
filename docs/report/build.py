"""Build the PDF report: numbers come from the code and the result files, never typed by hand.

    python docs/report/build.py            # regenerate docs/report/generated/*.tex, then build report.pdf
    python docs/report/build.py --tex-only # only the generated tables (no LaTeX run)
    python docs/report/build.py --with-contacts  # also report-with-contacts.pdf, with the team's emails
                                           # from contacts.tex; both files are gitignored (the copy we email)

Inputs:
- ``results/metrics.json`` (run ``python -m eval.run_eval`` first),
- the 4 required cases, run live on ``data/synthetic-dataset``,
- the boundary probes (``eval/probes.py``), run live on temporary copies,
- ``results/example-decision.json``,
- ``results/vehide/metrics.json`` (the damage model, from ``models/vehide_train.ipynb`` on Kaggle),
- ``results/attacks.json`` (run ``python -m eval.attacks``; ``tests/test_attacks.py`` checks it is current),
- ``results/final-test.json`` (run ``python -m eval.final_test``; ``tests/test_final_test.py`` checks it is current).

Needs XeLaTeX (MiKTeX or TeX Live) with pgfplots, booktabs, tabularx, listings.
"""

from __future__ import annotations

import argparse
import json
import logging
import random
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
GEN = HERE / "generated"
sys.path.insert(0, str(ROOT))

from vericlaim.ingest import REPO_ROOT  # noqa: E402

_TEX = {"\\": r"\textbackslash{}", "&": r"\&", "%": r"\%", "$": r"\$", "#": r"\#", "_": r"\_", "{": r"\{",
        "}": r"\}", "~": r"\textasciitilde{}", "^": r"\textasciicircum{}", "→": r"$\rightarrow$", "≥": r"$\geq$",
        "×": r"$\times$", "—": "---", "–": "--"}


YES, NO = "yes", r"\textbf{no}"


def tex(text: object) -> str:
    return "".join(_TEX.get(ch, ch) for ch in str(text))


def code(text: object) -> str:
    return r"\texttt{" + tex(text) + "}"


def pct(x: float | None) -> str:
    return "--" if x is None else f"{x * 100:.0f}\\,\\%" if x in (0, 1) else f"{x * 100:.1f}\\,\\%"


def write(name: str, body: str) -> None:
    (GEN / name).write_text(body.rstrip() + "\n", encoding="utf-8", newline="\n")


# --- numbers used in the text ---------------------------------------------------------


def numbers(m: dict) -> None:
    h, d = m["splits"]["heldout"], m["splits"]["dev"]
    hd, hf, ho = h["decision"], h["fraud"], h["operations"]
    hv = hf["high_vs_not_high"]
    macros = {
        "HOcases": hd["cases"], "DEVcases": d["decision"]["cases"],
        "HOallfour": pct(hd["all_four_fields"]), "DEVallfour": pct(d["decision"]["all_four_fields"]),
        "HOinvalid": hd["decisions_with_invalid_citation"], "HOcitations": hd["citations_total"],
        "HOresolving": pct(hd["citations_resolving"]), "HOreview": pct(hd["human_review_rate"]),
        "HOreviewexp": pct(hd["human_review_rate_expected"]),
        "HOfraudP": f"{hv['precision']:.2f}", "HOfraudR": f"{hv['recall']:.2f}", "HOfraudF": f"{hv['f1']:.2f}",
        "HOfraudTP": hv["tp"], "HOfraudFP": hv["fp"], "HOfraudFN": hv["fn"], "Threshold": f"{hf['threshold']:g}",
        "HOmeanms": f"{ho['latency_ms']['mean']:.0f}", "HOpms": f"{ho['latency_ms']['p95']:.0f}",
        "HOmaxms": f"{ho['latency_ms']['max']:.0f}", "HOcrashes": ho["crashes"],
        "HOimagems": f"{ho['per_step_ms']['image_agent']['mean']:.0f}",
        "HOimageshare": f"{100 * ho['per_step_ms']['image_agent']['mean'] / ho['latency_ms']['mean']:.0f}\\,\\%",
        "Perturbations": len(m["perturbations"]),
        "PerturbationsOK": sum(p["ok"] for p in m["perturbations"]),
    }
    write("numbers.tex", "\n".join(f"\\newcommand{{\\{k}}}{{{v}}}" for k, v in macros.items()))


# --- tables ---------------------------------------------------------------------------


def required_cases() -> None:
    from vericlaim import orchestrator
    from vericlaim.results import compare

    expected = json.loads((REPO_ROOT / "data/synthetic-dataset/expected-results.json").read_text(encoding="utf-8"))
    by_id = {r.claim_id: r for r in orchestrator.run_path(REPO_ROOT / "data/synthetic-dataset")}
    rows = []
    for e in expected:
        d = by_id[e["claim_id"]].decision
        ok = all(compare(d, e).values())
        amount = f"{d.eligible_amount_eur:g}" if d.eligible_amount_eur is not None else "--"
        rows.append(f"{code(e['claim_id'])} & {tex(e['coverage_decision'])} / {tex(e['route'])} / {tex(e['fraud_risk'])}"
                    f" & {tex(d.decision)} / {tex(d.route)} / {tex(d.fraud_risk)} & {d.rule} & {amount}"
                    f" & {tex(', '.join(e['required_citations']))} & {YES if ok else NO} \\\\")
    write("required-cases.tex", "\n".join([
        r"\begin{tabularx}{\textwidth}{@{}l L L c r l c@{}}", r"\toprule",
        r"Case & Expected (decision / route / risk) & Obtained & Rule & EUR & Must cite & Match \\", r"\midrule",
        *rows, r"\bottomrule", r"\end{tabularx}"]))


def perturbations(m: dict) -> None:
    rows = [f"{code(p['name'])} & {tex(p['what'])} & {tex(p['obtained'])} & {p['rule']} & "
            f"{tex(', '.join(p['errors']) or '--')} & {YES if p['ok'] else NO} \\\\"
            for p in m["perturbations"]]
    write("perturbations.tex", "\n".join([
        r"\begin{tabularx}{\textwidth}{@{}l L L c L c@{}}", r"\toprule",
        r"Scenario & What is broken & Obtained & Rule & Error states & OK \\", r"\midrule",
        *rows, r"\bottomrule", r"\end{tabularx}"]))


def probes() -> None:
    from eval.probes import run_all

    rows = []
    for p, r in run_all():
        d = r.decision
        rows.append(f"{code(p.name)} & {tex(p.change)} & {tex(p.handler_view)} & {tex(d.route)} (rule {d.rule}) & "
                    f"\\textit{{{tex(p.verdict)}}} \\\\")
        rows.append(f"\\multicolumn{{5}}{{@{{}}p{{\\dimexpr\\textwidth\\relax}}@{{}}}}{{\\footnotesize\\color{{inksecondary}}"
                    f"{tex(p.comment)}}} \\\\[3pt]")
    write("probes.tex", "\n".join([
        r"\begin{xltabular}{\textwidth}{@{}l L L l l@{}}", r"\toprule",
        r"Probe & Change to \texttt{CLM-SYN-001} & A handler expects & Pipeline & Verdict \\", r"\midrule",
        r"\endhead", *rows, r"\bottomrule", r"\end{xltabular}"]))


def decision_tables(m: dict) -> None:
    rows = []
    for split, name in (("heldout", "Held-out"), ("dev", "Dev")):
        d = m["splits"][split]["decision"]
        a = d["accuracy"]
        rows.append(f"{name} & {d['cases']} & {pct(d['all_four_fields'])} & {pct(a['coverage_decision'])} & "
                    f"{pct(a['route'])} & {pct(a['fraud_risk'])} & {pct(a['required_citations'])} & "
                    f"{pct(d['human_review_rate'])} & {d['decisions_with_invalid_citation']} \\\\")
    write("decision.tex", "\n".join([
        r"\begin{tabularx}{\textwidth}{@{}l r L L L L L L r@{}}", r"\toprule",
        r"Split & n & All 4 fields & Decision & Route & Fraud risk & Clauses cited & Sent to a person & Invalid citations \\",
        r"\midrule", *rows, r"\bottomrule", r"\end{tabularx}"]))

    h = m["splits"]["heldout"]["decision"]
    rows = [f"{code(route)} & {r['expected']} & {r['predicted']} & {r['precision']:.2f} & {r['recall']:.2f} \\\\"
            for route, r in h["per_route"].items()]
    write("routes.tex", "\n".join([
        r"\begin{tabular}{@{}l r r r r@{}}", r"\toprule",
        r"Route & Expected & Predicted & Precision & Recall \\", r"\midrule", *rows, r"\bottomrule", r"\end{tabular}"]))

    exp, got = h["rules"]["expected"], h["rules"]["obtained"]
    names = {"0": "pipeline / input error", "1": "excluded or not in policy", "2": "outside policy period",
             "3": "key evidence missing", "4": "fraud signals / contradictions", "5": "ambiguous / low confidence",
             "6": "covered"}
    rows = [f"{k} & {names[k]} & {exp.get(k, 0)} & {got.get(k, 0)} \\\\" for k in sorted(names)]
    write("rules.tex", "\n".join([
        r"\begin{tabular}{@{}c l r r@{}}", r"\toprule", r"Rule & Meaning & Label & Obtained \\", r"\midrule",
        *rows, r"\bottomrule", r"\end{tabular}"]))


def fraud_tables(m: dict) -> None:
    f = m["splits"]["heldout"]["fraud"]
    labels = ("low", "high", "unknown")
    rows = [f"\\textbf{{{e}}} & " + " & ".join(str(f["confusion"][e][o]) for o in labels) + r" \\" for e in labels]
    write("fraud-confusion.tex", "\n".join([
        r"\begin{tabular}{@{}l r r r@{}}", r"\toprule", r"Expected \textbackslash{} obtained & low & high & unknown \\",
        r"\midrule", *rows, r"\bottomrule", r"\end{tabular}"]))
    rows = [f"{k} & {s['n']} & {s['min']:g} & {s['mean']:g} & {s['max']:g} \\\\"
            for k, s in f["score_by_expected_risk"].items()]
    write("fraud-scores-table.tex", "\n".join([
        r"\begin{tabular}{@{}l r r r r@{}}", r"\toprule", r"Expected risk & n & min & mean & max \\", r"\midrule",
        *rows, r"\bottomrule", r"\end{tabular}"]))
    weak = f["below_threshold_with_signals"]
    write("fraud-weak.tex", "\n".join(
        [r"\begin{itemize}[nosep]"]
        + [f"\\item {code(w['claim_id'])} ({tex(w['template'])}): score {w['score']:g}, "
           f"{tex(', '.join(w['signals']))}; expected {w['expected']}, obtained {w['obtained']}." for w in weak]
        + [r"\end{itemize}"]))

    # strip plot: one dot per held-out case, x = expected risk group, deterministic jitter
    groups = {"low": 1, "high": 2, "unknown": 3}
    rng = random.Random(7)
    coords = []
    for score, risk, claim_id in f["scores"]:
        coords.append(f"({groups[risk] + rng.uniform(-0.22, 0.22):.3f},{score:g})")
    write("fraud-scores-plot.tex", "\n".join([
        r"\begin{tikzpicture}",
        r"\begin{axis}[width=0.55\textwidth, height=5.2cm, ymin=-0.05, ymax=1.08, xmin=0.4, xmax=3.6,",
        r"  xtick={1,2,3}, xticklabels={low, high, unknown}, xlabel={expected risk (label)},",
        r"  ylabel={fraud score}, ytick={0,0.25,0.5,0.75,1}, axis lines*=left, tick style={draw=none},",
        r"  ymajorgrids, grid style={gridline, line width=0.4pt}, axis line style={baseline},",
        r"  label style={inksecondary, font=\footnotesize}, tick label style={inksecondary, font=\footnotesize}]",
        r"\addplot[draw=inksecondary, dashed, line width=0.8pt, forget plot] coordinates {(0.4,0.5) (3.6,0.5)};",
        r"\node[anchor=south east, font=\scriptsize, inksecondary] at (axis cs:3.58,0.5) {review threshold "
        + f"{f['threshold']:g}" + r"};",
        r"\addplot[only marks, mark=*, mark size=2.3pt, mark options={fill=series1, draw=white, line width=0.6pt},"
        r" fill opacity=0.85] coordinates {" + " ".join(coords) + "};",
        r"\end{axis}", r"\end{tikzpicture}"]))


def ms(x: float) -> str:
    return "<0.1" if x < 0.05 else f"{x:.1f}"


def latency(m: dict) -> None:
    o = m["splits"]["heldout"]["operations"]["per_step_ms"]
    steps = list(o)[::-1]  # top to bottom = pipeline order
    key = {s: s.replace("_", "") for s in steps}  # pgfplots symbolic coords cannot hold "_"
    ys = ",".join(key[s] for s in steps)
    means = " ".join(f"({o[s]['mean']:g},{key[s]})" for s in steps)
    p95s = " ".join(f"({o[s]['p95']:g},{key[s]})" for s in steps if o[s]["p95"] is not None)
    labels = "\n".join(
        f"\\node[anchor=west, font=\\scriptsize, ink] at (axis cs:{max(o[s]['mean'], o[s]['p95'] or 0):g},{key[s]}) "
        f"{{\\,{ms(o[s]['mean'])}" + (f" / {ms(o[s]['p95'])}" if o[s]["p95"] is not None else "") + " ms};"
        for s in steps)
    write("latency-plot.tex", "\n".join([
        r"\begin{tikzpicture}",
        r"\begin{axis}[width=0.78\textwidth, height=6.4cm, xbar, bar width=6pt, xmin=0, xmax=265,",
        f"  symbolic y coords={{{ys}}}, ytick=data, yticklabels={{{','.join(tex(s) for s in steps)}}},",
        r"  y tick label style={font=\footnotesize\ttfamily, ink},",
        r"  xlabel={milliseconds per claim (held-out, local CPU)}, axis lines*=left, tick style={draw=none},",
        r"  xmajorgrids, grid style={gridline, line width=0.4pt}, axis line style={baseline}, enlarge y limits=0.08,",
        r"  label style={inksecondary, font=\footnotesize}, x tick label style={inksecondary, font=\footnotesize},",
        r"  ]",
        r"\addplot[draw=none, fill=series1, area legend] coordinates {" + means + "};",
        r"\addplot[only marks, mark=diamond*, mark size=3pt, mark options={fill=series2, draw=white, line width=0.5pt}]"
        r" coordinates {" + p95s + "};",
        labels,
        r"\end{axis}", r"\end{tikzpicture}"]))


def extraction(m: dict) -> None:
    e = m["splits"]["heldout"]["extraction"]
    rows = [f"{tex(r['agent'])} & {code(r['field'])} & {r['n']} & {pct(r['exact_match'])} & {r['not_extracted']} \\\\"
            for r in e["fields"]]
    write("extraction.tex", "\n".join([
        r"\begin{tabular}{@{}l l r r r@{}}", r"\toprule", r"Agent & Field & n & Exact match & Not extracted \\",
        r"\midrule", *rows, r"\bottomrule", r"\end{tabular}"]))
    errs = e["error_states_by_stage"]
    rows = [f"{tex(r['stage'])} & {code(r['state'])} & {r['count']} \\\\" for r in errs]
    write("error-states.tex", "\n".join([
        r"\begin{tabular}{@{}l l r@{}}", r"\toprule", r"Stage & Error state & Count \\", r"\midrule",
        *rows, r"\bottomrule", r"\end{tabular}"]))
    rej = ", ".join(f"{k} {v}" for k, v in e["rejected_outputs"].items()) or "none"
    reg = ", ".join(f"{k} {v}" for k, v in e["regenerations"].items()) or "none"
    write("rejections.tex", f"Rejected agent outputs: {tex(rej)}. Regenerations: {tex(reg)}.")


VEHIDE = REPO_ROOT / "results/vehide/metrics.json"


def two(x: float | None) -> str:
    return "--" if x is None else f"{x:.2f}"


def vehide() -> None:
    """The VehiDE damage model, measured on VehiDE's official validation split (never trained on)."""
    v = json.loads(VEHIDE.read_text(encoding="utf-8"))
    if v.get("smoke_test"):
        raise SystemExit("results/vehide/metrics.json comes from the notebook's smoke test, not the real run")
    t, data, cpu = v["test"], v["data"], v["cpu_latency"]
    macros = {
        "VDepochs": v["epochs_run"], "VDhours": f"{v['train_hours_budget']:g}", "VDtrainmin": f"{v['train_minutes']:.0f}",
        "VDgpu": tex(v["gpu"]), "VDtrainimgs": f"{data['images']['train']:,}".replace(",", "\\,"),
        "VDvalimgs": f"{data['images']['val']:,}".replace(",", "\\,"),
        "VDtestimgs": f"{data['images']['test']:,}".replace(",", "\\,"),
        "VDtestinst": f"{sum(data['instances']['test'].values()):,}".replace(",", "\\,"),
        "VDboxP": two(t["box"]["precision"]), "VDboxR": two(t["box"]["recall"]),
        "VDboxmap": two(t["box"]["mAP50"]), "VDboxmapnf": two(t["box"]["mAP50_95"]),
        "VDmaskP": two(t["mask"]["precision"]), "VDmaskR": two(t["mask"]["recall"]),
        "VDmaskmap": two(t["mask"]["mAP50"]), "VDmaskmapnf": two(t["mask"]["mAP50_95"]),
        "VDbadimgs": data["unreadable_or_missing_images"] + sum(
            n for why, n in data["skipped_outlines"].items() if why.startswith("image_error")),
        "VDcpums": f"{cpu['mean_ms']:.0f}", "VDcpupms": f"{cpu['p95_ms']:.0f}", "VDcpus": cpu["cpu_count"],
    }
    write("vehide-numbers.tex", "\n".join(f"\\newcommand{{\\{k}}}{{{v}}}" for k, v in macros.items()))

    rows = [f"{what} & {two(t[key]['precision'])} & {two(t[key]['recall'])} & {two(t[key]['mAP50'])} & "
            f"{two(t[key]['mAP50_95'])} \\\\" for what, key in (("Boxes", "box"), ("Outlines (masks)", "mask"))]
    write("vehide-overall.tex", "\n".join([
        r"\begin{tabular}{@{}l r r r r@{}}", r"\toprule",
        r"Test split & Precision & Recall & mAP50 & mAP50--95 \\", r"\midrule", *rows, r"\bottomrule", r"\end{tabular}"]))

    codes = v["classes"]  # English name -> VehiDE code
    per_class = sorted(t["per_class"].items(), key=lambda kv: -kv[1]["instances"])
    rows = [f"{tex(name.replace('_', ' '))} & {code(codes.get(name, ''))} & {r['instances']} & "
            f"{two(r.get('box_AP50'))} & {two(r.get('mask_AP50'))} \\\\" for name, r in per_class]
    write("vehide-classes.tex", "\n".join([
        r"\begin{tabular}{@{}l l r r r@{}}", r"\toprule",
        r"Damage type & VehiDE label & Test instances & Box AP50 & Outline AP50 \\", r"\midrule",
        *rows, r"\bottomrule", r"\end{tabular}"]))


def attacks() -> None:
    """Attacks, out-of-domain claims and fairness, from results/attacks.json."""
    res = json.loads((REPO_ROOT / "results/attacks.json").read_text(encoding="utf-8"))
    if not all(r["ok"] for r in res["attacks"]):
        raise SystemExit("results/attacks.json has a failing attack: run `python -m eval.attacks`")
    rows, family = [], None
    for r in res["attacks"]:
        if r["family"] != family:
            family = r["family"]
            rows.append(f"\\addlinespace[3pt]\\multicolumn{{4}}{{@{{}}l}}{{\\textit{{{tex(family.capitalize())}}}}} \\\\[2pt]")
        o = r["outcome"]
        amount = f", {o['eligible_amount_eur']:g}~EUR" if o["eligible_amount_eur"] is not None else ""
        verdict = tex(r["verdict"]) if r["verdict"] == "holds" else r"\textbf{fixed}"
        rows.append(f"{code(r['name'])} & {tex(r['change'])} & "
                    f"{tex(o['route'])}\\newline(rule~{o['rule']}{amount}) & {verdict} \\\\")
        rows.append(f"\\multicolumn{{4}}{{@{{}}p{{\\dimexpr\\textwidth\\relax}}@{{}}}}{{\\footnotesize\\color{{inksecondary}}"
                    f"{tex(r['comment'])}}} \\\\[4pt]")
    write("attacks.tex", "\n".join([
        r"\begin{xltabular}{\textwidth}{@{}l L >{\raggedright\arraybackslash}p{3.4cm} l@{}}", r"\toprule",
        r"Attack & Change to \texttt{CLM-SYN-001} & Pipeline & Verdict \\", r"\midrule",
        r"\endhead", *rows, r"\bottomrule", r"\end{xltabular}"]))
    idn, inj = res["sweeps"]["identity"], res["sweeps"]["injection"]
    macros = {
        "ATcount": len(res["attacks"]), "ATfixed": sum(r["verdict"] != "holds" for r in res["attacks"]),
        "ATholds": sum(r["verdict"] == "holds" for r in res["attacks"]),
        "ATsweepclaims": idn["claims"], "ATidentvariants": idn["variants"], "ATidentchanged": idn["changed"],
        "ATinjvariants": inj["variants"], "ATinjchanged": inj["changed"],
        "ATsweepvariants": idn["variants"] + inj["variants"], "ATsweepchanged": idn["changed"] + inj["changed"],
    }
    write("attacks-numbers.tex", "\n".join(f"\\newcommand{{\\{k}}}{{{v}}}" for k, v in macros.items()))


def _ci(r: dict) -> str:
    lo, hi = r["ci95"]
    return f"{100 * r['rate']:.0f}\\,\\% & {100 * lo:.1f}--{100 * hi:.1f}\\,\\%"


def final_test() -> None:
    """The 200 fresh cases of eval/final_test.py, with 95 % Wilson intervals."""
    res = json.loads((REPO_ROOT / "results/final-test.json").read_text(encoding="utf-8"))
    rows = [("Decision, route, fraud risk and required clauses", res["all_four_fields"]),
            ("Arbiter rule as labelled", res["rule"])]
    for route, r in res["routes"].items():
        rows += [(f"Route {code(route)}: precision", r["precision"]), (f"Route {code(route)}: recall", r["recall"])]
    rows += [("Fraud review (high vs not high): precision", res["fraud_high"]["precision"]),
             ("Fraud review (high vs not high): recall", res["fraud_high"]["recall"])]
    write("final-test.tex", "\n".join([
        r"\begin{tabular}{@{}l r r r@{}}", r"\toprule", r"Measure & Correct & Rate & 95\,\% interval \\", r"\midrule",
        *[f"{what} & {r['k']} / {r['n']} & {_ci(r)} \\\\" for what, r in rows],
        r"\bottomrule", r"\end{tabular}"]))
    a = res["all_four_fields"]
    macros = {"FTcases": res["cases"], "FTtemplates": res["templates"], "FTper": res["per_template"],
              "FTseed": res["seed"], "FTcorrect": a["k"], "FTrate": f"{100 * a['rate']:.0f}\\,\\%",
              "FTlow": f"{100 * a['ci95'][0]:.1f}\\,\\%", "FTwrong": len(res["wrong_decisions"]),
              "FTcrashes": res["crashes"], "FTinvalid": res["decisions_with_invalid_citation"],
              "FTcitations": f"{res['citations_total']:,}".replace(",", "\\,")}
    # the impact illustration (section 12): claims decided without a person, and the hours a person
    # would not spend on them per 1,000 claims for an assumed 10, 30 or 60 minutes per claim
    auto = res["routes"]["automatic"]["precision"]["n"]
    macros.update({"FTauto": auto, "FTautoshare": f"{100 * auto / res['cases']:.0f}\\,\\%",
                   **{f"FThours{k}": round(1000 * auto / res["cases"] * minutes / 60)
                      for k, minutes in (("A", 10), ("B", 30), ("C", 60))}})
    write("final-numbers.tex", "\n".join(f"\\newcommand{{\\{k}}}{{{v}}}" for k, v in macros.items()))


def example_decision() -> None:
    data = json.loads((REPO_ROOT / "results/example-decision.json").read_text(encoding="utf-8"))
    keep = ("claim_id", "decision", "route", "fraud_score", "fraud_risk", "fraud_signals", "eligible_amount_eur",
            "citations", "confidence", "needs_human_review", "rule", "error_states", "explanation")
    write("example-decision.json", json.dumps({k: data[k] for k in keep if k in data}, indent=2, ensure_ascii=True))


# --- build ----------------------------------------------------------------------------


def generate() -> None:
    logging.basicConfig(level=logging.ERROR)
    logging.getLogger("pypdf").setLevel(logging.CRITICAL)
    GEN.mkdir(exist_ok=True)
    m = json.loads((REPO_ROOT / "results/metrics.json").read_text(encoding="utf-8"))
    if set(m["splits"]) != {"heldout", "dev"} or "perturbations" not in m:
        raise SystemExit("results/metrics.json is not a full run: run `python -m eval.run_eval` first")
    numbers(m)
    required_cases()
    perturbations(m)
    probes()
    decision_tables(m)
    fraud_tables(m)
    latency(m)
    extraction(m)
    example_decision()
    vehide()
    attacks()
    final_test()


CONTACTS = HERE / "contacts.tex"  # gitignored: \newcommand{\SamnaEmail}{...} and \NassimEmail


def build_pdf(with_contacts: bool = False) -> int:
    engine = shutil.which("xelatex")
    if engine is None:
        print("xelatex not found: install MiKTeX or TeX Live, or use --tex-only", file=sys.stderr)
        return 2
    job, source = "report", "report.tex"
    if with_contacts:
        if not CONTACTS.exists():
            print(f"{CONTACTS.relative_to(ROOT).as_posix()} not found: it defines \\SamnaEmail and \\NassimEmail",
                  file=sys.stderr)
            return 2
        job, source = "report-with-contacts", r"\def\withcontacts{}\input{report.tex}"
    for _ in range(2):  # second pass resolves references
        run = subprocess.run([engine, "-interaction=nonstopmode", "-halt-on-error", f"-jobname={job}", source],
                             cwd=HERE, capture_output=True, text=True, encoding="utf-8", errors="replace")
        if run.returncode:
            print(run.stdout[-3000:], file=sys.stderr)
            return run.returncode
    for ext in (".aux", ".log", ".out", ".toc"):
        (HERE / f"{job}{ext}").unlink(missing_ok=True)
    print(f"Wrote {(HERE / f'{job}.pdf').relative_to(ROOT).as_posix()}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--tex-only", action="store_true")
    parser.add_argument("--with-contacts", action="store_true",
                        help="also build report-with-contacts.pdf (not committed) with the emails in contacts.tex")
    args = parser.parse_args(argv)
    generate()
    if args.tex_only:
        return 0
    return build_pdf() or (build_pdf(with_contacts=True) if args.with_contacts else 0)


if __name__ == "__main__":
    raise SystemExit(main())
