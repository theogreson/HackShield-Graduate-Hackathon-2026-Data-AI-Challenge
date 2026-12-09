"""Readable console view of one run: specialist outputs -> EvidenceStore ids -> decision.

    python -m vericlaim demo                       # the 3 demo cases (normal, suspect, missing file)
    python -m vericlaim demo data/sample-claim     # any claim folder, claim JSON or dataset
    python -m vericlaim demo data/synthetic-dataset --claim CLM-SYN-003 --letter
    python -m vericlaim demo --full                # also every retrieved clause in full

Nothing is written to disk. The missing-file case deletes the repair estimate in a
temporary copy of ``data/``, never in the repository.
"""

from __future__ import annotations

import os
import sys
import textwrap
from dataclasses import dataclass
from typing import Callable

from vericlaim.orchestrator import RunResult
from vericlaim.schemas import Evidence

WIDTH = 100

# Which specialist wrote an evidence, from its id prefix (ARCHITECTURE.md naming).
AGENTS = [
    ("ev-form-", "Form agent", "claim form"),
    ("ev-policy-", "Policy agent", "policy record"),
    ("ev-pdf-", "Document agent", "repair estimate"),
    ("ev-image-", "Image agent", "damage photos"),
    ("ev-contract-", "Contract RAG", "contract clauses and checks"),
]


class Style:
    """ANSI styling, or plain text when ``enabled`` is False."""

    def __init__(self, enabled: bool) -> None:
        self.enabled = enabled

    def _wrap(self, code: str, text: str) -> str:
        return f"\033[{code}m{text}\033[0m" if self.enabled else text

    def bold(self, t: str) -> str: return self._wrap("1", t)  # noqa: E704
    def dim(self, t: str) -> str: return self._wrap("2", t)  # noqa: E704
    def green(self, t: str) -> str: return self._wrap("32", t)  # noqa: E704
    def yellow(self, t: str) -> str: return self._wrap("33", t)  # noqa: E704
    def red(self, t: str) -> str: return self._wrap("31", t)  # noqa: E704
    def cyan(self, t: str) -> str: return self._wrap("36", t)  # noqa: E704


def use_color(stream=sys.stdout) -> bool:
    """Color only on a real terminal, and never when NO_COLOR is set (no-color.org)."""
    if os.environ.get("NO_COLOR") or not hasattr(stream, "isatty") or not stream.isatty():
        return False
    if os.name == "nt":
        os.system("")  # turns on ANSI escape handling in the Windows console
    return True


def _wrap(text: str, indent: int) -> list[str]:
    return textwrap.wrap(text, WIDTH, initial_indent=" " * indent, subsequent_indent=" " * (indent + 2),
                         break_on_hyphens=False, break_long_words=False) or [""]


def _is_clause(ev: Evidence) -> bool:
    return ev.evidence_id.startswith("ev-contract-c-")


def _agent_of(evidence_id: str) -> str:
    return next((name for prefix, name, _ in AGENTS if evidence_id.startswith(prefix)), "Other")


def _route_style(s: Style, route: str) -> Callable[[str], str]:
    return {"automatic": s.green, "human_review": s.yellow, "fraud_review": s.red}.get(route, s.bold)


def render(result: RunResult, *, title: str | None = None, letter: bool = False, color: bool = False,
           full: bool = False) -> str:
    """``full=False`` folds the retrieved clauses nobody cites into one line."""
    s, store, d = Style(color), result.store, result.decision
    # a clause is cited by its clause id (C-01), its evidence carries that id in its attributes
    cited = set(d.citations) | {ev.evidence_id for ev in store.evidences
                                if _is_clause(ev) and ev.attributes.get("clause_id") in d.citations}
    out: list[str] = []
    rule = "=" * WIDTH

    out += [s.bold(rule), s.bold(f" {title or result.claim_id}") + (f"   {s.dim(result.claim_id)}" if title else ""),
            s.bold(rule), ""]

    # 1. pipeline
    out.append(s.cyan("1. Pipeline") + s.dim("  (fixed order, code-driven; each step timed, retried once on a crash)"))
    for st in result.steps:
        status = {"ok": s.green, "failed": s.yellow, "crashed": s.red}.get(st.status, s.dim)(f"{st.status:<8}")
        extra = []
        if st.attempts > 1:
            extra.append(f"{st.attempts} attempts")
        if st.rejected_outputs:
            extra.append(f"{st.rejected_outputs} output(s) rejected")
        if st.message:
            extra.append(st.message)
        out.append((f"   {st.step:<14} {status} {st.seconds * 1000:7.1f} ms  " + s.dim("; ".join(extra))).rstrip())
    out.append(f"   {'total':<14} {'':<8} {result.seconds * 1000:7.1f} ms")
    out.append("")

    # 2. specialist outputs, as evidences in the store
    out.append(s.cyan("2. Specialist outputs -> EvidenceStore")
               + s.dim(f"  ({len(store.evidences)} evidences; * = cited by the decision, directly or by clause id)"))
    by_agent: dict[str, list[Evidence]] = {}
    for ev in store.evidences:
        by_agent.setdefault(_agent_of(ev.evidence_id), []).append(ev)
    for _, name, what in AGENTS + [("", "Other", "")]:
        evs = by_agent.get(name, [])
        if name == "Other" and not evs:
            continue
        out.append(f"   {s.bold(name)} " + s.dim(f"({what})" if what else ""))
        if not evs:
            out.append("     " + s.yellow("no evidence written"))
        folded = [ev for ev in evs if not full and _is_clause(ev) and ev.evidence_id not in cited]
        for ev in (e for e in evs if e not in folded):
            mark = s.bold("*") if ev.evidence_id in cited else " "
            head = f"   {mark} {ev.evidence_id:<30} {ev.confidence:4.2f}  "
            body = textwrap.wrap(ev.claim, WIDTH - len(head), break_on_hyphens=False) or [""]
            out.append(head + body[0])
            out += [" " * len(head) + line for line in body[1:]]
        if folded:
            names = ", ".join(f"{ev.attributes.get('clause_id', ev.evidence_id)} {ev.attributes.get('title', '')}".strip()
                              for ev in folded)
            out += _wrap(f"  {len(folded)} clause(s) retrieved, not cited: {names}" + s.dim("  (--full to show)"), 3)
    out.append("")

    # 3. error states
    out.append(s.cyan("3. Error states recorded"))
    if not store.error_states:
        out.append("   none")
    for e in store.error_states:
        out += [s.yellow(line) for line in _wrap(f"{e.state} [{e.stage}] {e.message}", 3)]
    out.append("")

    # 4. consistency and fraud
    out.append(s.cyan("4. Consistency and fraud signals") + s.dim("  (a signal is not proof of fraud, C-04)"))
    if store.consistency is None:
        out.append("   consistency: not assessed")
    else:
        out.append(f"   consistency: {s.bold(str(store.consistency.status))}")
        for issue in store.consistency.issue_details:
            out += _wrap(f"- {issue.reason}  " + s.dim("[" + ", ".join(issue.evidence_ids) + "]"), 5)
    if store.fraud is None:
        out.append("   fraud: not assessed")
    else:
        from vericlaim.fraud import HIGH_THRESHOLD

        risk = str(store.fraud.risk)
        risk_s = (s.red if risk == "high" else s.green if risk == "low" else s.yellow)(risk)
        out.append(f"   fraud score {store.fraud.score:g} (review threshold {HIGH_THRESHOLD:g}) -> risk {risk_s}")
        for sig in store.fraud.signal_details:
            out += _wrap(f"- {sig.id} (+{sig.weight:g}): {sig.reason}  " + s.dim("[" + ", ".join(sig.evidence_ids) + "]"),
                         5)
        if not store.fraud.signal_details:
            out.append("     no signal")
    out.append("")

    # 5. decision
    route = _route_style(s, str(d.route))
    out.append(s.cyan("5. Decision") + s.dim("  (blind arbiter: reads only the EvidenceStore; citations validated)"))
    amount = f"   amount {d.eligible_amount_eur:g} EUR" if d.eligible_amount_eur is not None else ""
    out.append(f"   {s.bold(str(d.decision))} / {route(str(d.route))} / fraud risk {d.fraud_risk}"
               f"   rule {d.rule}   confidence {d.confidence:g}{amount}")
    out += _wrap(d.explanation, 3)
    rep = result.citation_report
    if rep.rejected_outputs:
        out.append("   " + s.yellow(f"validator rejected {rep.rejected_outputs} output(s): " + " / ".join(rep.rejections)))
    out.append("   Citations:")
    titles = {ev.attributes.get("clause_id"): ev.attributes.get("title") for ev in store.evidences
              if ev.attributes.get("clause_id") and ev.attributes.get("title")}
    for c in d.citations:
        if c.startswith("ev-"):
            text = store.get(c).claim if store.has(c) else s.red("NOT IN THE STORE")
            out += _wrap(f"{c:<30} {text}", 5)
        else:
            out += _wrap(f"{c:<30} {titles.get(c, 'contract clause')}", 5)
    out.append("")

    if letter:
        out.append(s.cyan("6. Draft letter") + s.dim("  (for the claims handler to check before sending)"))
        out += [("   " + line).rstrip() for line in result.letter.rstrip("\n").splitlines()]
        out.append("")
    return "\n".join(out)


# --- the three demo cases -----------------------------------------------------------


@dataclass
class DemoCase:
    key: str
    title: str
    run: Callable[[], RunResult]


def _synthetic(claim_id: str) -> RunResult:
    from vericlaim import orchestrator
    from vericlaim.ingest import REPO_ROOT

    return next(r for r in orchestrator.run_path(REPO_ROOT / "data/synthetic-dataset") if r.claim_id == claim_id)


def _missing_file() -> RunResult:
    from vericlaim.perturbations import PERTURBATIONS, run_perturbation

    return run_perturbation(next(p for p in PERTURBATIONS if p.name == "missing_document"))


DEMO_CASES = [
    DemoCase("normal", "Normal case: covered collision, paid automatically", lambda: _synthetic("CLM-SYN-001")),
    DemoCase("suspect", "Suspect case: contradictions -> fraud review", lambda: _synthetic("CLM-SYN-003")),
    DemoCase("missing-file", "Degraded case: the repair estimate file is missing (CLM-SYN-001, temporary copy)",
             _missing_file),
]
