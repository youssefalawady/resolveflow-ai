"""Web calls: the assistant answers, finds out who is calling, then handles the complaint.

POST /calls/start answers the call with a greeting. POST /calls/turn takes each thing the caller
says. Until the caller's name and order number match an order, the call has no customer; after
that every turn runs as the order's customer, through the same conversation and checks as
POST /complaints/conversation. Speech goes through /complaints/speech and /complaints/speak.
"""

from typing import Annotated, Literal

from fastapi import APIRouter, BackgroundTasks, Depends, Header, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from resolveflow_api.agents import caller
from resolveflow_api.agents.dialog import Dialog, DialogReply, DialogState
from resolveflow_api.config import get_settings
from resolveflow_api.domain.case_state import CaseState
from resolveflow_api.routes.complaints import (
    Agents,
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

router = APIRouter(prefix="/calls", tags=["calls"])

Session = Annotated[AsyncSession, Depends(complaint_session)]


def call_key() -> bytes:
    configured = get_settings().call_signing_key
    return caller.signing_key(configured.get_secret_value() if configured else None)


@router.post("/start")
async def start_call(
    session: Session,
    background: BackgroundTasks,
    agents: Agents,
    tts: LiveTts,
    language: Literal["ar", "en"] = "ar",
) -> DialogReply:
    """Answer a call: greet the caller and ask who they are.

    The language is only for this greeting; after it the assistant follows the caller's own.
    """
    if agents is not None and get_settings().agents_provider != "off":
        background.add_task(Dialog.warm_up, agents.llm)
    if tts is not None:
        background.add_task(tts.connect)
    del session  # calls exist only where the complaint routes do (development and test)
    return DialogReply(state=DialogState(stage="identify"), say=caller.TEXT[language]["greeting"])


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
    key = call_key()
    if body.state.stage == "identify":
        return await dialog_turn(body, background, session, now, agents, "", key, account)
    customer_ref = caller.verify(body.state.caller, key)
    if customer_ref is None:
        raise HTTPException(status_code=403, detail="This call has not identified a customer.")
    reply = await dialog_turn(body, background, session, now, agents, customer_ref, key)
    if reply.case is not None and reply.case.state == CaseState.ESCALATED:
        reply.say += STAY[reply.state.language or "ar"]
    return reply
