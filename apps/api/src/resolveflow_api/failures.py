"""Development/test-only failure injection for departmental operations.

The injector is deterministic and one-shot: each configured mode is consumed by
one matching operation.  Production configuration is rejected deliberately.
"""

from __future__ import annotations

from collections import defaultdict, deque
from collections.abc import Mapping, Sequence
from enum import StrEnum


class FailureMode(StrEnum):
    TIMEOUT = "timeout"
    KNOWN_FAILURE = "known_failure"
    UNCERTAIN_OUTCOME = "uncertain_outcome"


class FailureInjectionNotAllowedError(RuntimeError):
    """Raised when a non-empty failure plan is requested outside dev/test."""


class FailureInjector:
    """Return configured failures in order for each action type."""

    def __init__(
        self,
        app_env: str,
        plan: Mapping[str, Sequence[FailureMode]] | None = None,
    ) -> None:
        configured = plan or {}
        if configured and app_env not in {"development", "test"}:
            raise FailureInjectionNotAllowedError(
                "Failure injection is available only in development and test."
            )
        self._plan: dict[str, deque[FailureMode]] = defaultdict(deque)
        for operation, modes in configured.items():
            self._plan[operation].extend(modes)

    def consume(self, operation: str) -> FailureMode | None:
        """Consume the next mode for ``operation``, if one is configured."""
        modes = self._plan[operation]
        return modes.popleft() if modes else None


NO_FAILURES = FailureInjector("development")
