"""Document agent: repair estimate (.txt / .pdf) -> amount, date and zone evidences.

Extraction is regex-based. Its output is validated against ``EstimateExtraction``;
an invalid output is rejected (logged and counted), regenerated once, and if still
invalid the agent records ``extraction_failed``. The extractor can be swapped (an
optional LLM, or the eval harness's malformed-output perturbation): any callable
``(text, attempt) -> dict`` works.
"""

from __future__ import annotations

import datetime as dt
import logging
import re
from pathlib import Path
from typing import Any, Callable

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from pypdf import PdfReader  # top-level: a missing package must fail loudly, not look like a bad file

from vericlaim.agents.base import AgentResult
from vericlaim.schemas import Attachment, AttachmentKind, Claim, ErrorState, Evidence, EvidenceStore, SourceType
from vericlaim.zones import parse_zones

AGENT = "doc_agent"
log = logging.getLogger("vericlaim.doc_agent")

Extractor = Callable[[str, int], Any]


class EstimateExtraction(BaseModel):
    """The only output shape the document agent accepts."""

    model_config = ConfigDict(extra="forbid")

    amount_eur: float | None = Field(default=None, ge=0, le=1_000_000)
    estimate_date: dt.date | None = None
    zone_text: str | None = None
    reference: str | None = None
    labels: dict[str, str] = Field(default_factory=dict)  # field -> line label, for source_ref


# --- reading --------------------------------------------------------------------


class Unreadable(Exception):
    pass


def read_text(path: Path) -> str:
    """Text of a .txt or .pdf estimate. Raises ``Unreadable`` when there is none."""
    if path.suffix.lower() == ".pdf":
        try:
            text = "\n".join(page.extract_text() or "" for page in PdfReader(str(path)).pages)
        except Exception as exc:  # pypdf raises many types on corrupt files
            raise Unreadable(f"corrupt or unreadable PDF ({type(exc).__name__})") from exc
        if not text.strip():
            raise Unreadable("PDF has no text layer (scanned image?)")
        return text

    data = path.read_bytes()
    if not data.strip():
        raise Unreadable("empty file")
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        text = data.decode("cp1252", errors="replace")
    printable = sum(ch.isprintable() or ch in "\n\r\t" for ch in text) / len(text)
    if printable < 0.9 or "�" in text[:200]:
        raise Unreadable("binary or garbled content")
    return text


# --- regex extraction -------------------------------------------------------------

_AMOUNT = re.compile(r"(?im)^\s*((?:montant|total|amount|net a payer)[^:\n]*)\s*:\s*([0-9][0-9   .,]*)\s*(?:eur|€)?")
# The label may put "date" anywhere: "Date du devis", "Estimate date", "Date of estimate".
_DATE = re.compile(r"(?im)^\s*([^:\n]*\bdate\b[^:\n]*)\s*:\s*(\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}/\d{4})")
_ZONE = re.compile(r"(?im)^\s*(zones?|pieces?|pièces?|damaged? parts?|parts?|(?:damaged? )?areas?)\s*:\s*(.+?)\s*$")
_REF = re.compile(r"(?im)^\s*(r[ée]f[ée]rence|ref)\s*:\s*(\S+)")


def parse_amount(raw: str) -> float | None:
    """'1850', '1 850,00', '1850.00', '1.850,00', '1,850.00' -> 1850.0"""
    s = re.sub(r"[\s  ]", "", raw).rstrip(".,")
    if not s:
        return None
    if "," in s and "." in s:
        decimal = "," if s.rfind(",") > s.rfind(".") else "."
        s = s.replace("." if decimal == "," else ",", "").replace(",", ".")
    elif "," in s or "." in s:
        sep = "," if "," in s else "."
        head, _, tail = s.rpartition(sep)
        s = f"{head.replace(sep, '')}.{tail}" if len(tail) <= 2 else s.replace(sep, "")
    try:
        return float(s)
    except ValueError:
        return None


def parse_date(raw: str) -> str | None:
    try:
        if "/" in raw:
            day, month, year = (int(x) for x in raw.split("/"))
            return dt.date(year, month, day).isoformat()  # French order: dd/mm/yyyy
        return dt.date.fromisoformat(raw).isoformat()
    except ValueError:
        return None


def regex_extract(text: str, attempt: int = 1) -> dict[str, Any]:
    out: dict[str, Any] = {"labels": {}}
    amounts = _AMOUNT.findall(text)
    if amounts:
        # Prefer the grand total ("Montant total TTC") over line items.
        label, raw = max(amounts, key=lambda m: ("total" in m[0].lower()) + ("ttc" in m[0].lower()))
        out["amount_eur"] = parse_amount(raw)
        out["labels"]["amount_eur"] = label.strip()
    if m := _DATE.search(text):
        out["estimate_date"] = parse_date(m.group(2))
        out["labels"]["estimate_date"] = m.group(1).strip()
    if m := _ZONE.search(text):
        out["zone_text"] = m.group(2)
        out["labels"]["zone_text"] = m.group(1).strip()
    if m := _REF.search(text):
        out["reference"] = m.group(2)
    return out


# --- agent ------------------------------------------------------------------------


def _extract_validated(text: str, extractor: Extractor, ref: str, result: AgentResult) -> EstimateExtraction | None:
    for attempt in (1, 2):  # first try + one regeneration
        if attempt == 2:
            result.regenerations += 1
        try:
            return EstimateExtraction.model_validate(extractor(text, attempt))
        except (ValidationError, TypeError, ValueError) as exc:
            result.rejected_outputs += 1
            log.warning("doc_agent: rejected output for %s (attempt %d): %s", ref, attempt, _one_line(exc))
    return None


def _one_line(exc: Exception) -> str:
    if isinstance(exc, ValidationError):
        return "; ".join(f"{'.'.join(map(str, e['loc'])) or 'output'}: {e['msg']}" for e in exc.errors())
    return f"{type(exc).__name__}: {exc}"


def _process(att: Attachment, suffix: str, store: EvidenceStore, extractor: Extractor, result: AgentResult) -> None:
    ref = att.ref
    try:
        text = read_text(Path(att.path))
    except (Unreadable, OSError) as exc:
        store.add_error(ErrorState.LOW_QUALITY, AGENT, f"estimate {ref} unusable: {exc}", ref)
        result.failed = True
        return

    ext = _extract_validated(text, extractor, ref, result)
    if ext is None:
        store.add_error(ErrorState.EXTRACTION_FAILED, AGENT,
                        f"estimate {ref}: output still invalid after one regeneration", ref)
        result.failed = True
        return

    def add(name: str, field: str, text_: str, confidence: float, **attributes) -> None:
        label = ext.labels.get(field, field)
        ev = Evidence(
            evidence_id=f"ev-pdf-estimate-{name}{suffix}",
            source_type=SourceType.PDF,
            source_ref=f"{ref}#{label}",
            claim=text_,
            confidence=confidence,
            attributes={**attributes, "reference": ext.reference},
        )
        result.evidences.append(store.add(ev))

    if ext.amount_eur is not None:
        add("amount", "amount_eur", f"The repair estimate total is {ext.amount_eur:g} EUR.", 0.95,
            amount_eur=ext.amount_eur)
    else:
        store.add_error(ErrorState.EXTRACTION_FAILED, AGENT, f"estimate {ref}: no total amount found", ref)
    if ext.estimate_date is not None:
        add("date", "estimate_date", f"The repair estimate is dated {ext.estimate_date}.", 0.95,
            estimate_date=ext.estimate_date.isoformat())
    else:
        store.add_error(ErrorState.EXTRACTION_FAILED, AGENT, f"estimate {ref}: no estimate date found", ref)
    if ext.zone_text:
        zones = parse_zones(ext.zone_text)
        add("zone", "zone_text",
            f"The repair estimate covers: {ext.zone_text}" + (f" ({', '.join(zones)})." if zones else "."),
            0.9 if zones else 0.6, zones=zones, zone_text=ext.zone_text)
    if ext.amount_eur is None and ext.estimate_date is None:
        result.failed = True


def run(claim: Claim, store: EvidenceStore, extractor: Extractor = regex_extract) -> AgentResult:
    result = AgentResult(AGENT)
    docs = claim.attachments_of(AttachmentKind.DOCUMENT)
    for i, att in enumerate(docs, start=1):
        _process(att, "" if i == 1 else f"-{i}", store, extractor, result)
    return result
