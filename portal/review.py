"""What the review portal shows, without Streamlit: runs, claim files, the "test a claim" edits.

Everything here calls the same pipeline as the CLI (``vericlaim.orchestrator.run``). Nothing is
written to the repository: a tested claim runs on a temporary copy of ``data/``.
"""

from __future__ import annotations

import copy
import io
import json
import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from vericlaim import orchestrator
from vericlaim.agents.contract_rag import load_contract
from vericlaim.ingest import REPO_ROOT, IngestResult, load_claim, load_claims
from vericlaim.orchestrator import RunResult
from vericlaim.results import compare
from vericlaim.schemas import AttachmentKind, Claim

DATASETS: dict[str, Path] = {
    "Required cases (4)": REPO_ROOT / "data/synthetic-dataset",
    "Held-out set (40)": REPO_ROOT / "eval/heldout",
    "Dev set (20)": REPO_ROOT / "eval/dev",
    "Sample claim (1)": REPO_ROOT / "data/sample-claim",
}
REQUIRED = REPO_ROOT / "data/synthetic-dataset"
ROUTE_LABELS = {"automatic": "Automatic", "human_review": "Human review", "fraud_review": "Fraud review"}
# reviewer actions on a claim the pipeline sent to a person
REVIEW_ACTIONS = ["Approve the payout", "Refuse the claim", "Ask the customer for documents", "Refer to the fraud team"]


@dataclass
class AttachmentView:
    ref: str  # as written in the claim
    kind: str  # image | document | unsupported
    exists: bool
    text: str | None = None  # a text estimate, or the text layer of a PDF
    image: Any = None  # a PIL image, for display
    note: str | None = None  # why it cannot be shown


@dataclass
class ClaimRun:
    ingested: IngestResult
    result: RunResult
    expected: dict[str, Any] | None = None  # the label, when the dataset has one
    perturbation: dict[str, Any] | None = None  # applied by the evaluation harness (cases-meta.json)
    attachments: list[AttachmentView] | None = None  # filled when the files will not outlive the run

    @property
    def claim(self) -> Claim | None:
        return self.ingested.claim

    @property
    def matches(self) -> dict[str, bool] | None:
        return compare(self.result.decision, self.expected) if self.expected else None


# --- datasets ---------------------------------------------------------------------------


def _expected(folder: Path) -> dict[str, dict[str, Any]]:
    path = folder / "expected-results.json"
    if not path.exists():
        return {}
    return {e["claim_id"]: e for e in json.loads(path.read_text(encoding="utf-8"))}


def _perturbations(folder: Path) -> dict[str, dict[str, Any] | None]:
    """The evaluation sets name, in ``cases-meta.json``, a perturbation the harness applies (the
    document agent returning invalid output): applied here too, as ``eval.run_eval`` does."""
    path = folder / "cases-meta.json"
    if not path.exists():
        return {}
    return {m["claim_id"]: m.get("perturbation") for m in json.loads(path.read_text(encoding="utf-8"))}


def run_dataset(folder: Path) -> list[ClaimRun]:
    """Run every claim of a dataset folder (claims.json + policies.json) or a claim folder."""
    from eval.run_eval import _extractor_for  # the evaluation harness's own perturbation

    ingested = load_claims(folder) if (folder / "claims.json").exists() else [load_claim(folder)]
    labels, perturbations = _expected(folder), _perturbations(folder)
    runs = []
    for item in ingested:
        claim_id = item.claim.claim_id if item.claim else item.claim_id
        result = orchestrator.run(item, doc_extractor=_extractor_for(perturbations.get(claim_id)))
        runs.append(ClaimRun(item, result, labels.get(result.claim_id), perturbations.get(claim_id)))
    return runs


def queue_rows(runs: list[ClaimRun]) -> list[dict[str, Any]]:
    rows = []
    for run in runs:
        d = run.result.decision
        m = run.matches
        rows.append({
            "Claim": d.claim_id,
            "Route": ROUTE_LABELS[d.route.value],
            "Decision": d.decision.value.replace("_", " "),
            "Fraud risk": d.fraud_risk.value,
            "Fraud score": d.fraud_score,
            "Amount (EUR)": d.eligible_amount_eur,
            "Rule": d.rule,
            "Confidence": d.confidence,
            "Errors": len(d.error_states),
            "Matches label": None if m is None else all(m.values()),
            "Why": d.explanation,
        })
    return rows


def summary(runs: list[ClaimRun]) -> dict[str, Any]:
    routes = [r.result.decision.route.value for r in runs]
    labelled = [r.matches for r in runs if r.matches is not None]
    return {
        "claims": len(runs),
        **{route: routes.count(route) for route in ROUTE_LABELS},
        "labelled": len(labelled),
        "matching": sum(all(m.values()) for m in labelled),
        "paid_eur": sum(r.result.decision.eligible_amount_eur or 0 for r in runs),
    }


# --- one claim file ---------------------------------------------------------------------


def clauses() -> dict[str, tuple[str, str]]:
    """Clause id -> (title, text), from the synthetic contract every decision cites."""
    return {c.clause_id: (c.title, c.text) for c in load_contract().clauses}


def svg_image(path: Path):
    from reportlab.graphics import renderPM
    from svglib.svglib import svg2rlg

    drawing = svg2rlg(str(path))
    if drawing is None:
        raise ValueError("not a readable SVG")
    return renderPM.drawToPIL(drawing, dpi=96)


def attachment_views(claim: Claim | None) -> list[AttachmentView]:
    """What a reviewer can open: the photo as an image, the estimate as text."""
    if claim is None:
        return []
    views = []
    for att in claim.attachments:
        path = Path(att.path)
        kind = att.kind.value if att.kind else "unsupported"
        view = AttachmentView(att.ref, kind, att.exists)
        if not att.exists:
            view.note = "the file is missing"
        elif att.kind is AttachmentKind.IMAGE:
            try:
                if path.suffix.lower() == ".svg":
                    view.image = svg_image(path)
                else:
                    from PIL import Image

                    with Image.open(path) as img:
                        view.image = img.convert("RGB")
                        view.image.thumbnail((900, 900))
            except Exception as exc:  # shown, not raised: the pipeline records its own error
                view.note = f"cannot be displayed ({type(exc).__name__})"
        elif att.kind is AttachmentKind.DOCUMENT:
            try:
                if path.suffix.lower() == ".pdf":
                    from pypdf import PdfReader

                    view.text = "\n".join(page.extract_text() or "" for page in PdfReader(path).pages)
                else:
                    view.text = path.read_text(encoding="utf-8", errors="replace")
            except Exception as exc:
                view.note = f"cannot be displayed ({type(exc).__name__})"
        else:
            view.note = "file type not supported by the pipeline"
        views.append(view)
    return views


def decision_json(run: ClaimRun) -> str:
    return json.dumps(run.result.decision.model_dump(mode="json"), indent=2, ensure_ascii=False)


# --- test a claim -------------------------------------------------------------------------


@dataclass
class ClaimEdits:
    """Changes to one of the required cases. ``None`` keeps the original value."""

    incident_date: str | None = None
    incident_type: str | None = None
    description: str | None = None
    declared_amount_eur: float | None = None
    remove_declared_amount: bool = False
    policy_id: str | None = None
    reported_by: str | None = None
    estimate_text: str | None = None  # replaces (or adds) the repair estimate
    remove_estimate: bool = False
    remove_photos: bool = False
    photo: tuple[str, bytes] | None = None  # (file name, content): an extra photo


def required_claims() -> dict[str, dict[str, Any]]:
    return {c["claim_id"]: c for c in json.loads((REQUIRED / "claims.json").read_text(encoding="utf-8"))}


def policy_ids() -> list[str]:
    return [p["policy_id"] for p in json.loads((REQUIRED / "policies.json").read_text(encoding="utf-8"))]


def estimate_text(claim: dict[str, Any]) -> str | None:
    for ref in claim.get("attachments", []):
        if ref.endswith(".txt"):
            path = (REQUIRED / ref).resolve()
            if path.exists():
                return path.read_text(encoding="utf-8")
    return None


def edited_claim(base: dict[str, Any], edits: ClaimEdits) -> dict[str, Any]:
    """The claim JSON after the edits (attachments still relative to the dataset folder)."""
    claim = copy.deepcopy(base)
    incident = claim.setdefault("incident", {})
    for key, value in (("date", edits.incident_date), ("type", edits.incident_type),
                       ("description", edits.description)):
        if value is not None:
            incident[key] = value
    if edits.remove_declared_amount:
        claim.pop("estimated_amount_eur", None)
    elif edits.declared_amount_eur is not None:
        claim["estimated_amount_eur"] = edits.declared_amount_eur
    if edits.policy_id is not None:
        claim["policy_id"] = edits.policy_id
    if edits.reported_by is not None:
        claim["reported_by"] = edits.reported_by
    attachments = claim.get("attachments", [])
    if edits.remove_photos:
        attachments = [a for a in attachments if not _is_photo(a)]
    if edits.remove_estimate:
        attachments = [a for a in attachments if not _is_estimate(a)]
    elif edits.estimate_text is not None:
        attachments = [a for a in attachments if not _is_estimate(a)] + ["../sample-claim/tested-estimate.txt"]
    if edits.photo is not None:
        attachments = attachments + [f"../sample-claim/tested-photo{Path(edits.photo[0]).suffix.lower()}"]
    claim["attachments"] = attachments
    return claim


def _is_photo(ref: str) -> bool:
    return Path(ref).suffix.lower() in {".svg", ".jpg", ".jpeg", ".png", ".webp", ".bmp"}


def _is_estimate(ref: str) -> bool:
    return Path(ref).suffix.lower() in {".txt", ".pdf"}


def try_claim(claim_id: str, edits: ClaimEdits) -> ClaimRun:
    """Run one required case after the edits, on a temporary copy of ``data/``. The files are
    read for display before the copy is deleted."""
    base = required_claims()[claim_id]
    claim = edited_claim(base, edits)
    with tempfile.TemporaryDirectory(prefix="vericlaim-portal-") as tmp:
        data = Path(tmp) / "data"
        for name in ("synthetic-dataset", "sample-claim"):
            shutil.copytree(REPO_ROOT / "data" / name, data / name)
        folder = data / "synthetic-dataset"
        (folder / "claims.json").write_text(json.dumps([claim], ensure_ascii=False), encoding="utf-8")
        if edits.estimate_text is not None and not edits.remove_estimate:
            (data / "sample-claim/tested-estimate.txt").write_text(edits.estimate_text, encoding="utf-8")
        if edits.photo is not None:
            (data / f"sample-claim/tested-photo{Path(edits.photo[0]).suffix.lower()}").write_bytes(edits.photo[1])
        ingested = load_claims(folder)[0]
        run = ClaimRun(ingested, orchestrator.run(ingested))
        run.attachments = attachment_views(ingested.claim)
    return run


def differences(before: RunResult, after: RunResult) -> list[tuple[str, str, str]]:
    """(field, before, after) for each decision field that changed."""
    out = []
    b, a = before.decision, after.decision
    for name, get in (("decision", lambda d: d.decision.value), ("route", lambda d: d.route.value),
                      ("fraud risk", lambda d: d.fraud_risk.value), ("fraud score", lambda d: f"{d.fraud_score:g}"),
                      ("amount (EUR)", lambda d: "-" if d.eligible_amount_eur is None else f"{d.eligible_amount_eur:g}"),
                      ("rule", lambda d: str(d.rule)), ("citations", lambda d: ", ".join(d.citations)),
                      ("error states", lambda d: ", ".join(e.value for e in d.error_states) or "-")):
        if get(b) != get(a):
            out.append((name, get(b), get(a)))
    return out


# --- evaluation ---------------------------------------------------------------------------


def load_results() -> dict[str, Any]:
    """The committed result files (written by eval.run_eval, eval.attacks, eval.final_test and the Kaggle run)."""
    out: dict[str, Any] = {}
    for key, rel in (("metrics", "results/metrics.json"), ("attacks", "results/attacks.json"),
                     ("final", "results/final-test.json"), ("vehide", "results/vehide/metrics.json")):
        path = REPO_ROOT / rel
        out[key] = json.loads(path.read_text(encoding="utf-8")) if path.exists() else None
    return out


def image_bytes(image) -> bytes:
    buf = io.BytesIO()
    image.save(buf, format="PNG")
    return buf.getvalue()
