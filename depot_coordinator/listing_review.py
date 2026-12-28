"""Step 7.2's checks across the two servers: the facts a re-plan needs, read through both the telematics and the
dock server as the signed-in caller, and a check of each server's listing that a security team can read.

Everything runs offline: both servers run in memory, and the caller is set where the SDK's sign-in puts it. Run it
with `python -m depot_coordinator.listing_review`.
"""

import asyncio
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from mcp import Client
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import CallToolResult, TextContent

from depot_coordinator.access import DEPOT_OF
from depot_coordinator.audit import AuditLog
from depot_coordinator.dock import sample_yard
from depot_coordinator.dock_server import make_dock_server, signed_in
from depot_coordinator.telematics import FEED
from depot_coordinator.telematics_server import (  # noqa: F401  (re-exported for the step's tests)
    COORDINATOR_SCOPES,
    LORRY,
    LorryView,
    lorry_view,
    make_telematics_server,
)

# A text parameter is free-form unless its schema narrows it with one of these.
NARROWED_BY = ("pattern", "enum", "const", "format")


@dataclass(frozen=True)
class ReplanFacts:
    """What the coordinator needs to re-plan a booking, read through the two servers."""

    booking_id: str
    vehicle: str
    depot: str
    expected: str
    minutes_late: int
    free_bays: list[int]


async def replan_facts(telematics: MCPServer, dock: MCPServer, booking_id: str, vehicle: str) -> ReplanFacts:
    """Read what a re-plan needs through both servers, as the signed-in caller: lorry_eta for the vehicle from the
    telematics server, then free_bays at the lorry's depot from the dock server, each through its own Client. A
    booking at another depot than the lorry's (DEPOT_OF the middle of its id) is a mistake in the request: it raises
    ToolError("<booking> is not at <depot>, where <vehicle> is heading."), and the dock server is not asked. A call
    that ends in an error raises ToolError with the result's text. Each error is raised after the clients close."""
    error: str | None = None
    async with Client(telematics) as fleet, Client(dock) as yard:
        eta = await fleet.call_tool("lorry_eta", {"vehicle": vehicle})
        if eta.is_error:
            error = text_of(eta)
        else:
            lorry = LorryView.model_validate(eta.structured_content)
            if DEPOT_OF.get((booking_id.split("-") + ["", ""])[1]) != lorry.depot:
                error = f"{booking_id} is not at {lorry.depot}, where {vehicle} is heading."
            else:
                bays = await yard.call_tool("free_bays", {"depot": lorry.depot})
                error = text_of(bays) if bays.is_error else None
    if error is not None:
        raise ToolError(error)
    free = list((bays.structured_content or {}).get("result", []))
    return ReplanFacts(booking_id, vehicle, lorry.depot, lorry.expected, lorry.minutes_late, free)


def text_of(result: CallToolResult) -> str:
    """The text of a tool result, its text blocks joined by new lines. Given."""
    return "\n".join(block.text for block in result.content if isinstance(block, TextContent))


def free_form(schema: Mapping[str, Any]) -> list[str]:
    """The parameters of a tool's input schema that take any text: type "string" with none of NARROWED_BY. Given."""
    properties: Mapping[str, Mapping[str, Any]] = schema.get("properties", {})
    return sorted(
        name
        for name, spec in properties.items()
        if spec.get("type") == "string" and not any(key in spec for key in NARROWED_BY)
    )


def property_names(schema: Any) -> set[str]:
    """Every property name anywhere in a JSON schema: the keys of each "properties", however deep. A description or
    an example that only mentions the word "driver" is not a property."""
    names: set[str] = set()
    if isinstance(schema, Mapping):
        properties = schema.get("properties")
        if isinstance(properties, Mapping):
            names |= set(properties)
        for value in schema.values():
            names |= property_names(value)
    elif isinstance(schema, list):
        for item in schema:
            names |= property_names(item)
    return names


async def listing_findings(server: MCPServer, read_only: bool = False) -> list[str]:
    """What a security team would question in a server's listing, read through Client(server), tool by tool in name
    order, and for each tool in this order:

    - "<tool> does not say whether it changes anything." when it has no annotations, or neither read_only_hint nor
      destructive_hint is set; otherwise, on a server that should only read (read_only), "<tool> can change
      something, on a server that only reads." when read_only_hint is not True;
    - "<tool> takes any text in <parameter>." for each free_form parameter of its input schema;
    - "<tool> can return a driver's name." when its output schema has a property "driver" anywhere in it.
    """
    findings: list[str] = []
    async with Client(server) as client:
        tools = sorted((await client.list_tools()).tools, key=lambda tool: tool.name)
    for tool in tools:
        hints = tool.annotations
        if hints is None or (hints.read_only_hint is None and hints.destructive_hint is None):
            findings.append(f"{tool.name} does not say whether it changes anything.")
        elif read_only and hints.read_only_hint is not True:
            findings.append(f"{tool.name} can change something, on a server that only reads.")
        findings += [f"{tool.name} takes any text in {name}." for name in free_form(tool.input_schema)]
        if "driver" in property_names(tool.output_schema or {}):
            findings.append(f"{tool.name} can return a driver's name.")
    return findings


async def show() -> None:
    audit = AuditLog()
    telematics, dock = make_telematics_server(FEED, audit), make_dock_server(sample_yard(), audit)
    print("Telematics listing:", await listing_findings(telematics, read_only=True) or "no findings")
    print("Dock listing:", await listing_findings(dock) or "no findings")
    signed_in("acme-coordinator", COORDINATOR_SCOPES, "DEP-MID", "acme-coordinator")
    print("Re-plan facts:", await replan_facts(telematics, dock, "BK-MID-004", "ACME-104"))
    async with Client(telematics) as client:
        late = await client.call_tool("late_lorries", {"depot": "DEP-MID"})
        print("Late at DEP-MID:", [lorry["vehicle"] for lorry in (late.structured_content or {}).get("result", [])])
        print("ACME-207, at the other depot:", (await client.call_tool("lorry_eta", {"vehicle": "ACME-207"})).content)
    print("Audit trail:", *(f"\n  {line}" for line in audit.lines))


if __name__ == "__main__":
    asyncio.run(show())
