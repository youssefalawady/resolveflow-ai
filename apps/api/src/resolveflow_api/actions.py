"""Durable action ledger and idempotent departmental action executor."""

from __future__ import annotations

import hashlib
import json
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from resolveflow_api.failures import NO_FAILURES, FailureInjector, FailureMode
from resolveflow_api.models import Action, ActionAttempt, Case, CaseEvent

JsonObject = dict[str, Any]
Effect = Callable[[], Awaitable[JsonObject]]
Reconcile = Callable[[], Awaitable[JsonObject | None]]

ACTION_PLANNED = "PLANNED"
ACTION_IN_PROGRESS = "IN_PROGRESS"
ACTION_SUCCEEDED = "SUCCEEDED"
ACTION_FAILED_KNOWN = "FAILED_KNOWN"
ACTION_OUTCOME_UNKNOWN = "OUTCOME_UNKNOWN"

ATTEMPT_STARTED = "STARTED"
ATTEMPT_SUCCEEDED = "SUCCEEDED"
ATTEMPT_FAILED_TRANSIENT = "FAILED_TRANSIENT"
ATTEMPT_FAILED_FINAL = "FAILED_FINAL"
ATTEMPT_OUTCOME_UNKNOWN = "OUTCOME_UNKNOWN"

ALLOWED_TRANSITIONS: dict[str, frozenset[str]] = {
    ACTION_PLANNED: frozenset({ACTION_IN_PROGRESS, ACTION_FAILED_KNOWN}),
    ACTION_IN_PROGRESS: frozenset(
        {
            ACTION_PLANNED,
            ACTION_SUCCEEDED,
            ACTION_FAILED_KNOWN,
            ACTION_OUTCOME_UNKNOWN,
        }
    ),
    ACTION_OUTCOME_UNKNOWN: frozenset({ACTION_PLANNED, ACTION_SUCCEEDED, ACTION_FAILED_KNOWN}),
    ACTION_SUCCEEDED: frozenset(),
    ACTION_FAILED_KNOWN: frozenset(),
    "COMPENSATION_REQUIRED": frozenset({"COMPENSATED"}),
    "COMPENSATED": frozenset(),
}


class ActionError(RuntimeError):
    """Base error for action-ledger validation."""


class InvalidActionTransitionError(ActionError):
    """Raised when code attempts a forbidden action state transition."""


class IdempotencyConflictError(ActionError):
    """Raised when one key is reused for a different intended effect."""


class ActionInProgressError(ActionError):
    """Raised when another worker already owns the action attempt."""


class OperationRejectedError(ActionError):
    """A deterministic departmental rejection with a stable reason code."""

    def __init__(self, code: str, detail: str) -> None:
        super().__init__(detail)
        self.code = code
        self.detail = detail


@dataclass(frozen=True)
class MutationAuthorization:
    """References to the deterministic decision and agreed proposal."""

    decision_id: str
    proposal_id: str

    def validate(self) -> None:
        if not self.decision_id.strip() or not self.proposal_id.strip():
            raise ValueError("decision_id and proposal_id are required for mutations.")


@dataclass(frozen=True)
class ActionOutcome:
    action_id: uuid.UUID
    action_type: str
    state: str
    attempt_count: int
    result: JsonObject | None
    error_code: str | None
    reused: bool


def validate_idempotency_key(idempotency_key: str) -> str:
    key = idempotency_key.strip()
    if not key:
        raise ValueError("idempotency_key must not be empty.")
    if len(key) > 200:
        raise ValueError("idempotency_key must contain at most 200 characters.")
    return key


def params_hash(params: JsonObject) -> str:
    payload = json.dumps(params, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


class ActionLedger:
    """Create, lock, and advance durable logical actions and their attempts."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_or_create(
        self,
        *,
        case_id: uuid.UUID,
        action_type: str,
        idempotency_key: str,
        params: JsonObject,
        authorization: MutationAuthorization,
        compensates_action_id: uuid.UUID | None = None,
    ) -> tuple[Action, bool]:
        key = validate_idempotency_key(idempotency_key)
        authorization.validate()
        digest = params_hash(params)
        new_id = uuid.uuid4()
        statement = (
            insert(Action)
            .values(
                id=new_id,
                case_id=case_id,
                action_type=action_type,
                idempotency_key=key,
                params=params,
                params_hash=digest,
                state=ACTION_PLANNED,
                attempt_count=0,
                decision_id=authorization.decision_id,
                proposal_id=authorization.proposal_id,
                compensates_action_id=compensates_action_id,
            )
            .on_conflict_do_nothing(index_elements=[Action.idempotency_key])
            .returning(Action.id)
        )
        created_id = (await self.session.execute(statement)).scalar_one_or_none()
        action = (
            await self.session.execute(
                select(Action)
                .where(Action.idempotency_key == key)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        ).scalar_one()
        self._assert_same_intent(
            action,
            case_id=case_id,
            action_type=action_type,
            digest=digest,
            authorization=authorization,
            compensates_action_id=compensates_action_id,
        )
        return action, created_id is not None

    @staticmethod
    def _assert_same_intent(
        action: Action,
        *,
        case_id: uuid.UUID,
        action_type: str,
        digest: str,
        authorization: MutationAuthorization,
        compensates_action_id: uuid.UUID | None,
    ) -> None:
        expected = (
            case_id,
            action_type,
            digest,
            authorization.decision_id,
            authorization.proposal_id,
            compensates_action_id,
        )
        actual = (
            action.case_id,
            action.action_type,
            action.params_hash,
            action.decision_id,
            action.proposal_id,
            action.compensates_action_id,
        )
        if actual != expected:
            raise IdempotencyConflictError(
                "The idempotency key is already bound to a different action intent."
            )

    async def lock_case(self, case_id: uuid.UUID) -> None:
        """Serialise event numbering per case.

        ``FOR NO KEY UPDATE`` is taken before anything references the case, and does not
        conflict with the key-share locks that foreign keys take.
        """
        await self.session.execute(
            select(Case.id).where(Case.id == case_id).with_for_update(key_share=True)
        )

    async def record_event(self, action: Action) -> None:
        """Append the action's new state to its case history. Requires ``lock_case``."""
        last = await self.session.scalar(
            select(func.coalesce(func.max(CaseEvent.sequence), 0)).where(
                CaseEvent.case_id == action.case_id
            )
        )
        self.session.add(
            CaseEvent(
                case_id=action.case_id,
                sequence=(last or 0) + 1,
                event_type=f"action.{action.state.lower()}",
                actor_type="system",
                actor_id="action-executor",
                correlation_id=str(action.id),
                payload={
                    "action_id": str(action.id),
                    "action_type": action.action_type,
                    "state": action.state,
                    "attempt_no": action.attempt_count,
                    "error_code": action.error_code,
                },
            )
        )
        await self.session.flush()

    async def start_attempt(self, action: Action) -> ActionAttempt:
        if action.state == ACTION_IN_PROGRESS:
            raise ActionInProgressError("The action already has an in-progress attempt.")
        self.transition(action, ACTION_IN_PROGRESS)
        action.attempt_count += 1
        attempt = ActionAttempt(
            action_id=action.id,
            attempt_no=action.attempt_count,
            status=ATTEMPT_STARTED,
        )
        self.session.add(attempt)
        await self.session.flush()
        return attempt

    def finish_attempt(
        self,
        action: Action,
        attempt: ActionAttempt,
        *,
        attempt_status: str,
        action_state: str,
        result: JsonObject | None = None,
        error_code: str | None = None,
        error_detail: str | None = None,
    ) -> None:
        if attempt.status != ATTEMPT_STARTED:
            raise ActionError("An action attempt can only be finished once.")
        attempt.status = attempt_status
        attempt.error_code = error_code
        attempt.error_detail = error_detail
        attempt.finished_at = datetime.now(UTC)
        self.transition(action, action_state)
        action.result = result
        action.error_code = error_code

    @staticmethod
    def transition(action: Action, target: str) -> None:
        allowed = ALLOWED_TRANSITIONS.get(action.state, frozenset())
        if target not in allowed:
            raise InvalidActionTransitionError(
                f"Action cannot transition from {action.state} to {target}."
            )
        action.state = target

    @staticmethod
    def outcome(action: Action, *, reused: bool) -> ActionOutcome:
        result = dict(action.result) if action.result is not None else None
        return ActionOutcome(
            action_id=action.id,
            action_type=action.action_type,
            state=action.state,
            attempt_count=action.attempt_count,
            result=result,
            error_code=action.error_code,
            reused=reused,
        )


async def get_action_status(session: AsyncSession, idempotency_key: str) -> ActionOutcome | None:
    """Read-only lookup, so a caller can check an action before retrying it."""
    key = validate_idempotency_key(idempotency_key)
    action = (
        await session.execute(
            select(Action)
            .where(Action.idempotency_key == key)
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    return ActionLedger.outcome(action, reused=True) if action else None


class ActionExecutor:
    """Execute one departmental effect while maintaining its durable ledger."""

    def __init__(
        self,
        session: AsyncSession,
        *,
        failures: FailureInjector = NO_FAILURES,
        max_attempts: int = 3,
    ) -> None:
        if max_attempts < 1:
            raise ValueError("max_attempts must be at least 1.")
        self.ledger = ActionLedger(session)
        self.failures = failures
        self.max_attempts = max_attempts

    async def execute(
        self,
        *,
        case_id: uuid.UUID,
        action_type: str,
        idempotency_key: str,
        params: JsonObject,
        authorization: MutationAuthorization,
        effect: Effect,
        reconcile: Reconcile,
        compensates_action_id: uuid.UUID | None = None,
    ) -> ActionOutcome:
        await self.ledger.lock_case(case_id)
        action, created = await self.ledger.get_or_create(
            case_id=case_id,
            action_type=action_type,
            idempotency_key=idempotency_key,
            params=params,
            authorization=authorization,
            compensates_action_id=compensates_action_id,
        )
        reused = not created

        if action.state == ACTION_OUTCOME_UNKNOWN:
            reconciled = await reconcile()
            if reconciled is not None:
                self.ledger.transition(action, ACTION_SUCCEEDED)
                action.result = reconciled
                action.error_code = None
                await self.ledger.record_event(action)
                return self.ledger.outcome(action, reused=True)
            self.ledger.transition(action, ACTION_PLANNED)

        if action.state in {ACTION_SUCCEEDED, ACTION_FAILED_KNOWN}:
            return self.ledger.outcome(action, reused=reused)
        if action.state == ACTION_IN_PROGRESS:
            raise ActionInProgressError("The action is currently owned by another worker.")
        if action.attempt_count >= self.max_attempts:
            self.ledger.transition(action, ACTION_FAILED_KNOWN)
            action.error_code = "RETRY_BUDGET_EXHAUSTED"
            await self.ledger.record_event(action)
            return self.ledger.outcome(action, reused=reused)

        attempt = await self.ledger.start_attempt(action)
        mode = self.failures.consume(action_type)
        if mode == FailureMode.TIMEOUT:
            self.ledger.finish_attempt(
                action,
                attempt,
                attempt_status=ATTEMPT_FAILED_TRANSIENT,
                action_state=ACTION_PLANNED,
                error_code="INJECTED_TIMEOUT",
                error_detail="Injected timeout before the business effect.",
            )
            await self.ledger.record_event(action)
            return self.ledger.outcome(action, reused=reused)
        if mode == FailureMode.KNOWN_FAILURE:
            self.ledger.finish_attempt(
                action,
                attempt,
                attempt_status=ATTEMPT_FAILED_FINAL,
                action_state=ACTION_FAILED_KNOWN,
                error_code="INJECTED_KNOWN_FAILURE",
                error_detail="Injected known failure before the business effect.",
            )
            await self.ledger.record_event(action)
            return self.ledger.outcome(action, reused=reused)

        try:
            result = await effect()
        except OperationRejectedError as error:
            self.ledger.finish_attempt(
                action,
                attempt,
                attempt_status=ATTEMPT_FAILED_FINAL,
                action_state=ACTION_FAILED_KNOWN,
                error_code=error.code,
                error_detail=error.detail,
            )
        else:
            if mode == FailureMode.UNCERTAIN_OUTCOME:
                self.ledger.finish_attempt(
                    action,
                    attempt,
                    attempt_status=ATTEMPT_OUTCOME_UNKNOWN,
                    action_state=ACTION_OUTCOME_UNKNOWN,
                    error_code="INJECTED_UNCERTAIN_OUTCOME",
                    error_detail="The business effect occurred but its response was lost.",
                )
            else:
                self.ledger.finish_attempt(
                    action,
                    attempt,
                    attempt_status=ATTEMPT_SUCCEEDED,
                    action_state=ACTION_SUCCEEDED,
                    result=result,
                )
        await self.ledger.record_event(action)
        return self.ledger.outcome(action, reused=reused)
