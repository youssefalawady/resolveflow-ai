"""B3 comparison against a disposable PostgreSQL test database."""

from sqlalchemy.ext.asyncio import AsyncEngine

from resolveflow_api.evaluation.runner import evaluate_suite
from resolveflow_api.evaluation.scenarios import SCENARIOS


async def test_evaluation_pairs_languages_and_verifies_durable_effects(
    db_engine: AsyncEngine,
) -> None:
    names = {"duplicate_complaint", "shipment_compensation", "uncertain_refund"}
    fixtures = [scenario for scenario in SCENARIOS if scenario.name in names]
    report = await evaluate_suite(db_engine, fixtures, random_seed=17)

    assert {
        (trial["scenario"], trial["language"], trial["mode"]) for trial in report["trials"]
    } == {
        (name, language, mode)
        for name in names
        for language in ("ar", "en")
        for mode in ("fixed", "adaptive")
    }
    for mode in ("fixed", "adaptive"):
        totals = report["summary"][mode]
        assert totals["exact_matches"] == totals["trials"] == 6, report["trials"]
        assert (
            totals["errors"]
            == totals["policy_violations"]
            == totals["duplicate_actions_or_cases"]
            == 0
        )
    assert report["summary"]["fixed"]["model_calls"] == 0
    assert report["summary"]["fixed"]["tool_calls_in_findings"] == 0
    assert report["summary"]["adaptive"]["model_calls"] > 0
    assert report["voice_metrics"] is None and report["speech_accuracy"] is None
