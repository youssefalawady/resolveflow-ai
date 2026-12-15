"""Versioned agent findings and the authoritative A3 contracts."""

from enum import StrEnum
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from resolveflow_api.domain.complaint_contracts import Offer, Proposal
from resolveflow_api.policies.evaluator import Decision, Remedy

__all__ = ["AgentRole", "Decision", "Finding", "FindingDraft", "Offer", "Proposal"]


class AgentRole(StrEnum):
    INTAKE = "intake"
    COORDINATOR = "coordinator"
    ORDER_INVESTIGATOR = "order_investigator"
    WAREHOUSE = "warehouse"
    FINANCE = "finance"
    POLICY_CHECKER = "policy_checker"
    ESCALATION = "escalation"


FindingText = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)
]


class FindingDraft(BaseModel):
    """Model output. All claims and suggestions are advisory."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    summary: FindingText
    missing_evidence: Annotated[tuple[FindingText, ...], Field(max_length=12)]
    conflicts: Annotated[tuple[FindingText, ...], Field(max_length=12)]
    recommended_remedy: Remedy | None


class Finding(BaseModel):
    """A finding stamped by the coordinator with its known provenance."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: Literal[1] = 1
    finding_id: UUID
    case_id: UUID
    role: AgentRole
    evidence_ids: tuple[UUID, ...]
    draft: FindingDraft
