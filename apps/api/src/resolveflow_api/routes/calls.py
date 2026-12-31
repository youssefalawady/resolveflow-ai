"""Web calls: the assistant answers, finds out who is calling, then handles the complaint.

POST /calls/start answers the call with a greeting. POST /calls/turn takes each thing the caller
says. Until the caller's name and order number match an order, the call has no customer; after
that every turn runs as the order's customer, through the same conversation and checks as
POST /complaints/conversation. Speech goes through /complaints/speech and /complaints/speak.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from functools import partial
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, BackgroundTasks, Depends, Header, HTTPException
from pydantic import BaseModel, ConfigDict, StringConstraints
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from resolveflow_api import conversation_memory as memory
from resolveflow_api.agents import caller
from resolveflow_api.agents.dialog import Dialog, DialogReply, DialogState
from resolveflow_api.config import get_settings
from resolveflow_api.domain.case_state import TERMINAL_STATES, CaseState
from resolveflow_api.domain.complaint_store import ComplaintNotFound, ComplaintStore
from resolveflow_api.models import Case, Customer
from resolveflow_api.routes.complaints import (
    Agents,
    Asr,
    Clock,
    DialogTurn,
    LiveTts,
    complaint_session,
    dialog_turn,
)

# The line stays open for staff, who may answer on it. Nobody may be free, so it promises nothing.
STAY = {
    "ar": " لو تحب، خليك معايا على الخط، وأول ما موظف يستلم هيكلمك هنا.",
    "en": " You can stay on the line, and a person will talk to you here once they pick it up.",
}

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/calls", tags=["calls"])

Session = Annotated[AsyncSession, Depends(complaint_session)]

HandoffLanguage = Literal["ar", "en"]


class CallHandoff(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ticket: Annotated[str, StringConstraints(max_length=120)]
    caller: Annotated[str, StringConstraints(max_length=120)] | None = None
    case_id: UUID | None = None
    language: HandoffLanguage


class HandoffReceipt(BaseModel):
    case_id: UUID
    caller: str


def call_key() -> bytes:
    configured = get_settings().call_signing_key
    return caller.signing_key(configured.get_secret_value() if configured else None)


async def get_ready(jobs: list[Callable[[], Awaitable[None]]]) -> None:
    results = await asyncio.gather(*(job() for job in jobs), return_exceptions=True)
    for result in results:
        if isinstance(result, BaseException):
            logger.warning("Getting ready for a call failed: %s", type(result).__name__)


@router.post("/start")
async def start_call(
    session: Session,
    now: Clock,
    background: BackgroundTasks,
    agents: Agents,
    tts: LiveTts,
    asr: Asr,
    language: HandoffLanguage = "ar",
) -> DialogReply:
    """Answer a call: greet the caller and ask who they are.

    The language is only for this greeting; after it the assistant follows the caller's own.
    """
    # While the greeting plays, everything the first answer needs gets ready, at the same time.
    ready: list[Callable[[], Awaitable[None]]] = []
    if agents is not None and get_settings().agents_provider != "off":
        ready.append(partial(Dialog.warm_up, agents.llm))
    if tts is not None:
        ready.append(tts.connect)
    if asr is not None:
        ready.append(asr.wake)
    background.add_task(get_ready, ready)
    reply = DialogReply(
        state=DialogState(stage="identify"),
        say=caller.TEXT[language]["greeting"],
        handoff_ticket=caller.sign(f"CALL-{uuid4().hex}", call_key() + b":handoff"),
    )
    async with session.begin():
        await memory.expire(session, now)
        await memory.create(session, "call:", now, reply)
    return reply


@router.post("/recognition-handoff")
async def recognition_handoff(body: CallHandoff, session: Session, now: Clock) -> HandoffReceipt:
    """Queue a speech failure without interpreting it as a customer command."""
    key = call_key()
    ref = caller.verify(body.ticket, key + b":handoff")
    verified = caller.verify(body.caller, key)
    if ref is None or not ref.startswith("CALL-") or (body.caller and not verified):
        raise HTTPException(status_code=403, detail="Invalid call credentials.")
    ticket_id = UUID(hex=ref.removeprefix("CALL-"))
    store = ComplaintStore(session, now, uuid4())
    async with session.begin():
        if body.case_id is not None:
            if verified is None:
                raise HTTPException(status_code=403, detail="Identify the caller first.")
            try:
                case = await store.get_case(body.case_id, verified, lock=True)
            except ComplaintNotFound as error:
                raise HTTPException(status_code=404, detail="Complaint not found.") from error
            if case.state == CaseState.RESOLVED:
                raise HTTPException(status_code=409, detail="This complaint is resolved.")
        else:
            # A caller who could not identify themselves gets a separate, unlinked support case.
            if verified is None:
                await session.execute(
                    insert(Customer)
                    .values(external_ref=ref, name="Unidentified caller", language=body.language)
                    .on_conflict_do_nothing(index_elements=[Customer.external_ref])
                )
            owner = await session.scalar(
                select(Customer.id).where(Customer.external_ref == (verified or ref))
            )
            if owner is None:
                raise HTTPException(status_code=404, detail="Caller not found.")
            await session.execute(
                insert(Case)
                .values(
                    id=ticket_id,
                    case_number=f"CALL-{ticket_id.hex}",
                    customer_id=owner,
                    language=body.language,
                )
                .on_conflict_do_nothing(index_elements=[Case.id])
            )
            try:
                case = await store.get_case(ticket_id, verified or ref, lock=True)
            except ComplaintNotFound as error:
                raise HTTPException(status_code=404, detail="Call ticket not found.") from error
        if CaseState(case.state) not in TERMINAL_STATES:
            await store.escalate(case, "RECOGNITION_FAILED_TWICE")
        return HandoffReceipt(case_id=case.id, caller=caller.sign(verified or ref, key))


@router.post("/turn")
async def call_turn(
    body: DialogTurn,
    background: BackgroundTasks,
    session: Session,
    now: Clock,
    agents: Agents,
    account: Annotated[
        str | None, Header(alias="X-Demo-Customer-Ref", min_length=1, max_length=40)
    ] = None,
) -> DialogReply:
    """One thing the caller said, and the reply to speak back.

    A call from the store page sends the account it was made from; a phone call has none.
    """
    if body.state.conversation_id is None:
        raise HTTPException(403, "Start a call first.")
    return await dialog_turn(body, background, session, now, agents, "", call_key(), account, STAY)
