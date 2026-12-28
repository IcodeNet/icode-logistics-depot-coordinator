"""Step 2.4's audit trail, given: one line for every call that reaches a tool, with who (the program and the person),
what, when and how it ended. Module 4 adds the lines that the deadline check writes when it escalates or expires,
and Module 7 logs the vehicle a telematics call asks about.
"""

from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Literal, TypeVar

from mcp.server.mcpserver.exceptions import ToolError

from depot_coordinator.access import Caller, Refused, current_caller

Outcome = Literal["done", "refused", "failed", "escalated", "expired"]
LOGGED_ARGUMENTS = ("depot", "vehicle", "booking_id", "bay", "proposal_id", "decision")
T = TypeVar("T")


@dataclass
class AuditLog:
    """The audit trail. A line written with an `event` id is written once, so a step that runs again after a crash
    writes no second line for the same event."""

    lines: list[dict[str, Any]] = field(default_factory=list)
    events: set[str] = field(default_factory=set)

    def write(self, line: dict[str, Any], event: str | None = None) -> None:
        if event is not None:
            if event in self.events:
                return
            self.events.add(event)
        self.lines.append(line)


def audit_line(
    caller: Caller | None, tool: str, arguments: Mapping[str, Any], outcome: Outcome, at: float
) -> dict[str, Any]:
    """One line: the time in UTC, the program, the person, the tool, the typed arguments only, and the outcome."""
    return {
        "at": datetime.fromtimestamp(at, UTC).replace(microsecond=0).isoformat(),
        "client_id": caller.client_id if caller else "unknown",
        "subject": caller.subject if caller else "unknown",
        "tool": tool,
        "arguments": {key: arguments[key] for key in LOGGED_ARGUMENTS if key in arguments},
        "outcome": outcome,
    }


def guard(audit: AuditLog, now: Callable[[], float]) -> Callable[..., Awaitable[Any]]:
    """Step 2.4's guard without the rate limit: run a tool's work for the current caller and write exactly one line,
    "done", "refused" (a Refused, or no sign-in) or "failed" (any other exception)."""

    async def run(tool: str, arguments: dict[str, Any], work: Callable[[Caller], Awaitable[T]]) -> T:
        at = now()
        try:
            caller = current_caller()
        except Refused:
            audit.write(audit_line(None, tool, arguments, "refused", at))
            raise
        try:
            result = await work(caller)
        except Refused:
            audit.write(audit_line(caller, tool, arguments, "refused", at))
            raise
        except Exception:
            audit.write(audit_line(caller, tool, arguments, "failed", at))
            raise
        audit.write(audit_line(caller, tool, arguments, "done", at))
        return result

    return run


__all__ = ["AuditLog", "Outcome", "ToolError", "audit_line", "guard"]
