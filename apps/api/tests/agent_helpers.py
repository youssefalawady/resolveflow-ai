"""Scripted model answers shared by the agent tests."""

import json


def call(tool: str) -> str:
    return json.dumps({"action": "call_tool", "tool": tool, "draft": None})


def finish(
    summary: str = "Looks fine.",
    *,
    missing: tuple[str, ...] = (),
    conflicts: tuple[str, ...] = (),
    remedy: str | None = None,
) -> str:
    return json.dumps(
        {
            "action": "finish",
            "tool": None,
            "draft": {
                "summary": summary,
                "missing_evidence": list(missing),
                "conflicts": list(conflicts),
                "recommended_remedy": remedy,
            },
        }
    )


def pick(next_roles: list[str], reason: str = "Next.") -> str:
    return json.dumps({"next_roles": next_roles, "reason": reason})
