"""Shared data models for VeriClaim.

The EvidenceStore mirrors ``contracts/evidence-store.schema.json``. Every agent
writes ``Evidence`` objects into it, and the arbiter reads nothing else.
"""

from __future__ import annotations

import datetime as dt
from enum import StrEnum
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

EVIDENCE_ID_PATTERN = r"^ev-[a-z0-9-]+$"
CLAUSE_ID_PATTERN = r"^C-\d{2}$"
# A citation is either an evidence id (EvidenceStore) or a contract clause id.
CITATION_PATTERN = r"^(ev-[a-z0-9-]+|C-\d{2})$"


class _Model(BaseModel):
    # Unknown keys are rejected so a typo in an agent's output fails loudly.
    model_config = ConfigDict(extra="forbid", use_enum_values=False)


class SourceType(StrEnum):
    FORM = "form"
    IMAGE = "image"
    PDF = "pdf"
    AUDIO = "audio"
    CONTRACT = "contract"


class Evidence(_Model):
    """One structured finding, traceable to its source."""

    evidence_id: str = Field(pattern=EVIDENCE_ID_PATTERN)
    source_type: SourceType
    source_ref: str | None = None
    claim: str = Field(min_length=1)
    confidence: float = Field(ge=0, le=1)
    attributes: dict[str, Any] = Field(default_factory=dict)


class ConsistencyStatus(StrEnum):
    CONSISTENT = "consistent"
    AMBIGUOUS = "ambiguous"
    INCONSISTENT = "inconsistent"


class FraudRisk(StrEnum):
    LOW = "low"
    HIGH = "high"
    UNKNOWN = "unknown"  # key evidence missing: nothing to compare against


EvidenceId = Annotated[str, Field(pattern=EVIDENCE_ID_PATTERN)]


class FraudSignal(_Model):
    """One explainable fraud signal. A signal is never proof of fraud (C-04)."""

    id: str = Field(pattern=r"^[a-z0-9_-]+$")  # e.g. "amount_mismatch"
    weight: float = Field(ge=0, le=1)  # contribution to the score
    reason: str = Field(min_length=1)  # readable, shown to the reviewer
    evidence_ids: list[EvidenceId] = Field(min_length=1)


class ConsistencyIssue(_Model):
    reason: str = Field(min_length=1)
    evidence_ids: list[EvidenceId] = Field(min_length=1)


class FraudAssessment(_Model):
    """The store's ``fraud`` field.

    ``score`` and ``signals`` are the starter contract. ``risk`` and
    ``signal_details`` are our extension (design decision 8); ``signals`` holds
    the readable reasons of ``signal_details``.
    """

    score: float = Field(ge=0, le=1)
    signals: list[str] = Field(default_factory=list)
    risk: FraudRisk = FraudRisk.UNKNOWN
    signal_details: list[FraudSignal] = Field(default_factory=list)

    @classmethod
    def from_signals(cls, score: float, risk: FraudRisk, details: list[FraudSignal]) -> FraudAssessment:
        return cls(score=score, risk=risk, signals=[d.reason for d in details], signal_details=details)


class ConsistencyAssessment(_Model):
    """The store's ``consistency`` field (``issue_details`` is our extension)."""

    status: ConsistencyStatus
    issues: list[str] = Field(default_factory=list)
    issue_details: list[ConsistencyIssue] = Field(default_factory=list)

    @classmethod
    def from_issues(cls, status: ConsistencyStatus, details: list[ConsistencyIssue]) -> ConsistencyAssessment:
        return cls(status=status, issues=[d.reason for d in details], issue_details=details)


class ErrorState(StrEnum):
    """Observable failure states. None of them may crash the pipeline."""

    INVALID_INPUT = "invalid_input"  # malformed claim, missing/unsupported file
    LOW_QUALITY = "low_quality"  # file readable but unusable (empty, blank image)
    EXTRACTION_FAILED = "extraction_failed"  # agent output rejected after one retry
    CITATION_INVALID = "citation_invalid"  # decision cites an unknown ev-*/C-* id
    NEEDS_HUMAN_REVIEW = "needs_human_review"  # catch-all escalation


class ErrorRecord(_Model):
    """One recorded error, kept in the store so the blind arbiter can see it."""

    state: ErrorState
    stage: str = Field(min_length=1)  # e.g. "ingest", "doc_agent", "validator"
    message: str = Field(min_length=1)
    source_ref: str | None = None


class EvidenceStore(_Model):
    """All evidence for one claim: the arbiter's only input."""

    claim_id: str = Field(min_length=1)
    domain: Literal["auto"] = "auto"
    evidences: list[Evidence] = Field(default_factory=list)
    # None while the pipeline is still running; the contract requires both
    # once the store is complete (see ``is_complete``).
    fraud: FraudAssessment | None = None
    consistency: ConsistencyAssessment | None = None
    # Extension (allowed by the contract): errors met while building the store.
    error_states: list[ErrorRecord] = Field(default_factory=list)

    @model_validator(mode="after")
    def _unique_ids(self) -> EvidenceStore:
        seen: set[str] = set()
        for ev in self.evidences:
            if ev.evidence_id in seen:
                raise ValueError(f"duplicate evidence_id: {ev.evidence_id}")
            seen.add(ev.evidence_id)
        return self

    @model_validator(mode="after")
    def _references_exist(self) -> EvidenceStore:
        """Fraud signals and consistency issues may only cite evidence in this store."""
        known = self.ids()
        refs: list[str] = []
        if self.fraud:
            refs += [i for d in self.fraud.signal_details for i in d.evidence_ids]
        if self.consistency:
            refs += [i for d in self.consistency.issue_details for i in d.evidence_ids]
        missing = sorted(set(refs) - known)
        if missing:
            raise ValueError(f"fraud/consistency cite unknown evidence ids: {missing}")
        return self

    # --- helpers -----------------------------------------------------------

    def ids(self) -> set[str]:
        return {ev.evidence_id for ev in self.evidences}

    def has(self, evidence_id: str) -> bool:
        return evidence_id in self.ids()

    def get(self, evidence_id: str) -> Evidence:
        for ev in self.evidences:
            if ev.evidence_id == evidence_id:
                return ev
        raise KeyError(evidence_id)

    def by_source(self, source_type: SourceType) -> list[Evidence]:
        return [ev for ev in self.evidences if ev.source_type == source_type]

    def add(self, evidence: Evidence) -> Evidence:
        if self.has(evidence.evidence_id):
            raise ValueError(f"duplicate evidence_id: {evidence.evidence_id}")
        self.evidences.append(evidence)
        return evidence

    def add_error(
        self, state: ErrorState, stage: str, message: str, source_ref: str | None = None
    ) -> ErrorRecord:
        record = ErrorRecord(state=state, stage=stage, message=message, source_ref=source_ref)
        self.error_states.append(record)
        return record

    def is_complete(self) -> bool:
        return self.fraud is not None and self.consistency is not None

    def to_contract_dict(self) -> dict[str, Any]:
        """JSON-ready dict in the contract's shape (unset optional keys dropped)."""
        return self.model_dump(mode="json", exclude_none=True)


# --- Decision -----------------------------------------------------------------


class CoverageDecision(StrEnum):
    COVERED = "covered"
    NOT_COVERED = "not_covered"
    UNDETERMINED = "undetermined"


class Route(StrEnum):
    AUTOMATIC = "automatic"
    HUMAN_REVIEW = "human_review"
    FRAUD_REVIEW = "fraud_review"


class Decision(_Model):
    """The arbiter's output, in the shape of RESULTS_EXPECTATIONS.md.

    ``decision`` is what ``expected-results.json`` calls ``coverage_decision``.
    """

    claim_id: str = Field(min_length=1)
    decision: CoverageDecision
    route: Route
    needs_human_review: bool
    fraud_score: float = Field(ge=0, le=1)
    fraud_risk: FraudRisk
    fraud_signals: list[str] = Field(default_factory=list)
    eligible_amount_eur: float | None = Field(default=None, ge=0)
    citations: list[Annotated[str, Field(pattern=CITATION_PATTERN)]] = Field(min_length=1)
    confidence: float = Field(ge=0, le=1)
    explanation: str = Field(min_length=1)
    error_states: list[ErrorState] = Field(default_factory=list)
    rule: int | None = Field(default=None, ge=0, le=6)  # arbiter rule that fired (PLAN design decision 3)

    @model_validator(mode="after")
    def _coherent(self) -> Decision:
        if self.needs_human_review != (self.route is not Route.AUTOMATIC):
            raise ValueError("needs_human_review must be true exactly when route is not automatic")
        if self.decision is CoverageDecision.COVERED and self.eligible_amount_eur is None:
            raise ValueError("a covered decision needs eligible_amount_eur")
        if self.decision is not CoverageDecision.COVERED and self.eligible_amount_eur not in (None, 0):
            raise ValueError("only a covered decision has a positive eligible amount")
        return self

    @property
    def coverage_decision(self) -> CoverageDecision:
        """Name used by expected-results.json."""
        return self.decision

    def evidence_citations(self) -> list[str]:
        return [c for c in self.citations if c.startswith("ev-")]

    def clause_citations(self) -> list[str]:
        return [c for c in self.citations if c.startswith("C-")]


# --- Claim (ingestion output) -------------------------------------------------


class AttachmentKind(StrEnum):
    IMAGE = "image"
    DOCUMENT = "document"  # repair estimate: .pdf or .txt (the starter's "pdf" is a .txt)


class Attachment(_Model):
    """One attached file. ``kind`` is None when the file type is not supported."""

    ref: str  # path exactly as written in the claim
    path: str  # resolved absolute path
    kind: AttachmentKind | None = None
    declared_type: str | None = None  # sample format only: {"type": "pdf", ...}
    exists: bool = False

    @property
    def usable(self) -> bool:
        return self.exists and self.kind is not None


class Policy(_Model):
    policy_id: str = Field(min_length=1)
    product: str | None = None
    effective_from: dt.date | None = None
    effective_to: dt.date | None = None
    coverage: list[str] = Field(default_factory=list)  # raw labels; normalized by the policy agent
    deductible_eur: float | None = Field(default=None, ge=0)


class Incident(_Model):
    # Optional so a malformed claim still loads; missing fields are error states.
    date: dt.date | None = None
    type: str | None = None  # absent in the sample claim
    description: str | None = None
    location: str | None = None


class Claim(_Model):
    """One claim, whatever its source format."""

    claim_id: str = Field(min_length=1)
    domain: Literal["auto"] = "auto"
    source_format: Literal["sample", "synthetic"]
    source_ref: str  # file the claim was read from
    declared_at: dt.datetime | None = None
    reported_by: str | None = None
    incident: Incident = Field(default_factory=Incident)
    declared_amount_eur: float | None = Field(default=None, ge=0)
    policy_id: str | None = None
    policy: Policy | None = None
    attachments: list[Attachment] = Field(default_factory=list)

    def attachments_of(self, kind: AttachmentKind) -> list[Attachment]:
        return [a for a in self.attachments if a.usable and a.kind is kind]
