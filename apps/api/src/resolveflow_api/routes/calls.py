"""Web calls: the assistant answers, finds out who is calling, then handles the complaint.

POST /calls/start answers the call with a greeting. POST /calls/turn takes each thing the caller
says. Until the caller's name and order number match an order, the call has no customer; after
that every turn runs as the order's customer, through the same conversation and checks as
POST /complaints/conversation. Speech goes through /complaints/speech and /complaints/speak.
"""

from typing import Annotated, Literal

from fastapi import APIRouter, BackgroundTasks, Depends, Header, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from resolveflow_api import conversation_memory as memory
from resolveflow_api.agents import caller
from resolveflow_api.agents.dialog import DialogReply, DialogState
from resolveflow_api.config import get_settings
from resolveflow_api.routes.complaints import (
    Agents,
    Clock,
    DialogTurn,
    complaint_session,
    dialog_turn,
)

# The line stays open for staff, who may answer on it. Nobody may be free, so it promises nothing.
STAY = {
    "ar": " لو تحب، خليك معايا على الخط، وأول ما موظف يستلم هيكلمك هنا.",
    "en": " You can stay on the line, and a person will talk to you here once they pick it up.",
}

router = APIRouter(prefix="/calls", tags=["calls"])

Session = Annotated[AsyncSession, Depends(complaint_session)]


def call_key() -> bytes:
    configured = get_settings().call_signing_key
    return caller.signing_key(configured.get_secret_value() if configured else None)


@router.post("/start")
async def start_call(
    session: Session, now: Clock, language: Literal["ar", "en"] = "ar"
) -> DialogReply:
    """Answer a call: greet the caller and ask who they are.

    The language is only for this greeting; after it the assistant follows the caller's own.
    """
    reply = DialogReply(state=DialogState(stage="identify"), say=caller.TEXT[language]["greeting"])
    async with session.begin():
        await memory.expire(session, now)
        await memory.create(session, "call:", now, reply)
    return reply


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
