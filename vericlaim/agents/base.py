"""What every specialist agent returns, besides the evidence it writes to the store."""

from __future__ import annotations

from dataclasses import dataclass, field

from vericlaim.schemas import Evidence


@dataclass
class AgentResult:
    agent: str
    evidences: list[Evidence] = field(default_factory=list)
    rejected_outputs: int = 0  # outputs that failed validation (each one is logged)
    regenerations: int = 0  # retries after a rejected output (at most one per input)
    failed: bool = False  # the agent produced nothing usable for an input it had
