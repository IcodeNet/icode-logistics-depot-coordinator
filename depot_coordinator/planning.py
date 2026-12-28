"""Step 6.2's planning code: the bay re-plan arithmetic and the in-process tool that serves it. Given: step 6.3 tests
it as code."""

import json
from dataclasses import dataclass
from typing import Any

from claude_agent_sdk import McpSdkServerConfig, ToolAnnotations, create_sdk_mcp_server, tool

READ_ONLY = ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)


LAST_MINUTE = 24 * 60  # minutes since midnight at the end of the day: a slot starts before it


@dataclass(frozen=True)
class Replan:
    """A new bay and slot for a late lorry: the bay, when unloading can start (HH:MM) and the minutes it waits."""

    bay: int
    starts_at: str
    waits: int


def minutes(clock: str) -> int:
    """Minutes since midnight of an "HH:MM" time. Given."""
    hours, _, mins = clock.partition(":")
    return int(hours) * 60 + int(mins)


def as_clock(total: int) -> str:
    """The "HH:MM" of a number of minutes since midnight. Given."""
    return f"{total // 60:02d}:{total % 60:02d}"


def replan(booked_at: str, minutes_late: int, free_from: dict[int, str]) -> Replan | None:
    """The lorry arrives at booked_at plus minutes_late. Each bay in free_from is free from its time. Unloading in a
    bay starts at the later of the arrival and the bay's time, and the lorry waits the minutes in between. Choose the
    bay where unloading starts earliest; between bays that start at the same time, the lowest bay number. None when
    free_from is empty. A negative minutes_late raises ValueError("minutes_late cannot be negative."). A start after
    23:59 raises ValueError("The new slot would be tomorrow: book it as tomorrow's slot."): a slot is a time today."""
    if minutes_late < 0:
        raise ValueError("minutes_late cannot be negative.")
    arrival = minutes(booked_at) + minutes_late
    options = [(max(arrival, minutes(time)), bay) for bay, time in free_from.items()]
    if not options:
        return None
    start, bay = min(options)
    if start >= LAST_MINUTE:
        raise ValueError("The new slot would be tomorrow: book it as tomorrow's slot.")
    return Replan(bay=bay, starts_at=as_clock(start), waits=start - arrival)


def make_planning_server() -> McpSdkServerConfig:
    """The planning tool, in-process: replan, with booked_at, minutes_late and free_from (a list of {"bay", "from"}),
    returning the Replan as JSON, or is_error True when no bay is free. Given."""
    clock = {"type": "string", "pattern": r"^([01][0-9]|2[0-3]):[0-5][0-9]$"}
    schema = {
        "type": "object",
        "properties": {
            "booked_at": clock,
            "minutes_late": {"type": "integer", "minimum": 0, "maximum": 720},
            "free_from": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {"bay": {"type": "integer", "minimum": 1, "maximum": 8}, "from": clock},
                    "required": ["bay", "from"],
                    "additionalProperties": False,
                },
            },
        },
        "required": ["booked_at", "minutes_late", "free_from"],
        "additionalProperties": False,
    }

    @tool("replan", "Choose a new bay and slot for a late lorry.", schema, annotations=READ_ONLY)
    async def replan_tool(args: dict[str, Any]) -> dict[str, Any]:
        free = {int(item["bay"]): str(item["from"]) for item in args["free_from"]}
        try:
            found = replan(args["booked_at"], args["minutes_late"], free)
        except ValueError as error:
            return {"content": [{"type": "text", "text": str(error)}], "is_error": True}
        if found is None:
            return {"content": [{"type": "text", "text": "No bay is free today."}], "is_error": True}
        facts = {"bay": found.bay, "starts_at": found.starts_at, "waits": found.waits}
        return {"content": [{"type": "text", "text": json.dumps(facts)}]}

    return create_sdk_mcp_server("planning", "1.0.0", tools=[replan_tool])
