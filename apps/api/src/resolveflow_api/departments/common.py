"""Shared validation helpers for departmental services."""

from __future__ import annotations

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from resolveflow_api.actions import OperationRejectedError
from resolveflow_api.models import Case


async def require_case(session: AsyncSession, case_id: uuid.UUID) -> Case:
    case = await session.get(Case, case_id)
    if case is None:
        raise OperationRejectedError("CASE_NOT_FOUND", "The case does not exist.")
    return case


async def require_case_order(
    session: AsyncSession,
    *,
    case_id: uuid.UUID,
    order_id: uuid.UUID,
) -> Case:
    case = await require_case(session, case_id)
    if case.order_id != order_id:
        raise OperationRejectedError(
            "CASE_ORDER_MISMATCH",
            "The requested order is not the order linked to this case.",
        )
    return case


def require_positive(value: int, field: str) -> None:
    if value <= 0:
        raise ValueError(f"{field} must be positive.")
