"""Case transition rules independent of persistence and HTTP."""

from enum import StrEnum


class CaseState(StrEnum):
    INTAKE = "INTAKE"
    INVESTIGATE = "INVESTIGATE"
    RECONCILE = "RECONCILE"
    PROPOSE = "PROPOSE"
    AWAITING_AGREEMENT = "AWAITING_AGREEMENT"
    EXECUTE = "EXECUTE"
    RESOLVED = "RESOLVED"
    ESCALATED = "ESCALATED"


class CaseConflict(ValueError):
    """The command is stale or does not apply to this case."""


_NEXT = {
    CaseState.INTAKE: {CaseState.INVESTIGATE},
    CaseState.INVESTIGATE: {CaseState.RECONCILE},
    CaseState.RECONCILE: {CaseState.INVESTIGATE, CaseState.PROPOSE},
    CaseState.PROPOSE: {CaseState.AWAITING_AGREEMENT, CaseState.RESOLVED},
    CaseState.AWAITING_AGREEMENT: {CaseState.EXECUTE},
    CaseState.EXECUTE: {CaseState.RESOLVED},
    CaseState.RESOLVED: set(),
    CaseState.ESCALATED: set(),
}

TERMINAL_STATES = frozenset({CaseState.RESOLVED, CaseState.ESCALATED})


def next_version(
    current: CaseState, target: CaseState, *, actual_version: int, expected_version: int
) -> int:
    if actual_version != expected_version:
        raise CaseConflict("The case version changed.")
    if target in _NEXT[current] or (
        target == CaseState.ESCALATED and current not in TERMINAL_STATES
    ):
        return actual_version + 1
    raise CaseConflict(f"Invalid case transition: {current} -> {target}.")
