"""Transaction-scoped dialog storage. Lock one row before interpreting a turn."""

import json
import re
from datetime import datetime, timedelta
from uuid import UUID, uuid4

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from resolveflow_api.agents.dialog import DialogReply, DialogState
from resolveflow_api.config import get_settings
from resolveflow_api.models import Conversation, CustomerSession

# Extract, never rewrite, the most recent customer line for each kind of reference.
_REFERENCES = (
    re.compile(r"\bORD[- ]?\d+|(?:order|طلب|أوردر|اوردر).*\d", re.I),
    re.compile(r"my name|I am |I'm |اسمي|إسمي|أنا |انا ", re.I),
    re.compile(r"refund|replac|exchange|فلوس|استرد|بدل|استبد", re.I),
    re.compile(r"damaged|broken|missing|wrong item|مكسور|بايظ|ناقص|غلط", re.I),
)


def relevant(messages: list[str]) -> list[int]:
    indices = []
    for pattern in _REFERENCES:
        for i in reversed(range(len(messages))):
            if messages[i].startswith("customer: ") and pattern.search(messages[i]):
                indices.append(i)
                break
    return indices


def context(messages: list[str]) -> list[str]:
    """Keep whole lines, including opening details and the most recent exchanges."""
    settings = get_settings()
    budget = settings.conversation_chars
    limit = settings.conversation_context
    chosen: set[int] = set()
    for i in [
        len(messages) - 1,
        len(messages) - 2,
        *relevant(messages),
        0,
        1,
        2,
        *reversed(range(len(messages))),
    ]:
        if i < 0 or i >= len(messages) or i in chosen:
            continue
        size = len(messages[i])
        if size > 6000:
            continue
        if size <= budget:
            chosen.add(i)
            budget -= size
        if len(chosen) == limit:
            break
    return [messages[i] for i in sorted(chosen)]


async def expire(session: AsyncSession, now: datetime) -> None:
    await session.execute(delete(CustomerSession).where(CustomerSession.expires <= now))
    stale = (
        select(Conversation.id)
        .where(Conversation.expires <= now)
        .order_by(Conversation.expires)
        .limit(50)
        .with_for_update(skip_locked=True)
    )
    await session.execute(
        delete(Conversation)
        .where(Conversation.id.in_(stale))
        .execution_options(synchronize_session=False)
    )


def deadline(now: datetime) -> datetime:
    return now + timedelta(hours=get_settings().conversation_hours)


async def create(
    session: AsyncSession, scope: str, now: datetime, initial: DialogReply, key: UUID | None = None
) -> UUID:
    cid = key or uuid4()
    initial.state.conversation_id = cid
    await session.execute(
        insert(Conversation)
        .values(
            id=cid,
            scope=scope,
            revision=0,
            expires=deadline(now),
            messages=[f"agent: {initial.say}"] if initial.say else [],
            digest="",
            reply=initial.model_dump(mode="json"),
        )
        .on_conflict_do_nothing(index_elements=["id"])
    )
    return cid


async def lock(session: AsyncSession, cid: UUID, scope: str, now: datetime) -> Conversation | None:
    return await session.scalar(
        select(Conversation)
        .where(Conversation.id == cid, Conversation.scope == scope, Conversation.expires > now)
        .with_for_update()
    )


def replay(row: Conversation) -> DialogReply:
    return DialogReply.model_validate_json(json.dumps(row.reply))


def restore(row: Conversation) -> DialogState:
    state = DialogState.model_validate(row.reply["state"])
    state.history = context(row.messages)
    return state


def save(row: Conversation, reply: DialogReply, text: str, digest: str, now: datetime) -> None:
    limit = get_settings().conversation_messages
    lines = [*row.messages, f"customer: {text}", f"agent: {reply.say}"]
    if len(lines) > limit:
        keep = set(range(4)) | set(relevant(lines))
        for i in reversed(range(len(lines))):
            if len(keep) >= limit:
                break
            keep.add(i)
        lines = [lines[i] for i in sorted(keep)]
    row.messages = lines
    row.revision += 1
    row.digest = digest
    row.expires = deadline(now)
    reply.state.revision = row.revision
    reply.state.history = context(row.messages)
    row.reply = reply.model_dump(mode="json")
