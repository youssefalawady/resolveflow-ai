"""Run the bilingual evaluation against a newly created PostgreSQL database."""

import argparse
import asyncio
import json
import os
import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from uuid import uuid4

from sqlalchemy import make_url, text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine
from sqlalchemy.pool import NullPool

from resolveflow_api.config import get_settings
from resolveflow_api.evaluation.runner import evaluate_suite
from resolveflow_api.evaluation.scenarios import SCENARIOS


@asynccontextmanager
async def evaluation_database(database_url: str) -> AsyncIterator[AsyncEngine]:
    """Create, migrate and drop a database owned solely by this evaluation run."""
    url = make_url(database_url)
    if url.drivername != "postgresql+asyncpg":
        raise ValueError("Evaluation requires a postgresql+asyncpg database URL.")
    name = f"resolveflow_eval_{uuid4().hex}"
    admin = create_async_engine(
        url.set(database="postgres"), isolation_level="AUTOCOMMIT", poolclass=NullPool
    )
    try:
        async with admin.connect() as connection:
            await connection.execute(text(f'CREATE DATABASE "{name}"'))
        target = url.set(database=name)
        engine = create_async_engine(target, poolclass=NullPool)
        try:
            process = await asyncio.create_subprocess_exec(
                sys.executable,
                "-m",
                "alembic",
                "upgrade",
                "head",
                env={**os.environ, "DATABASE_URL": target.render_as_string(hide_password=False)},
            )
            if await process.wait() != 0:
                raise RuntimeError("Evaluation database migrations failed.")
            yield engine
        finally:
            await engine.dispose()
            async with admin.connect() as connection:
                await connection.execute(text(f'DROP DATABASE "{name}"'))
    finally:
        await admin.dispose()


async def _run(args: argparse.Namespace) -> int:
    settings = get_settings()
    if settings.app_env not in {"development", "test"}:
        raise ValueError("Evaluation is available in development and test environments.")
    scenarios = [
        scenario for scenario in SCENARIOS if not args.scenario or scenario.name in args.scenario
    ]
    async with evaluation_database(settings.database_url) as engine:
        report = await evaluate_suite(
            engine, scenarios, random_seed=args.random_seed, live_model=args.live_model
        )
    rendered = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    if args.output:
        with args.output.open("x", encoding="utf-8") as output:
            output.write(rendered)
        print(f"Saved {len(report['trials'])} trials to {args.output}")
    else:
        print(rendered)
    return int(
        any(
            item["errors"] or item["exact_matches"] != item["trials"]
            for item in report["summary"].values()
        )
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scenario", action="append", choices=[s.name for s in SCENARIOS])
    parser.add_argument("--random-seed", type=int, default=20261216)
    parser.add_argument("--output", type=Path, help="Write JSON to a new file.")
    parser.add_argument(
        "--live-model",
        help="Run both arms against this hosted Claude model id (costs money; default: offline).",
    )
    args = parser.parse_args()
    os.environ["LANGSMITH_TRACING"] = "false"
    os.environ["LANGCHAIN_TRACING_V2"] = "false"
    return asyncio.run(_run(args))


if __name__ == "__main__":
    raise SystemExit(main())
