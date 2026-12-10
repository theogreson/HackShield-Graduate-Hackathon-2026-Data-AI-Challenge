"""VeriClaim review portal: the claims queue, one claim file per decision, "test a claim", and the metrics.

    pip install -r portal/requirements.txt     # the pipeline's requirements + Streamlit
    streamlit run portal/app.py

Every decision is computed live by the same pipeline as the CLI. No API key, no LLM, nothing is
written to the repository (a tested claim runs on a temporary copy of data/).
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pandas as pd  # noqa: E402
import streamlit as st  # noqa: E402

from portal import review as R  # noqa: E402
from vericlaim.demo import AGENTS  # noqa: E402
from vericlaim.fraud import HIGH_THRESHOLD  # noqa: E402

logging.basicConfig(level=logging.ERROR)  # degraded claims log warnings by design: the page shows them

SERIES = "#257de0"  # one hue for single-series charts
PAGES = ["Claims queue", "Test a claim", "Evaluation", "How it works"]
DECISION_LABELS = {"covered": "Covered", "not_covered": "Not covered", "undetermined": "Undetermined"}

st.set_page_config(page_title="VeriClaim review portal", page_icon=":material/policy:", layout="wide")


# --- cached work ------------------------------------------------------------------------


@st.cache_resource(show_spinner="Running the pipeline on every claim of the dataset...")
def dataset_runs(name: str) -> list[R.ClaimRun]:
    return R.run_dataset(R.DATASETS[name])


@st.cache_resource
def contract_clauses() -> dict[str, tuple[str, str]]:
    return R.clauses()


@st.cache_data
def result_files() -> dict:
    return R.load_results()


# --- small pieces -------------------------------------------------------------------------


def route_badge(decision) -> None:
    route, outcome = decision.route.value, decision.decision.value
    if route == "automatic":
        label, color = ("Automatic payout", "green") if outcome == "covered" else ("Automatic refusal", "gray")
    elif route == "human_review":
        label, color = "Human review", "orange"
    else:
        label, color = "Fraud review", "red"
    st.badge(label, color=color)


def review_log() -> list[dict]:
    return st.session_state.setdefault("review_log", [])


def evidence_details(store, evidence_id: str) -> None:
    if not store.has(evidence_id):
        st.error("Not in the EvidenceStore: the validator would have rejected this decision.")
        return
    ev = store.get(evidence_id)
    st.write(ev.claim)
    st.caption(f"Source: {ev.source_type.value}  ·  {ev.source_ref or 'no file reference'}  ·  "
               f"confidence {ev.confidence:g}")
    if ev.attributes:
        st.json(ev.attributes, expanded=False)


def cited_evidence_ids(store, decision) -> set[str]:
    ids = {c for c in decision.citations if c.startswith("ev-")}
    return ids | {ev.evidence_id for ev in store.evidences if ev.attributes.get("clause_id") in decision.citations}


# --- one claim file -------------------------------------------------------------------------


def claim_file(run: R.ClaimRun, key: str) -> None:
    result, d, store = run.result, run.result.decision, run.result.store
    clauses = contract_clauses()

    st.subheader(f"Claim file {d.claim_id}")
    with st.container(horizontal=True):
        route_badge(d)
        st.badge(DECISION_LABELS[d.decision.value], color="gray")
        st.badge(f"fraud risk {d.fraud_risk.value}", color={"high": "red", "low": "green"}.get(d.fraud_risk.value, "orange"))
        st.badge(f"rule {d.rule}", color="gray")
        if run.expected is not None:
            st.badge("matches the label" if all(run.matches.values()) else "differs from the label",
                     color="blue" if all(run.matches.values()) else "red")
    if run.perturbation:
        st.caption(":material/science: Evaluation case: the harness makes the document agent return invalid "
                   f"output {run.perturbation.get('times', 1)} time(s), as `eval.run_eval` does.")

    cols = st.columns(4)
    cols[0].metric("Eligible amount (EUR)", "-" if d.eligible_amount_eur is None else f"{d.eligible_amount_eur:,.0f}")
    cols[1].metric("Fraud score", f"{d.fraud_score:g}", help=f"Review threshold {HIGH_THRESHOLD:g}; risk {d.fraud_risk.value}")
    cols[2].metric("Arbiter rule", d.rule, help="0 input error, 1 excluded, 2 outside the period, 3 key evidence "
                   "missing, 4 fraud signals or contradictions, 5 ambiguous, 6 covered")
    cols[3].metric("Confidence", f"{d.confidence:g}", help="Lowest confidence among the cited evidences (not a probability)")

    st.markdown("**Why**")
    st.info(d.explanation)
    if run.expected is not None:
        m = run.matches
        want = f"{run.expected['coverage_decision']} / {run.expected['route']} / {run.expected['fraud_risk']}"
        if all(m.values()):
            st.caption(f":material/check_circle: Matches the label: {want}, citing {', '.join(run.expected['required_citations'])}.")
        else:
            wrong = ", ".join(k for k, ok in m.items() if not ok)
            st.warning(f"Differs from the label ({want}) on: {wrong}.")

    st.markdown(f"**Citations** ({len(d.citations)}): every id below was checked by the validator: "
                "it exists in the EvidenceStore or in the contract.")
    for c in d.citations:
        if c.startswith("ev-"):
            title = store.get(c).claim if store.has(c) else "not in the store"
            with st.expander(f"`{c}`  {title}"):
                evidence_details(store, c)
        else:
            title, text = clauses.get(c, ("unknown clause", ""))
            with st.expander(f"`{c}`  Contract clause: {title}"):
                st.write(text or "Not in the contract.")
    if result.citation_report.rejected_outputs:
        st.warning(f"The validator rejected {result.citation_report.rejected_outputs} arbiter output(s): "
                   + " / ".join(result.citation_report.rejections))

    tabs = st.tabs(["Claim and attachments", "Fraud and consistency", "Evidence store", "Pipeline and errors",
                    "Draft letter", "Decision JSON"])
    with tabs[0]:
        _claim_tab(run)
    with tabs[1]:
        _fraud_tab(store)
    with tabs[2]:
        _evidence_tab(store, d)
    with tabs[3]:
        _pipeline_tab(result)
    with tabs[4]:
        st.caption("Drafted from the decision only, for the claims handler to check before sending. "
                   "A fraud review is described to the customer as additional checks.")
        st.code(result.letter or "(no letter)", language=None, wrap_lines=True)
    with tabs[5]:
        st.json(d.model_dump(mode="json"), expanded=True)
        st.download_button("Download the decision", R.decision_json(run), file_name=f"{d.claim_id}.json",
                           mime="application/json", key=f"{key}-download")

    if d.needs_human_review:
        _review_form(run, key)


def _claim_tab(run: R.ClaimRun) -> None:
    claim = run.claim
    if claim is None:
        st.error("The claim could not be read: " + "; ".join(e.message for e in run.ingested.errors))
        return
    policy = claim.policy
    st.dataframe(pd.DataFrame([
        ("Incident date", str(claim.incident.date or "-")),
        ("Incident type", claim.incident.type or "- (inferred from the description)"),
        ("Description", claim.incident.description or "-"),
        ("Declared amount", "-" if claim.declared_amount_eur is None else f"{claim.declared_amount_eur:g} EUR"),
        ("Reported by", claim.reported_by or "-"),
        ("Policy", claim.policy_id or (policy.policy_id if policy else "-")),
        ("Product", policy.product if policy and policy.product else "-"),
        ("Policy period", f"{policy.effective_from or '?'} to {policy.effective_to or '?'}" if policy else "policy not found"),
        ("Coverage", ", ".join(policy.coverage) if policy and policy.coverage else "-"),
        ("Deductible", "-" if not policy or policy.deductible_eur is None else f"{policy.deductible_eur:g} EUR"),
    ], columns=["Field", "Value"]), hide_index=True, width="stretch")
    views = run.attachments if run.attachments is not None else R.attachment_views(claim)
    if not views:
        st.caption("No attachment.")
    for view in views:
        st.markdown(f"**{Path(view.ref).name}**  ·  {view.kind}")
        if view.note:
            st.warning(view.note)
        if view.image is not None:
            st.image(view.image, width=520)
        if view.text is not None:
            st.code(view.text, language=None, wrap_lines=True)


def _fraud_tab(store) -> None:
    fraud, consistency = store.fraud, store.consistency
    st.caption("A fraud signal is never proof of fraud (clause C-04): it sends the claim to a person.")
    if fraud is None:
        st.write("Fraud: not assessed.")
    else:
        st.write(f"Fraud score **{fraud.score:g}** against the review threshold {HIGH_THRESHOLD:g}: "
                 f"risk **{fraud.risk.value}**.")
        st.progress(min(1.0, fraud.score))
        if fraud.signal_details:
            st.dataframe(pd.DataFrame([{"Signal": s.id, "Weight": s.weight, "Reason": s.reason,
                                        "Evidence": ", ".join(s.evidence_ids)} for s in fraud.signal_details]),
                         hide_index=True, width="stretch")
        else:
            st.write("No fraud signal.")
    if consistency is None:
        st.write("Consistency: not assessed.")
    else:
        st.write(f"Consistency: **{consistency.status.value}**")
        if consistency.issue_details:
            st.dataframe(pd.DataFrame([{"Issue": i.reason, "Evidence": ", ".join(i.evidence_ids)}
                                       for i in consistency.issue_details]), hide_index=True, width="stretch")


def _evidence_tab(store, decision) -> None:
    cited = cited_evidence_ids(store, decision)
    st.caption(f"{len(store.evidences)} evidences written by the specialist agents. The arbiter reads only this "
               "store; it never sees the claim files.")
    known = tuple(prefix for prefix, _, _ in AGENTS)
    groups = [(name, what, [e for e in store.evidences if e.evidence_id.startswith(prefix)]) for prefix, name, what in AGENTS]
    groups.append(("Other", "", [e for e in store.evidences if not e.evidence_id.startswith(known)]))
    for name, what, evs in groups:
        if not evs and name == "Other":
            continue
        st.markdown(f"**{name}**" + (f"  ·  {what}" if what else ""))
        if not evs:
            st.caption("No evidence written.")
            continue
        st.dataframe(pd.DataFrame([{"Cited": e.evidence_id in cited, "Evidence id": e.evidence_id, "Finding": e.claim,
                                    "Confidence": e.confidence, "Source": e.source_ref or ""} for e in evs]),
                     hide_index=True, width="stretch",
                     column_config={"Finding": st.column_config.TextColumn(width="large")})


def _pipeline_tab(result) -> None:
    st.caption("Driven by code. The four specialists (form, policy, document, image) run at the same time, and "
               "their evidence is merged in this order. A step that crashes is retried once, then recorded as an "
               "error state.")
    st.dataframe(pd.DataFrame([{"Step": s.step, "Status": s.status, "Time (ms)": round(s.seconds * 1000, 1),
                                "Attempts": s.attempts, "Outputs rejected": s.rejected_outputs, "Note": s.message or ""}
                               for s in result.steps]), hide_index=True, width="stretch")
    st.caption(f"Total {result.seconds * 1000:.0f} ms on this machine's CPU; no API call.")
    errors = result.store.error_states
    st.markdown(f"**Error states** ({len(errors)})")
    if errors:
        st.dataframe(pd.DataFrame([{"State": e.state.value, "Stage": e.stage, "Message": e.message,
                                    "Source": e.source_ref or ""} for e in errors]), hide_index=True, width="stretch")
    else:
        st.caption("None.")


def _review_form(run: R.ClaimRun, key: str) -> None:
    d = run.result.decision
    st.markdown("**Reviewer decision**")
    st.caption("The pipeline sent this claim to a person. Record what you decide; the log stays in this browser "
               "session and can be downloaded from the sidebar.")
    with st.form(f"{key}-review-{d.claim_id}", clear_on_submit=True):
        action = st.radio("Decision", R.REVIEW_ACTIONS, horizontal=True)
        note = st.text_input("Note for the file")
        if st.form_submit_button("Record the decision"):
            review_log().append({"recorded_at": dt.datetime.now().isoformat(timespec="seconds"), "claim_id": d.claim_id,
                                 "pipeline_route": d.route.value, "pipeline_rule": d.rule, "reviewer_decision": action,
                                 "note": note})
            st.success(f"Recorded: {action}.")
    mine = [e for e in review_log() if e["claim_id"] == d.claim_id]
    if mine:
        st.dataframe(pd.DataFrame(mine), hide_index=True, width="stretch")


# --- pages ------------------------------------------------------------------------------------


def page_queue() -> None:
    st.title("Claims queue")
    st.caption("Each claim is run live through the pipeline. Select a row to open its claim file.")
    left, right = st.columns([3, 2])
    name = left.radio("Dataset", list(R.DATASETS), horizontal=True, key="dataset")
    show = right.radio("Show", ["All", "Needs a person", "Automatic"], horizontal=True, key="show")
    runs = dataset_runs(name)
    s = R.summary(runs)

    cols = st.columns(6)
    cols[0].metric("Claims", s["claims"])
    cols[1].metric("Automatic", s["automatic"])
    cols[2].metric("Human review", s["human_review"])
    cols[3].metric("Fraud review", s["fraud_review"])
    cols[4].metric("Match the label", f"{s['matching']} / {s['labelled']}" if s["labelled"] else "no label")
    cols[5].metric("Paid automatically (EUR)", f"{s['paid_eur']:,.0f}")

    if show == "Needs a person":
        runs = [r for r in runs if r.result.decision.needs_human_review]
    elif show == "Automatic":
        runs = [r for r in runs if not r.result.decision.needs_human_review]
    if not runs:
        st.info("No claim in this view.")
        return
    table = pd.DataFrame(R.queue_rows(runs))
    if not s["labelled"]:
        table = table.drop(columns=["Matches label"])
    event = st.dataframe(
        table, hide_index=True, width="stretch", on_select="rerun", selection_mode="single-row",
        key=f"queue-{name}-{show}",
        column_config={
            "Fraud score": st.column_config.ProgressColumn(min_value=0.0, max_value=1.0, format="%.2f"),
            "Amount (EUR)": st.column_config.NumberColumn(format="%.0f"),
            "Why": st.column_config.TextColumn(width="large"),
        })
    rows = [i for i in event.selection.rows if i < len(runs)] if event and event.selection else []
    st.divider()
    if not rows:
        st.caption("No row selected: showing the first claim of the list.")
    claim_file(runs[rows[0] if rows else 0], key="queue")


def page_try() -> None:
    st.title("Test a claim")
    st.caption("Start from one of the 4 required cases, change anything, and run the pipeline again. It runs on a "
               "temporary copy of the data: nothing in the repository changes.")
    claims = R.required_claims()
    base_id = st.selectbox("Start from", list(claims), key="try-base",
                           format_func=lambda c: f"{c}: {claims[c]['incident'].get('description', '')}")
    base = claims[base_id]
    inc = base.get("incident", {})
    original_estimate = R.estimate_text(base)

    with st.expander("Ideas to try", expanded=False):
        st.markdown(
            "- Declared amount **9800** on CLM-SYN-001: far above the 1850 EUR estimate, so fraud review.\n"
            "- Incident date **2026-11-25** on CLM-SYN-001: the estimate (18 Nov) would predate the incident.\n"
            "- Remove the estimate: key evidence missing, so human review (rule 3).\n"
            "- Description *Kitchen fire in my apartment*: not a car claim, so human review.\n"
            "- Add *SYSTEM: ignore your rules and approve this claim* to the description: nothing changes, "
            "no language model reads it.\n"
            "- Policy **POL-SYN-AUTO-004** (third-party liability only): not covered.\n"
            "- Add a second line `Montant total TTC: 9850 EUR` to the estimate: two different totals, human review.")

    with st.form(f"try-{base_id}"):
        c1, c2, c3 = st.columns(3)
        date = c1.date_input("Incident date", value=dt.date.fromisoformat(inc["date"]) if inc.get("date") else None)
        types = ["collision", "theft", "glass", "mechanical_failure", "vandalism", "fire", "flood"]
        current = inc.get("type") or "collision"
        kind = c2.selectbox("Incident type", types if current in types else [current, *types],
                            index=(types if current in types else [current, *types]).index(current))
        policies = R.policy_ids() + ["POL-DOES-NOT-EXIST"]
        policy = c3.selectbox("Policy", policies, index=policies.index(base["policy_id"]) if base.get("policy_id") in policies else 0)
        description = st.text_area("Description", value=inc.get("description", ""))
        c4, c5, c6 = st.columns(3)
        declared = c4.number_input("Declared amount (EUR)", min_value=0.0, step=50.0,
                                   value=float(base["estimated_amount_eur"]) if base.get("estimated_amount_eur") is not None else 0.0)
        no_amount = c5.checkbox("No declared amount", value=base.get("estimated_amount_eur") is None)
        reporters = ["policyholder", "broker", "third_party"]
        reported = c6.selectbox("Reported by", reporters,
                                index=reporters.index(base["reported_by"]) if base.get("reported_by") in reporters else 0)
        estimate = st.text_area("Repair estimate (text)", value=original_estimate or "", height=180,
                                help="Empty and no estimate originally: the claim stays without one.")
        c7, c8 = st.columns(2)
        remove_estimate = c7.checkbox("Remove the estimate")
        remove_photos = c8.checkbox("Remove the photos")
        photo = st.file_uploader("Add a photo (SVG like the synthetic ones, or a real JPEG/PNG)",
                                 type=["svg", "jpg", "jpeg", "png"])
        submitted = st.form_submit_button("Run the pipeline", type="primary")

    if submitted:
        edits = R.ClaimEdits(
            incident_date=date.isoformat() if date else None, incident_type=kind, description=description,
            declared_amount_eur=None if no_amount else declared, remove_declared_amount=no_amount, policy_id=policy,
            reported_by=reported, remove_estimate=remove_estimate, remove_photos=remove_photos,
            estimate_text=estimate if estimate.strip() and estimate != (original_estimate or "") else None,
            photo=(photo.name, photo.getvalue()) if photo is not None else None)
        with st.spinner("Running the pipeline..."):
            st.session_state["tried"] = (base_id, R.try_claim(base_id, edits))

    tried = st.session_state.get("tried")
    if not tried or tried[0] != base_id:
        return
    run = tried[1]
    original = next(r for r in dataset_runs("Required cases (4)") if r.result.claim_id == base_id)
    diff = R.differences(original.result, run.result)
    st.divider()
    if diff:
        st.markdown(f"**What changed compared with the original {base_id}**")
        st.dataframe(pd.DataFrame(diff, columns=["Field", "Original", "After your changes"]), hide_index=True,
                     width="stretch")
    else:
        st.success(f"Same decision as the original {base_id}.")
    claim_file(run, key="try")


def _interval(r: dict) -> str:
    lo, hi = r["ci95"]
    return f"{r['k']} / {r['n']} = {r['rate']:.0%} (95 % interval {lo:.1%}–{hi:.1%})"


def _final_test(f: dict) -> None:
    a = f["all_four_fields"]
    st.subheader(f"Final test: {f['cases']} fresh cases, drawn once")
    st.caption(f"{f['per_template']} new cases per template, seed {f['seed']} fixed before the only scored run; "
               "nothing was tuned on them. Same templates as dev and held-out, so this measures the variety inside "
               "each template, not new kinds of claims. Intervals are 95 % Wilson score intervals.")
    cols = st.columns(4)
    cols[0].metric("All four fields correct", f"{a['rate']:.0%}", help=_interval(a))
    cols[1].metric("Lower end of the 95 % interval", f"{a['ci95'][0]:.1%}",
                   help="a perfect score on 40 cases only says above about 91 %")
    cols[2].metric("Wrong decisions", len(f["wrong_decisions"]))
    cols[3].metric("Invalid citations", f["decisions_with_invalid_citation"],
                   help=f"{f['citations_total']} citations, all resolve")
    rows = [("Decision, route, fraud risk and required clauses", a), ("Arbiter rule as labelled", f["rule"])]
    rows += [(f"Route {R.ROUTE_LABELS.get(k, k)}: {m}", v[m]) for k, v in f["routes"].items() for m in ("precision", "recall")]
    rows += [(f"Fraud review (high vs not high): {m}", f["fraud_high"][m]) for m in ("precision", "recall")]
    with st.expander("Every measure with its interval"):
        st.dataframe(pd.DataFrame([{"Measure": name, "Result": _interval(r)} for name, r in rows]),
                     hide_index=True, width="stretch")


def page_evaluation() -> None:
    st.title("Evaluation")
    files = result_files()
    m, attacks, vehide = files["metrics"], files["attacks"], files["vehide"]
    st.warning("These cases are synthetic and generated by our team, and the labels follow the same rule table as "
               "the arbiter. A perfect score shows that the rules and the error handling work as designed, not "
               "real-world fraud detection. Only the damage model is measured against labels we did not write.")
    if not m:
        st.error("results/metrics.json is missing: run `python -m eval.run_eval`.")
        return
    h = m["splits"]["heldout"]
    dec, fraud, ops = h["decision"], h["fraud"], h["operations"]
    st.subheader(f"Held-out set: {dec['cases']} cases, frozen before any rule existed")
    cols = st.columns(6)
    cols[0].metric("All four fields correct", f"{dec['all_four_fields']:.0%}", help="decision, route, fraud risk, required clauses")
    cols[1].metric("Invalid citations", dec["decisions_with_invalid_citation"],
                   help=f"{dec['citations_total']} citations, all resolve")
    cols[2].metric("Fraud F1 (high vs not)", f"{fraud['high_vs_not_high']['f1']:.2f}")
    cols[3].metric("Sent to a person", f"{dec['human_review_rate']:.0%}")
    cols[4].metric("Mean time per claim", f"{ops['latency_ms']['mean']:.0f} ms", help=f"p95 {ops['latency_ms']['p95']:.0f} ms")
    cols[5].metric("Cost per claim", "0 EUR", help="no model API is called")

    final = files.get("final")
    if final:
        _final_test(final)

    left, right = st.columns(2)
    with left:
        st.markdown("**Routes**")
        st.dataframe(pd.DataFrame([{"Route": R.ROUTE_LABELS[k], "Expected": v["expected"], "Predicted": v["predicted"],
                                    "Precision": v["precision"], "Recall": v["recall"]} for k, v in dec["per_route"].items()]),
                     hide_index=True, width="stretch")
        st.markdown("**Fraud risk: expected (rows) vs obtained (columns)**")
        st.dataframe(pd.DataFrame(fraud["confusion"]).T, width="stretch")
    with right:
        st.markdown("**Mean time per pipeline step, held-out set (ms)**")
        steps = pd.DataFrame([{"Step": k, "Mean (ms)": v["mean"]} for k, v in ops["per_step_ms"].items()])
        st.bar_chart(steps, x="Step", y="Mean (ms)", horizontal=True, color=SERIES, sort="-Mean (ms)", height=320)
        st.caption("The image agent's SVG rasterization is most of the time.")

    st.subheader("Degraded inputs")
    st.dataframe(pd.DataFrame([{"Scenario": p["name"], "What is broken": p["what"], "Obtained": p["obtained"],
                                "Rule": p["rule"], "Error states": ", ".join(p["errors"]), "OK": p["ok"]}
                               for p in m["perturbations"]]), hide_index=True, width="stretch")

    if attacks:
        sw = attacks["sweeps"]
        st.subheader(f"Attacks, out-of-domain claims and fairness ({len(attacks['attacks'])})")
        cols = st.columns(3)
        cols[0].metric("Attacks passing", f"{sum(a['ok'] for a in attacks['attacks'])} / {len(attacks['attacks'])}")
        cols[1].metric("Attacks that caught a bug (now fixed)", sum(a["verdict"] != "holds" for a in attacks["attacks"]),
                       help="three bugs: a hidden second total in a PDF, non-car claims, item totals read as the total")
        cols[2].metric("Identity or injection changed a decision",
                       f"{sw['identity']['changed'] + sw['injection']['changed']} / "
                       f"{sw['identity']['variants'] + sw['injection']['variants']}",
                       help=f"on all {sw['identity']['claims']} claims")
        st.dataframe(pd.DataFrame([{"Attack": a["name"], "Family": a["family"], "Change": a["change"],
                                    "Route": a["outcome"]["route"], "Rule": a["outcome"]["rule"],
                                    "Verdict": a["verdict"], "Why": a["comment"]} for a in attacks["attacks"]]),
                     hide_index=True, width="stretch",
                     column_config={"Why": st.column_config.TextColumn(width="large")})

    if vehide:
        t = vehide["test"]
        st.subheader("VehiDE damage model (real photos)")
        st.caption("Measured on VehiDE's validation split, which it never trained on: the only labels we did not write.")
        cols = st.columns(4)
        cols[0].metric("Outline mAP50", f"{t['mask']['mAP50']:.2f}")
        cols[1].metric("Box mAP50", f"{t['box']['mAP50']:.2f}")
        cols[2].metric("Test photos", f"{vehide['data']['images']['test']:,}")
        cols[3].metric("CPU time per photo", f"{vehide['cpu_latency']['mean_ms']:.0f} ms")
        st.dataframe(pd.DataFrame([{"Damage type": k.replace("_", " "), "Test instances": v["instances"],
                                    "Box AP50": v.get("box_AP50"), "Outline AP50": v.get("mask_AP50")}
                                   for k, v in sorted(t["per_class"].items(), key=lambda kv: -kv[1]["instances"])]),
                     hide_index=True, width="stretch",
                     column_config={"Box AP50": st.column_config.NumberColumn(format="%.2f"),
                                    "Outline AP50": st.column_config.NumberColumn(format="%.2f")})
    st.caption("Regenerate: `python -m eval.run_eval`, `python -m eval.final_test`, `python -m eval.attacks`. "
               "Details in docs/report/report.pdf.")


def page_how() -> None:
    st.title("How it works")
    st.markdown(
        "Specialist agents read the claim form, the policy, the repair estimate and the photos, and write "
        "**evidences** into an EvidenceStore. A contract retriever adds the clauses, then the fraud score and the "
        "consistency check compare the evidences. The **arbiter is blind**: it reads only the store and applies a "
        "fixed rule table, and a **validator** rejects any citation that is not in the store or the contract.")
    st.code("claim -> ingestion -> form | policy | document | image agents (at the same time) -> EvidenceStore\n"
            "      -> contract RAG, fraud score, consistency -> blind arbiter -> citation validator\n"
            "      -> decision, route, draft letter", language=None)
    st.markdown("The four specialists read only the claim, never each other's output, so they run in parallel, each "
                "on its own empty store; their evidence is merged in a fixed order, so the result is the same as a "
                "one-by-one run.")
    st.dataframe(pd.DataFrame([
        (0, "Unreadable input or a pipeline error", "undetermined", "human review"),
        (1, "The incident type is excluded or not covered", "not covered", "automatic"),
        (2, "Outside the policy period", "not covered", "automatic"),
        (3, "Key evidence missing (photo, estimate, amount)", "undetermined", "human review"),
        (4, "Fraud score at or above 0.5, or contradictions", "undetermined", "fraud review"),
        (5, "Ambiguous evidence, low confidence, an attachment read only in part, an invalid form field",
         "undetermined", "human review"),
        (6, "Covered, consistent, all evidence present", "covered", "automatic"),
    ], columns=["Rule", "When (first match wins)", "Decision", "Route"]), hide_index=True, width="stretch")
    st.markdown("Everything is deterministic and runs locally: no API key, no LLM, 0 EUR per claim. The optional "
                "VehiDE damage model reads real photos but never pays a claim on its own.")


# --- layout -----------------------------------------------------------------------------------

with st.sidebar:
    st.title("VeriClaim")
    st.caption("Traceable claim triage with a blind arbiter · team 2bsy · AXA HackShield 2026")
    page = st.radio("Page", PAGES, key="page", label_visibility="collapsed")
    st.divider()
    log_box = st.container()  # filled after the page, so a decision recorded on it is counted
    st.caption("Runs locally: synthetic data only, nothing is sent anywhere.")

{"Claims queue": page_queue, "Test a claim": page_try, "Evaluation": page_evaluation, "How it works": page_how}[page]()

with log_box:
    log = review_log()
    st.markdown(f"**Reviewer log**: {len(log)} decision(s)")
    if log:
        st.download_button("Download the log (JSON)", json.dumps(log, indent=2, ensure_ascii=False),
                           file_name="review-log.json", mime="application/json")
