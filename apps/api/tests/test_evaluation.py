"""B3 comparison against a disposable PostgreSQL test database."""

import pytest
from sqlalchemy.ext.asyncio import AsyncEngine

from resolveflow_api.evaluation.live import CountingProvider
from resolveflow_api.evaluation.offline import OfflineModel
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
    assert (
        report["summary"]["fixed"]["tool_calls_in_findings"]
        > (report["summary"]["adaptive"]["tool_calls_in_findings"])
    )
    assert report["voice_metrics"] is None and report["speech_accuracy"] is None


async def test_live_mode_labels_the_report_and_counts_calls_without_a_hosted_model(
    db_engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The live path is wired through the same runner; a fake provider stands in for Claude."""
    asked: list[str] = []

    def fake_live(model: str) -> CountingProvider:
        asked.append(model)
        return CountingProvider(OfflineModel())

    monkeypatch.setattr("resolveflow_api.evaluation.runner.live_provider", fake_live)
    fixtures = [scenario for scenario in SCENARIOS if scenario.name == "duplicate_complaint"]
    report = await evaluate_suite(db_engine, fixtures, random_seed=3, live_model="claude-test")

    assert report["model"] == "claude-test" and report["model_kind"] == "hosted_model"
    assert set(asked) == {"claude-test"} and len(asked) == 4
    assert all(trial["model_calls"] > 0 for trial in report["trials"])
