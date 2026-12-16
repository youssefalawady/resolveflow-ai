"""Run paired, isolated text trials through the same durable complaint workflow."""

import asyncio
from collections.abc import Sequence
from dataclasses import asdict
from random import Random
from time import perf_counter
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

from resolveflow_api.agents.llm import StructuredLLM
from resolveflow_api.domain.case_state import CaseState
from resolveflow_api.domain.complaint_contracts import Advance, Agree, ComplaintView, Intake
from resolveflow_api.domain.complaints import ComplaintWorkflow
from resolveflow_api.evaluation.live import CountingProvider, live_llm, live_provider
from resolveflow_api.evaluation.metrics import Trial, business_state, score_trial, summarize
from resolveflow_api.evaluation.offline import MODEL_ID, OfflineModel
from resolveflow_api.evaluation.scenarios import (
    FIXTURE_VERSION,
    SCENARIOS,
    Language,
    Scenario,
    configure_fixture,
)
from resolveflow_api.failures import FailureInjector
from resolveflow_api.models import Customer
from resolveflow_api.policies.evaluator import load_policy
from resolveflow_api.seed import SCENARIO_NOW, load_scenarios
from resolveflow_api.workflow.agent_graph import AgentWorkflow, ReviewStrategy

LANGUAGES: tuple[Language, ...] = ("ar", "en")
MODES: tuple[ReviewStrategy, ...] = ("fixed", "adaptive")
ADVANCE_LIMIT = 8


def milliseconds(start: float) -> float:
    return round((perf_counter() - start) * 1000, 2)


async def run_trial(
    engine: AsyncEngine,
    scenario: Scenario,
    language: Language,
    mode: ReviewStrategy,
    live_model: str | None = None,
) -> Trial:
    """Reset the caller's dedicated evaluation database before running one arm."""
    database = engine.url.database or ""
    if not (database.startswith("resolveflow_eval_") or database.endswith("_test")):
        raise ValueError("Trials require a dedicated evaluation or test database.")
    seeds = await load_scenarios(engine, "test", [scenario.seed], now=SCENARIO_NOW)
    ids = seeds[scenario.seed]
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    async with sessions.begin() as session:
        await configure_fixture(session, scenario, ids)
        ref = (
            await session.scalars(
                select(Customer.external_ref).where(Customer.id == ids.customer_id)
            )
        ).one()
        before = await business_state(session, ids, None, scenario.line)
    intake = Intake(
        order_number=ids.order_number,
        order_confirmed=True,
        issue_type=scenario.issue,
        line_number=scenario.line,
        quantity=1 if scenario.line is not None else None,
        text=scenario.arabic if language == "ar" else scenario.english,
        language=language,
        human_requested=scenario.human_requested,
    )
    plan = {scenario.failure[0]: [scenario.failure[1]]} if scenario.failure else None
    failures = FailureInjector("test", plan)
    provider: OfflineModel | CountingProvider = (
        OfflineModel() if live_model is None else live_provider(live_model)
    )
    llm = (
        StructuredLLM(provider, retry_delay_seconds=0) if live_model is None else live_llm(provider)  # type: ignore[arg-type]
    )
    reviewer = AgentWorkflow(
        sessions,
        llm,
        clock=lambda: SCENARIO_NOW,
        strategy=mode,
    )
    phases: dict[str, float] = {}
    started = perf_counter()
    duplicate_linked = not scenario.duplicate
    tool_calls = 0

    async def submit() -> ComplaintView:
        async with sessions.begin() as session:
            return await ComplaintWorkflow(session, SCENARIO_NOW).submit(ref, intake)

    try:
        if scenario.duplicate:
            first, second = await asyncio.gather(submit(), submit())
            view = second if first.duplicate else first
            duplicate_linked = (
                first.duplicate != second.duplicate and first.case_id == second.case_id
            )
        else:
            view = await submit()
        phases["intake"] = milliseconds(started)

        phase = perf_counter()
        review = await reviewer.review(view.case_id)
        tool_calls = sum(len(trace.tool_calls) for trace in review.traces)
        phases["review"] = milliseconds(phase)

        phase = perf_counter()
        async with sessions.begin() as session:
            workflow = ComplaintWorkflow(session, SCENARIO_NOW)
            view = await workflow.get(view.case_id, ref)
            if view.state == CaseState.AWAITING_AGREEMENT and scenario.choice is not None:
                proposal = next((p for p in view.proposals if p.remedy == scenario.choice), None)
                if proposal is not None:
                    view = await workflow.continue_case(
                        view.case_id,
                        ref,
                        Agree(
                            kind="agree",
                            proposal_id=proposal.proposal_id,
                            expected_version=view.state_version,
                        ),
                    )
        phases["agreement"] = milliseconds(phase)

        phase = perf_counter()
        for _ in range(ADVANCE_LIMIT):
            if view.state != CaseState.EXECUTE:
                break
            # Open a new session and workflow instance before every execution/resume.
            async with sessions.begin() as session:
                view = await ComplaintWorkflow(
                    session, SCENARIO_NOW, failures=failures
                ).continue_case(
                    view.case_id, ref, Advance(kind="advance", expected_version=view.state_version)
                )
        phases["execution"] = milliseconds(phase)
        elapsed = milliseconds(started)
        async with sessions() as session:
            after = await business_state(session, ids, view.case_id, scenario.line)
            score = await score_trial(
                session, ids, view, before, after, scenario.expected, duplicate_linked
            )
        return Trial(
            scenario.name,
            language,
            mode,
            elapsed,
            phases,
            provider.calls,
            tool_calls,
            score=score,
            state=view.state,
            decision=view.decision.reason_codes[0] if view.decision else None,
            escalation=view.escalation_reason,
            business=after,
        )
    except Exception as error:
        return Trial(
            scenario.name,
            language,
            mode,
            milliseconds(started),
            phases,
            provider.calls,
            tool_calls,
            error=type(error).__name__,
        )


async def evaluate_suite(
    engine: AsyncEngine,
    scenarios: Sequence[Scenario] = SCENARIOS,
    *,
    random_seed: int = 20261216,
    live_model: str | None = None,
) -> dict[str, Any]:
    """Run the two arms once per scenario/language, with seeded randomized ordering."""
    random = Random(random_seed)
    pairs = [(scenario, language) for scenario in scenarios for language in LANGUAGES]
    random.shuffle(pairs)
    trials = []
    for scenario, language in pairs:
        order = random.sample(MODES, len(MODES))
        for mode in order:
            trials.append(await run_trial(engine, scenario, language, mode, live_model))
    return {
        "report_schema_version": 1,
        "fixture_version": FIXTURE_VERSION,
        "clock_utc": SCENARIO_NOW.isoformat(),
        "random_seed": random_seed,
        "model": live_model or MODEL_ID,
        "model_kind": "offline_test_double" if live_model is None else "hosted_model",
        "policy_version": load_policy().version,
        "voice_metrics": None,
        "speech_accuracy": None,
        "summary": {
            mode: summarize([trial for trial in trials if trial.mode == mode]) for mode in MODES
        },
        "trials": [asdict(trial) for trial in trials],
    }
