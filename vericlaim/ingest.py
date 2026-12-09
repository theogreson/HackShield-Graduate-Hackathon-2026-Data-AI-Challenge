"""Load and validate claims from both starter formats into one ``Claim`` model.

Ingestion never raises on bad input. It returns the claim it could build plus
a list of ``ErrorRecord``s; the orchestrator copies them into the EvidenceStore
so the blind arbiter can see them.

Formats:
- **sample** (``data/sample-claim/claim.json``): nested ``incident`` and
  embedded ``policy``; attachments are ``{"type", "path"}``.
- **synthetic** (``data/synthetic-dataset/claims.json``): a list of claims with a
  ``policy_id`` looked up in ``policies.json``; attachments are plain strings,
  relative to the dataset folder; their type is inferred from the extension.
"""

from __future__ import annotations

import datetime as dt
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from vericlaim.schemas import (
    Attachment,
    AttachmentKind,
    Claim,
    ErrorRecord,
    ErrorState,
    EvidenceStore,
    Incident,
    Policy,
)

STAGE = "ingest"
REPO_ROOT = Path(__file__).resolve().parents[1]


def display_path(path: str | Path) -> str:
    """Path as it may appear in results: repo-relative with ``/``.

    Results are committed and published, so an absolute path would leak the local
    folder (and user name) and differ between machines. A file outside the repo
    shows only its name.
    """
    resolved = Path(path).resolve()
    try:
        return resolved.relative_to(REPO_ROOT).as_posix()
    except ValueError:
        return resolved.name

# The file extension decides the kind; the declared type is only cross-checked.
SUPPORTED_EXTENSIONS: dict[str, AttachmentKind] = {
    ".svg": AttachmentKind.IMAGE,
    ".png": AttachmentKind.IMAGE,
    ".jpg": AttachmentKind.IMAGE,
    ".jpeg": AttachmentKind.IMAGE,
    ".pdf": AttachmentKind.DOCUMENT,
    ".txt": AttachmentKind.DOCUMENT,  # the starter's repair "pdf" is a .txt
}
DECLARED_TYPES: dict[str, AttachmentKind] = {
    "image": AttachmentKind.IMAGE,
    "photo": AttachmentKind.IMAGE,
    "pdf": AttachmentKind.DOCUMENT,
    "document": AttachmentKind.DOCUMENT,
    "estimate": AttachmentKind.DOCUMENT,
    "txt": AttachmentKind.DOCUMENT,
}


@dataclass
class IngestResult:
    """A loaded claim (None if unrecoverable) and every problem found."""

    claim: Claim | None
    errors: list[ErrorRecord] = field(default_factory=list)
    claim_id: str | None = None  # known even when ``claim`` is None, if readable

    @property
    def ok(self) -> bool:
        return self.claim is not None and not self.errors

    def new_store(self) -> EvidenceStore:
        """Empty EvidenceStore for this claim, pre-filled with the ingest errors."""
        claim_id = self.claim.claim_id if self.claim else (self.claim_id or "UNKNOWN")
        return EvidenceStore(claim_id=claim_id, error_states=list(self.errors))


class _Errors:
    def __init__(self, source_ref: str) -> None:
        self.source_ref = source_ref
        self.items: list[ErrorRecord] = []

    def add(self, message: str, pointer: str = "", state: ErrorState = ErrorState.INVALID_INPUT) -> None:
        ref = f"{self.source_ref}#{pointer}" if pointer else self.source_ref
        self.items.append(ErrorRecord(state=state, stage=STAGE, message=message, source_ref=ref))


# --- small parsers ----------------------------------------------------------


def _read_json(path: Path, errors: _Errors) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        errors.add(f"file not found: {display_path(path)}")
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        errors.add(f"invalid JSON: {exc}")
    except OSError as exc:
        errors.add(f"cannot read file: {exc}")
    return None


def _parse_date(value: Any, pointer: str, errors: _Errors, required: bool) -> dt.date | None:
    if value in (None, ""):
        if required:
            errors.add(f"missing required field {pointer}", pointer)
        return None
    try:
        return dt.date.fromisoformat(str(value))
    except ValueError:
        errors.add(f"invalid date {value!r} at {pointer} (expected YYYY-MM-DD)", pointer)
        return None


def _parse_datetime(value: Any, pointer: str, errors: _Errors) -> dt.datetime | None:
    if value in (None, ""):
        return None
    try:
        return dt.datetime.fromisoformat(str(value))
    except ValueError:
        errors.add(f"invalid timestamp {value!r} at {pointer}", pointer)
        return None


def _parse_amount(value: Any, pointer: str, errors: _Errors) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0:
        errors.add(f"invalid amount {value!r} at {pointer} (expected a number >= 0)", pointer)
        return None
    return float(value)


def _parse_text(value: Any, pointer: str, errors: _Errors, required: bool) -> str | None:
    if isinstance(value, str) and value.strip():
        return value.strip()
    if value is not None and not isinstance(value, str):
        errors.add(f"expected text at {pointer}, got {type(value).__name__}", pointer)
    elif required:
        errors.add(f"missing required field {pointer}", pointer)
    return None


# --- policies -----------------------------------------------------------------


def _parse_policy(raw: Any, pointer: str, errors: _Errors) -> Policy | None:
    if not isinstance(raw, dict):
        errors.add(f"policy at {pointer} must be an object", pointer)
        return None
    coverage = raw.get("coverage", [])
    if isinstance(coverage, str):  # sample claim: "dommages collision"
        coverage = [coverage]
    data = {
        "policy_id": raw.get("policy_id"),
        "product": raw.get("product"),
        "effective_from": _parse_date(raw.get("effective_from"), f"{pointer}/effective_from", errors, False),
        "effective_to": _parse_date(raw.get("effective_to"), f"{pointer}/effective_to", errors, False),
        "coverage": coverage,
        "deductible_eur": _parse_amount(raw.get("deductible_eur"), f"{pointer}/deductible_eur", errors),
    }
    try:
        policy = Policy(**data)
    except ValidationError as exc:
        errors.add(f"invalid policy at {pointer}: {_short(exc)}", pointer)
        return None
    if policy.effective_from and policy.effective_to and policy.effective_from > policy.effective_to:
        errors.add(f"policy {policy.policy_id} ends before it starts", pointer)
    return policy


def load_policies(path: str | Path) -> tuple[dict[str, Policy], list[ErrorRecord]]:
    """Read ``policies.json`` into ``{policy_id: Policy}``."""
    path = Path(path)
    errors = _Errors(display_path(path))
    raw = _read_json(path, errors)
    policies: dict[str, Policy] = {}
    if raw is None:
        return policies, errors.items
    if not isinstance(raw, list):
        errors.add("policies file must contain a list")
        return policies, errors.items
    for i, item in enumerate(raw):
        policy = _parse_policy(item, f"/{i}", errors)
        if policy is None:
            continue
        if policy.policy_id in policies:
            errors.add(f"duplicate policy_id {policy.policy_id}", f"/{i}")
            continue
        policies[policy.policy_id] = policy
    return policies, errors.items


# --- attachments --------------------------------------------------------------


def _parse_attachment(raw: Any, pointer: str, base_dir: Path, errors: _Errors) -> Attachment | None:
    declared: str | None = None
    if isinstance(raw, str):
        ref = raw
    elif isinstance(raw, dict) and isinstance(raw.get("path"), str):
        ref = raw["path"]
        declared = raw.get("type") if isinstance(raw.get("type"), str) else None
    else:
        errors.add(f"attachment at {pointer} must be a path or {{type, path}}", pointer)
        return None
    if not ref.strip():
        errors.add(f"empty attachment path at {pointer}", pointer)
        return None

    path = (base_dir / ref).resolve()
    # Keep a relative ref as written (with /); never let an absolute one into results.
    ref = display_path(path) if Path(ref).is_absolute() or re.match(r"^[A-Za-z]:", ref) else ref.replace("\\", "/")
    kind = SUPPORTED_EXTENSIONS.get(path.suffix.lower())
    if kind is None:
        supported = ", ".join(sorted(SUPPORTED_EXTENSIONS))
        errors.add(f"unsupported attachment type {path.suffix or '(none)'} for {ref} (supported: {supported})", pointer)
    elif declared is not None:
        declared_kind = DECLARED_TYPES.get(declared.lower())
        if declared_kind is None:
            errors.add(f"unknown declared type {declared!r} for {ref}; using the extension", pointer)
        elif declared_kind is not kind:
            errors.add(f"declared type {declared!r} does not match extension of {ref}; using the extension", pointer)

    exists = path.is_file()
    if not exists:
        errors.add(f"attachment not found: {ref}", pointer)
    return Attachment(ref=ref, path=str(path), kind=kind, declared_type=declared, exists=exists)


# --- claims -------------------------------------------------------------------


def parse_claim(
    data: Any,
    base_dir: str | Path,
    source_ref: str,
    policies: dict[str, Policy] | None = None,
) -> IngestResult:
    """Build a ``Claim`` from one claim object in either format.

    ``base_dir`` is the folder attachment paths are relative to. ``policies`` is
    needed for the synthetic format (``policy_id`` lookup).
    """
    errors = _Errors(source_ref)
    base_dir = Path(base_dir)
    if not isinstance(data, dict):
        errors.add("claim must be a JSON object")
        return IngestResult(None, errors.items)

    claim_id = _parse_text(data.get("claim_id"), "/claim_id", errors, required=True)
    if claim_id is None:
        return IngestResult(None, errors.items)

    is_sample = isinstance(data.get("policy"), dict)
    incident_raw = data.get("incident")
    if not isinstance(incident_raw, dict):
        errors.add("missing required field /incident", "/incident")
        incident_raw = {}

    incident = Incident(
        date=_parse_date(incident_raw.get("date"), "/incident/date", errors, required=True),
        # The sample claim has no incident type; the synthetic format requires one.
        type=_parse_text(incident_raw.get("type"), "/incident/type", errors, required=not is_sample),
        description=_parse_text(incident_raw.get("description"), "/incident/description", errors, required=True),
        location=_parse_text(incident_raw.get("location"), "/incident/location", errors, required=False),
    )

    if is_sample:
        amount_ptr = "/incident/estimated_amount_eur"
        amount_raw = incident_raw.get("estimated_amount_eur")
        policy = _parse_policy(data["policy"], "/policy", errors)
        policy_id = policy.policy_id if policy else None
    else:
        amount_ptr = "/estimated_amount_eur"
        amount_raw = data.get("estimated_amount_eur")
        policy_id = _parse_text(data.get("policy_id"), "/policy_id", errors, required=True)
        policy = None
        if policy_id is not None:
            if policies is None:
                errors.add("no policies file given to resolve policy_id", "/policy_id")
            elif policy_id not in policies:
                errors.add(f"unknown policy id {policy_id}", "/policy_id")
            else:
                policy = policies[policy_id]

    raw_attachments = data.get("attachments", [])
    if not isinstance(raw_attachments, list):
        errors.add("attachments must be a list", "/attachments")
        raw_attachments = []
    attachments = [
        att
        for i, raw in enumerate(raw_attachments)
        if (att := _parse_attachment(raw, f"/attachments/{i}", base_dir, errors)) is not None
    ]

    try:
        claim = Claim(
            claim_id=claim_id,
            source_format="sample" if is_sample else "synthetic",
            source_ref=source_ref,
            declared_at=_parse_datetime(data.get("declared_at"), "/declared_at", errors),
            reported_by=_parse_text(data.get("reported_by"), "/reported_by", errors, required=False),
            incident=incident,
            declared_amount_eur=_parse_amount(amount_raw, amount_ptr, errors),
            policy_id=policy_id,
            policy=policy,
            attachments=attachments,
        )
    except ValidationError as exc:  # defensive: parsers above should prevent this
        errors.add(f"claim failed validation: {_short(exc)}")
        return IngestResult(None, errors.items, claim_id)
    return IngestResult(claim, errors.items, claim_id)


def load_claim(path: str | Path, policies: dict[str, Policy] | None = None) -> IngestResult:
    """Load one claim: a folder containing ``claim.json``, or a claim JSON file."""
    path = Path(path)
    if path.is_dir():
        path = path / "claim.json"
    errors = _Errors(display_path(path))
    data = _read_json(path, errors)
    if data is None:
        return IngestResult(None, errors.items)
    if isinstance(data, list):
        errors.add("file holds a list of claims; use load_claims()")
        return IngestResult(None, errors.items)
    return parse_claim(data, path.parent, display_path(path), policies)


def load_claims(claims_path: str | Path, policies_path: str | Path | None = None) -> list[IngestResult]:
    """Load a list of claims (synthetic format).

    ``policies_path`` defaults to ``policies.json`` next to the claims file.
    Policy-file errors are attached to every claim, since each may depend on it.
    """
    claims_path = Path(claims_path)
    if claims_path.is_dir():
        claims_path = claims_path / "claims.json"
    policies_path = Path(policies_path) if policies_path else claims_path.parent / "policies.json"

    policies, policy_errors = load_policies(policies_path)
    errors = _Errors(display_path(claims_path))
    data = _read_json(claims_path, errors)
    if data is None:
        return [IngestResult(None, errors.items + policy_errors)]
    if not isinstance(data, list):
        errors.add("claims file must contain a list")
        return [IngestResult(None, errors.items + policy_errors)]

    results = []
    for i, item in enumerate(data):
        result = parse_claim(item, claims_path.parent, f"{display_path(claims_path)}#/{i}", policies)
        result.errors = list(policy_errors) + result.errors
        results.append(result)
    return results


def _short(exc: ValidationError) -> str:
    return "; ".join(f"{'/'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors())
