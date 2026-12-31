"""Demo text complaint endpoints."""

import hashlib
import hmac
import logging
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from functools import lru_cache
from typing import Annotated, Literal
from uuid import UUID

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Body,
    Depends,
    Header,
    HTTPException,
    Request,
    Response,
)
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from resolveflow_api import conversation_memory as memory
from resolveflow_api.agents import caller, events
from resolveflow_api.agents.caller import PROCESS_KEY
from resolveflow_api.agents.claims import is_recall
from resolveflow_api.agents.contracts import AgentRole, Finding
from resolveflow_api.agents.dialog import Dialog, DialogReply, DialogState
from resolveflow_api.agents.intake import IntakeProposal, customer_orders, propose_intake
from resolveflow_api.agents.llm import ModelError
from resolveflow_api.agents.loop import AgentTrace
from resolveflow_api.config import get_settings
from resolveflow_api.db import engine
from resolveflow_api.domain.case_state import TERMINAL_STATES, CaseConflict, CaseState
from resolveflow_api.domain.complaint_contracts import (
    ComplaintView,
    ContinueComplaint,
    Intake,
    RequestHuman,
)
from resolveflow_api.domain.complaint_store import ComplaintInputError, ComplaintNotFound
from resolveflow_api.domain.complaints import ComplaintWorkflow
from resolveflow_api.models import Conversation
from resolveflow_api.voice.asr import AsrClient, AsrUnavailable, AudioRejected, Transcript, Voice
from resolveflow_api.voice.tts import (
    LIVE_RATE,
    ElevenLabsTts,
    FallbackTts,
    Speaker,
    TtsClient,
    TtsUnavailable,
    marked,
)
from resolveflow_api.workflow.agent_graph import AgentOutcome, AgentWorkflow
from resolveflow_api.workflow.runtime import build_agent_workflow

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/complaints", tags=["complaints"])
sessions = async_sessionmaker(engine, expire_on_commit=False)
REVIEW_REQUIRED = "case.agent_review_required"


@lru_cache
def _configured_agents() -> AgentWorkflow | None:
    return build_agent_workflow(get_settings(), sessions)


def agent_workflow() -> AgentWorkflow | None:
    """The agent workflow when AGENTS_PROVIDER is on, otherwise None."""
    return _configured_agents()


Agents = Annotated[AgentWorkflow | None, Depends(agent_workflow)]


MAX_AUDIO_BYTES = 12 * 1024 * 1024


def asr_client() -> AsrClient | None:
    """The speech recognition service when ASR_URL is set, otherwise None."""
    url = get_settings().asr_url
    return AsrClient(url) if url else None


Asr = Annotated[AsrClient | None, Depends(asr_client)]


class HeardSpeech(BaseModel):
    text: str
    language: str
    arabic: str
    english: str
    seconds: float
    alternatives: list[str]
    voice: Voice | None

    @classmethod
    def of(cls, transcript: Transcript) -> "HeardSpeech":
        return cls(
            text=transcript.text,
            language=transcript.language,
            arabic=transcript.arabic,
            english=transcript.english,
            seconds=transcript.seconds,
            alternatives=transcript.alternatives,
            voice=transcript.voice,
        )


class VoiceIntake(BaseModel):
    heard: HeardSpeech
    proposal: IntakeProposal


class IntakeText(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]


class AgentReview(BaseModel):
    """Internal agent findings for one case. Development only until staff access exists."""

    enabled: bool
    complete: bool
    case_state: str | None = None
    rounds: list[list[AgentRole]] = []
    findings: list[Finding] = []
    traces: list[AgentTrace] = []
    failures: dict[AgentRole, str] = {}
    escalation_reason: str | None = None
    handoff_fallback: str | None = None

    @classmethod
    def of(cls, outcome: AgentOutcome) -> "AgentReview":
        return cls(
            enabled=True,
            complete=outcome.complete,
            case_state=outcome.case_state.value,
            rounds=[list(roles) for roles in outcome.rounds],
            findings=list(outcome.findings),
            traces=list(outcome.traces),
            failures=outcome.failures,
            escalation_reason=outcome.escalation_reason,
            handoff_fallback=outcome.handoff_fallback,
        )


async def review_in_background(workflow: AgentWorkflow, case_id: UUID) -> None:
    """Run after the response is sent. A failure leaves the case as A3 decided it."""
    try:
        await workflow.review(case_id)
        async with workflow.sessions.begin() as session:
            await session.execute(
                update(Conversation)
                .where(Conversation.pending_review == case_id)
                .values(pending_review=None)
            )
    except Exception as error:  # noqa: BLE001 - the customer response was already sent
        logger.error("Agent review failed for case %s: %s", case_id, type(error).__name__)


async def complaint_session() -> AsyncIterator[AsyncSession]:
    if get_settings().app_env not in {"development", "test"}:
        raise HTTPException(status_code=404, detail="Not found.")
    async with sessions() as session:
        yield session


def complaint_clock() -> datetime:
    return datetime.now(UTC)


Session = Annotated[AsyncSession, Depends(complaint_session)]
Clock = Annotated[datetime, Depends(complaint_clock)]
CustomerRef = Annotated[str, Header(alias="X-Demo-Customer-Ref", min_length=1, max_length=40)]


def complaint_error(error: ComplaintNotFound | ComplaintInputError | CaseConflict) -> HTTPException:
    if isinstance(error, ComplaintNotFound):
        return HTTPException(status_code=404, detail=str(error))
    if isinstance(error, ComplaintInputError):
        return HTTPException(status_code=422, detail=str(error))
    return HTTPException(status_code=409, detail=str(error))


@router.post("", status_code=201)
async def submit_complaint(
    intake: Intake,
    response: Response,
    background: BackgroundTasks,
    customer_ref: CustomerRef,
    session: Session,
    now: Clock,
    agents: Agents,
) -> ComplaintView:
    try:
        async with session.begin():
            workflow = ComplaintWorkflow(session, now)
            result = await workflow.submit(customer_ref, intake)
            if agents is not None and not result.duplicate and result.state not in TERMINAL_STATES:
                case = await workflow.store.get_case(result.case_id, customer_ref, lock=True)
                await workflow.store.append(case, REVIEW_REQUIRED, {})
    except (ComplaintNotFound, ComplaintInputError, CaseConflict) as error:
        raise complaint_error(error) from error
    if result.duplicate:
        response.status_code = 200
    elif agents is not None:
        background.add_task(review_in_background, agents, result.case_id)
    return result


@router.get("/{case_id}")
async def get_complaint(
    case_id: UUID,
    customer_ref: CustomerRef,
    session: Session,
    now: Clock,
) -> ComplaintView:
    try:
        async with session.begin():
            return await ComplaintWorkflow(session, now).get(case_id, customer_ref)
    except ComplaintNotFound as error:
        raise complaint_error(error) from error


@router.post("/{case_id}/continue")
async def continue_complaint(
    case_id: UUID,
    command: Annotated[ContinueComplaint, Body(discriminator="kind")],
    customer_ref: CustomerRef,
    session: Session,
    now: Clock,
) -> ComplaintView:
    try:
        async with session.begin():
            workflow = ComplaintWorkflow(session, now)
            if not isinstance(command, RequestHuman):
                # Serialize this check with the review's reconciliation and the remedy.
                case = await workflow.store.get_case(case_id, customer_ref, lock=True)
                if (
                    CaseState(case.state) not in TERMINAL_STATES
                    and await workflow.store.latest(case, REVIEW_REQUIRED) is not None
                    and await workflow.store.latest(case, events.RECONCILED) is None
                ):
                    raise CaseConflict("Agent review is pending. Retry after review completes.")
            return await workflow.continue_case(case_id, customer_ref, command)
    except (ComplaintNotFound, CaseConflict) as error:
        raise complaint_error(error) from error


@router.get("/{case_id}/agents")
async def get_agent_review(
    case_id: UUID,
    customer_ref: CustomerRef,
    session: Session,
    now: Clock,
    agents: Agents,
) -> AgentReview:
    """What the agents found. Internal data: this route only exists in development and test."""
    try:
        async with session.begin():
            await ComplaintWorkflow(session, now).get(case_id, customer_ref)  # ownership check
    except ComplaintNotFound as error:
        raise complaint_error(error) from error
    if agents is None:
        return AgentReview(enabled=False, complete=False)
    return AgentReview.of(await agents.outcome(case_id))


@router.post("/{case_id}/agents/review")
async def run_agent_review(
    case_id: UUID,
    customer_ref: CustomerRef,
    session: Session,
    now: Clock,
    agents: Agents,
) -> AgentReview:
    """Run, or resume, the agent review now and wait for it. Safe to call again."""
    if agents is None:
        raise HTTPException(status_code=503, detail="Agents are switched off.")
    try:
        async with session.begin():
            await ComplaintWorkflow(session, now).get(case_id, customer_ref)  # ownership check
    except ComplaintNotFound as error:
        raise complaint_error(error) from error
    return AgentReview.of(await agents.review(case_id))


@router.post("/intake")
async def propose_complaint(
    body: IntakeText,
    customer_ref: CustomerRef,
    session: Session,
    agents: Agents,
) -> IntakeProposal:
    """Turn the customer's own words into proposed fields. It opens no case and changes nothing.

    The customer confirms the read-back, then the client submits the fields to POST /complaints.
    """
    if agents is None:
        raise HTTPException(status_code=503, detail="Agents are switched off.")
    try:
        return await propose_intake(session, customer_ref, body.text, agents.llm)
    except ModelError as error:
        # The message holds only the error kind and HTTP status, never customer text or keys.
        logger.warning("Intake model call failed: %s: %s", type(error).__name__, error)
        raise HTTPException(status_code=502, detail="The assistant could not read this.") from error


@router.post("/intake/voice")
async def propose_complaint_from_speech(
    request: Request,
    customer_ref: CustomerRef,
    session: Session,
    agents: Agents,
    asr: Asr,
) -> VoiceIntake:
    """Like POST /complaints/intake, from a WAV recording. Opens no case and stores no audio.

    Both readings of the audio (as Arabic and as English) go to the Intake agent, because mixed
    Egyptian Arabic and English comes out of speech recognition in one script.
    """
    if agents is None or asr is None:
        raise HTTPException(status_code=503, detail="The voice channel is switched off.")
    wav = await request.body()
    if not wav or len(wav) > MAX_AUDIO_BYTES:
        raise HTTPException(status_code=413, detail="Send a WAV recording of at most 60 seconds.")
    try:
        transcript = await asr.transcribe(wav)
    except AudioRejected as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except AsrUnavailable as error:
        raise HTTPException(status_code=502, detail="Speech recognition is unavailable.") from error
    if not transcript.best:
        raise HTTPException(status_code=422, detail="No speech was heard. Please try again.")
    try:
        proposal = await propose_intake(
            session,
            customer_ref,
            transcript.text,
            agents.llm,
            speech_alternatives=transcript.alternatives,
        )
    except ModelError as error:
        # The message holds only the error kind and HTTP status, never customer text or keys.
        logger.warning("Intake model call failed: %s: %s", type(error).__name__, error)
        raise HTTPException(status_code=502, detail="The assistant could not read this.") from error
    return VoiceIntake(heard=HeardSpeech.of(transcript), proposal=proposal)


OWNER_ANSWER = "(answered a question about the order)"


class DialogTurn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    first_id: UUID | None = None
    state: DialogState = DialogState()
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]
    # Other readings of the same audio, from POST /complaints/speech. Customer data, like text.
    alternatives: Annotated[
        list[Annotated[str, StringConstraints(max_length=1000)]], Field(max_length=2)
    ] = []
    voice: Voice | None = None  # how this turn sounded, from POST /complaints/speech


@router.post("/conversation")
async def converse(
    body: DialogTurn,
    background: BackgroundTasks,
    customer_ref: CustomerRef,
    session: Session,
    now: Clock,
    agents: Agents,
) -> DialogReply:
    """One customer turn of a complaint conversation: describe, confirm, choose, confirm, done.

    The reply says what to tell the customer and carries the state for the next turn. Opening the
    case and every remedy go through the same checks as POST /complaints and /continue.
    """
    if body.state.stage in ("identify", "verify"):
        raise HTTPException(status_code=422, detail="Calls go through /calls/turn.")
    return await dialog_turn(body, background, session, now, agents, customer_ref)


async def dialog_turn(
    body: DialogTurn,
    background: BackgroundTasks,
    session: AsyncSession,
    now: datetime,
    agents: AgentWorkflow | None,
    customer_ref: str,
    signing_key: bytes = PROCESS_KEY,
    account: str | None = None,
    stay: dict[str, str] | None = None,
) -> DialogReply:
    """One turn for a known customer, or for an unidentified caller (customer_ref "")."""
    if agents is None and stay is not None:
        raise HTTPException(status_code=503, detail="Agents are switched off.")
    scope = "call:" + (account or "") if stay is not None else "text:" + customer_ref
    digest = hashlib.sha256(
        body.model_dump_json(exclude={"state", "first_id"}).encode()
        + (body.state.caller or "").encode()
    ).hexdigest()
    prepared: DialogReply | None = None
    try:
        # A follow-up intake proposal cannot open a case. Read its inputs and release
        # the connection before inference, then compare the revision under lock.
        if agents and stay is None and body.state.conversation_id and not is_recall(body.text):
            preview = Dialog(session, now, agents.talk, customer_ref)
            async with session.begin():
                snapshot = await session.scalar(
                    select(Conversation).where(
                        Conversation.id == body.state.conversation_id,
                        Conversation.scope == scope,
                        Conversation.revision == body.state.revision,
                        Conversation.expires > now,
                    )
                )
                if snapshot:
                    prior = memory.restore(snapshot)
                    session.expunge(snapshot)
                    if prior.stage == "intake" and not prior.case_id:
                        preview.known_orders = await customer_orders(session, customer_ref)
            if preview.known_orders is not None:
                prepared = await preview.turn(
                    prior, body.text, body.alternatives or None, body.voice
                )
        async with session.begin():
            cid = body.state.conversation_id
            if cid is None:
                if stay is not None or body.state != DialogState():
                    raise HTTPException(403, "Start a new conversation.")
                cid = await memory.create(
                    session, scope, now, DialogReply(state=DialogState(), say=""), body.first_id
                )
            row = await memory.lock(session, cid, scope, now)
            if row is None and stay is not None and account:
                unbound = await memory.lock(session, cid, "call:", now)
                if unbound and unbound.revision == 0:
                    row = unbound
                    row.scope = scope
            if row is None:
                raise HTTPException(404, "Conversation unavailable.")
            if row.revision != body.state.revision:
                if row.revision == body.state.revision + 1 and row.digest == digest:
                    cached = memory.replay(row)
                    if (
                        stay
                        and cached.state.caller
                        and not caller.verify(cached.state.caller, signing_key)
                    ):
                        raise HTTPException(403, "Please identify yourself again.")
                    return cached
                raise HTTPException(409, "Conversation has advanced.")
            state = prior if prepared is not None else memory.restore(row)
            if stay is not None and state.caller:
                if not hmac.compare_digest(
                    (body.state.caller or "").encode(), state.caller.encode()
                ):
                    raise HTTPException(403, "Invalid caller.")
                # Rotated or revoked signing keys require a new identification.
                verified = caller.verify(state.caller, signing_key)
                if verified is None:
                    raise HTTPException(403, "Please identify yourself again.")
                customer_ref = verified
            if prepared is not None:
                reply = prepared
            elif agents is None:
                if state.stage != "intake" or state.case_id:
                    raise HTTPException(503, "Agents are switched off.")
                # Local claim capture only. No business lookup, approval or action.
                if state.claims.observe(body.text):
                    state.verified_order = None
                    state.fields = None
                ar = any("ء" <= ch <= "ي" for ch in body.text)
                say = state.claims.acknowledge(body.text, state.verified_order)
                if not is_recall(body.text) and not state.claims.needs_reference:
                    say = (
                        "سجلت كلامك. المساعد الآلي غير متاح حالياً."
                        if ar
                        else "I saved your message. Automated investigation is offline."
                    )
                reply = DialogReply(state=state, say=say)
            else:
                dialog = Dialog(session, now, agents.talk, customer_ref, signing_key, account)
                reply = await dialog.turn(state, body.text, body.alternatives or None, body.voice)
            if stay and reply.case and reply.case.state == CaseState.ESCALATED:
                reply.say += caller.addressed(stay[reply.state.language or "ar"], reply.state.form)
            # Answers to the owner questions are checked and forgotten, never stored.
            kept = OWNER_ANSWER if state.stage == "verify" else body.text
            memory.save(row, reply, kept, digest, now)
            if not state.case_id and reply.case and not reply.case.duplicate:
                row.pending_review = reply.case.case_id
    except (ComplaintNotFound, ComplaintInputError, CaseConflict) as error:
        raise complaint_error(error) from error
    except ModelError as error:
        logger.warning("Conversation model call failed: %s: %s", type(error).__name__, error)
        raise HTTPException(status_code=502, detail="The assistant could not read this.") from error
    opened = state.case_id is None and reply.case is not None and not reply.case.duplicate
    if opened and reply.case is not None and agents:
        background.add_task(review_in_background, agents, reply.case.case_id)
    return reply


class ConversationKey(BaseModel):
    conversation_id: UUID
    call: bool = False
    transcript: bool = False


@router.post("/conversation/resume")
async def resume(
    body: ConversationKey,
    session: Session,
    now: Clock,
    account: Annotated[str | None, Header(alias="X-Demo-Customer-Ref")] = None,
) -> DialogReply:
    scope = ("call:" if body.call else "text:") + (account or "")
    async with session.begin():
        row = await memory.lock(session, body.conversation_id, scope, now)
        if not row or (body.call and row.revision):
            raise HTTPException(404, "Conversation unavailable.")
        reply = memory.replay(row)
        if body.transcript:
            reply.transcript = row.messages
            reply.trimmed = row.revision * 2 > len(row.messages)
        if reply.case and not body.call:
            current = await ComplaintWorkflow(session, now).get(reply.case.case_id, account or "")
            if current.state_version != reply.case.state_version:
                reply.case = current
        return reply


@router.post("/conversation/forget", status_code=204)
async def forget(
    body: ConversationKey,
    session: Session,
    now: Clock,
    account: Annotated[str | None, Header(alias="X-Demo-Customer-Ref")] = None,
) -> None:
    scope = ("call:" if body.call else "text:") + (account or "")
    async with session.begin():
        row = await memory.lock(session, body.conversation_id, scope, now)
        if row:
            await session.delete(row)


@router.post("/speech")
async def hear_speech(request: Request, customer_ref: CustomerRef, asr: Asr) -> HeardSpeech:
    """What was said in a WAV recording, as text for POST /complaints/conversation. Not stored."""
    del customer_ref  # only callers with a customer session may use speech recognition
    if asr is None:
        raise HTTPException(status_code=503, detail="The voice channel is switched off.")
    wav = await request.body()
    if not wav or len(wav) > MAX_AUDIO_BYTES:
        raise HTTPException(status_code=413, detail="Send a WAV recording of at most 60 seconds.")
    try:
        transcript = await asr.transcribe(wav)
    except AudioRejected as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except AsrUnavailable as error:
        raise HTTPException(status_code=502, detail="Speech recognition is unavailable.") from error
    if not transcript.best:
        raise HTTPException(status_code=422, detail="No speech was heard. Please try again.")
    return HeardSpeech.of(transcript)


def tts_client() -> Speaker | None:
    """ElevenLabs when its key and voice are set, then the local TTS_URL service; else None."""
    settings = get_settings()
    speakers: list[Speaker] = []
    key = settings.elevenlabs_api_key.get_secret_value() if settings.elevenlabs_api_key else ""
    if key and settings.elevenlabs_voice_id:
        speakers.append(
            ElevenLabsTts(key, settings.elevenlabs_voice_id, model_id=settings.elevenlabs_tts_model)
        )
    if settings.tts_url:
        speakers.append(TtsClient(settings.tts_url))
    return FallbackTts(*speakers) if speakers else None


Tts = Annotated[Speaker | None, Depends(tts_client)]


@lru_cache
def live_tts() -> ElevenLabsTts | None:
    """The voice that can stream while it speaks: ElevenLabs, when its key and voice are set."""
    settings = get_settings()
    key = settings.elevenlabs_api_key.get_secret_value() if settings.elevenlabs_api_key else ""
    if not key or not settings.elevenlabs_voice_id:
        return None
    return ElevenLabsTts(key, settings.elevenlabs_voice_id, model_id=settings.elevenlabs_tts_model)


LiveTts = Annotated[ElevenLabsTts | None, Depends(live_tts)]


class SpeakText(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=600)]
    language: Literal["ar", "en"]
    voice: Voice | None = None  # how the listener is addressed: decides endings like "عندك"


@router.post("/speak", response_class=Response)
async def speak_reply(body: SpeakText, customer_ref: CustomerRef, tts: Tts) -> Response:
    """A conversation reply as audio (MP3 or WAV), for the customer to hear. Not stored."""
    del customer_ref  # only callers with a customer session may use speech synthesis
    if tts is None:
        raise HTTPException(status_code=503, detail="Spoken replies are switched off.")
    try:
        spoken = await tts.speak(marked(body.text, body.voice), body.language)
    except TtsUnavailable as error:
        logger.warning("Speech synthesis failed: %s", error)
        raise HTTPException(status_code=502, detail="Speech synthesis is unavailable.") from error
    return Response(
        spoken.audio, media_type=spoken.media_type, headers={"X-Tts-Provider": spoken.provider}
    )


@router.post("/speak/live", response_class=StreamingResponse)
async def speak_live(body: SpeakText, customer_ref: CustomerRef, tts: LiveTts) -> StreamingResponse:
    """The same reply as raw PCM sent while it is being made, so a call hears it sooner."""
    del customer_ref
    if tts is None:
        raise HTTPException(status_code=503, detail="Live speech is switched off.")
    pieces = tts.live(marked(body.text, body.voice), body.language)
    try:
        first = await anext(pieces)  # a failure before any sound is still a plain error
    except TtsUnavailable as error:
        logger.warning("Live speech failed: %s", error)
        raise HTTPException(status_code=502, detail="Speech synthesis is unavailable.") from error

    async def audio() -> AsyncIterator[bytes]:
        yield first
        try:
            async for piece in pieces:
                yield piece
        except TtsUnavailable as error:  # the caller has heard the start; the text is on screen
            logger.warning("Live speech stopped early: %s", error)

    return StreamingResponse(
        audio(), media_type="audio/pcm", headers={"X-Audio-Rate": str(LIVE_RATE)}
    )
