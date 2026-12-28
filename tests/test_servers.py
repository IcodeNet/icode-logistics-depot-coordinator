"""Tests for step 7.2. Both servers run in memory; each test sets the signed-in caller as the SDK's sign-in would."""

import asyncio
import json
from typing import Any

import pytest
from mcp import Client
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.shared.exceptions import MCPError
from mcp.types import ToolAnnotations
from pydantic import BaseModel

from depot_coordinator.audit import AuditLog
from depot_coordinator.dock import sample_yard
from depot_coordinator.dock_server import make_dock_server, signed_in
from depot_coordinator.listing_review import (
    COORDINATOR_SCOPES,
    LORRY,
    LorryView,
    ReplanFacts,
    listing_findings,
    lorry_view,
    make_telematics_server,
    replan_facts,
)
from depot_coordinator.telematics import FEED, Position

T0 = 1_800_000_000.0  # 2027-01-15T08:00:00+00:00
COORDINATOR = ("acme-coordinator", COORDINATOR_SCOPES, "DEP-MID", "acme-coordinator")
NW_COORDINATOR = ("acme-coordinator", COORDINATOR_SCOPES, "DEP-NW", "acme-coordinator")
# The same words as for a lorry not on the feed: another depot's lorries are not said to exist.
OTHER_LORRY = "No lorry ACME-207 on the feed for your depot. Check the vehicle id on the booking."
DRIVERS = {position.driver for position in FEED.values()}


def telematics(audit: AuditLog | None = None, feed: dict[str, Position] | None = None) -> MCPServer:
    return make_telematics_server(FEED if feed is None else feed, audit or AuditLog(), now=lambda: T0)


def call(server: MCPServer, who: tuple[str, ...], name: str, arguments: dict[str, Any]) -> Any:
    async def run() -> Any:
        signed_in(*who)
        async with Client(server) as client:
            return await client.call_tool(name, arguments)

    return asyncio.run(run())


def text(result: Any) -> str:
    return "\n".join(getattr(block, "text", "") for block in result.content)


def read(server: MCPServer, who: tuple[str, ...], uri: str) -> str:
    async def run() -> str:
        signed_in(*who)
        async with Client(server) as client:
            contents = (await client.read_resource(uri)).contents
            return "".join(getattr(item, "text", "") for item in contents)

    return asyncio.run(run())


def leaves(error: BaseException) -> list[BaseException]:
    if isinstance(error, BaseExceptionGroup):
        return [leaf for inner in error.exceptions for leaf in leaves(inner)]
    return [error]


def read_error(server: MCPServer, who: tuple[str, ...], uri: str) -> str:
    errors: list[str] = []
    try:
        read(server, who, uri)
    except* MCPError as group:
        errors = [str(error) for error in leaves(group)]
    if not errors:
        pytest.fail("the resource was read")
    return errors[0]


# lorry_view


def test_a_lorry_is_shown_without_its_driver():
    view = lorry_view(FEED["ACME-104"])
    assert view == LorryView(
        vehicle="ACME-104", depot="DEP-MID", road="M6 northbound, near junction 15", expected="07:40", minutes_late=40
    )
    assert "J. Okafor" not in view.model_dump_json()


# make_telematics_server: the listing


def test_the_server_names_itself_and_lists_two_read_only_tools_and_a_resource():
    async def run() -> tuple[Any, ...]:
        signed_in(*COORDINATOR)
        async with Client(telematics()) as client:
            info = client.server_info
            tools = (await client.list_tools()).tools
            templates = (await client.list_resource_templates()).resource_templates
            return info, tools, templates

    info, tools, templates = asyncio.run(run())
    assert (info.name, info.version) == ("acme-telematics", "1.0.0")
    assert sorted(tool.name for tool in tools) == ["late_lorries", "lorry_eta"]
    for tool in tools:
        hints = tool.annotations
        assert hints is not None and hints.read_only_hint is True and hints.destructive_hint is False, tool.name
    assert [(t.uri_template, t.name, t.mime_type) for t in templates] == [(LORRY, "lorry", "application/json")]


def test_the_tools_describe_themselves_for_a_model():
    async def run() -> dict[str, str | None]:
        signed_in(*COORDINATOR)
        async with Client(telematics()) as client:
            return {tool.name: tool.description for tool in (await client.list_tools()).tools}

    assert asyncio.run(run()) == {
        "lorry_eta": "Where a lorry is now and when it is expected at its depot.",
        "late_lorries": "The lorries heading for your depot that will miss their slot.",
    }


def test_the_vehicle_id_is_narrowed_by_a_pattern():
    result = call(telematics(), COORDINATOR, "lorry_eta", {"vehicle": "ACME-104; DROP TABLE"})
    assert result.is_error


# lorry_eta


def test_a_coordinator_sees_its_own_depots_lorry():
    result = call(telematics(), COORDINATOR, "lorry_eta", {"vehicle": "ACME-104"})
    assert not result.is_error
    assert result.structured_content == lorry_view(FEED["ACME-104"]).model_dump()


def test_no_driver_name_reaches_the_caller():
    for vehicle in ("ACME-104", "ACME-107"):
        result = call(telematics(), COORDINATOR, "lorry_eta", {"vehicle": vehicle})
        assert not any(driver in text(result) for driver in DRIVERS)


def test_the_other_depots_lorry_is_refused():
    result = call(telematics(), COORDINATOR, "lorry_eta", {"vehicle": "ACME-207"})
    assert result.is_error and OTHER_LORRY in text(result)
    assert "M6" not in text(result)


def test_a_lorry_not_on_the_feed_is_named_in_words_the_model_can_act_on():
    result = call(telematics(), COORDINATOR, "lorry_eta", {"vehicle": "ACME-999"})
    assert result.is_error
    assert "No lorry ACME-999 on the feed for your depot. Check the vehicle id on the booking." in text(result)


def test_reading_the_fleet_needs_the_fleet_scope():
    result = call(
        telematics(), ("acme-other", "dock:read", "DEP-MID", "acme-other"), "lorry_eta", {"vehicle": "ACME-104"}
    )
    assert result.is_error and "needs the scope fleet:read" in text(result)


def test_the_scope_is_checked_before_the_feed_is_looked_at():
    # A caller with no right to the fleet learns nothing, not even which lorries exist.
    result = call(
        telematics(), ("acme-other", "dock:read", "DEP-MID", "acme-other"), "lorry_eta", {"vehicle": "ACME-999"}
    )
    assert "needs the scope fleet:read" in text(result) and "No lorry" not in text(result)


def test_a_sign_in_for_no_depot_is_refused():
    result = call(telematics(), ("acme-report", "fleet:read", "", "acme-report"), "lorry_eta", {"vehicle": "ACME-104"})
    assert result.is_error and "Your sign-in is for no depot." in text(result)


# late_lorries


def test_the_late_lorries_at_a_depot_are_those_past_the_grace_by_expected_time():
    result = call(telematics(), COORDINATOR, "late_lorries", {"depot": "DEP-MID"})
    assert [lorry["vehicle"] for lorry in result.structured_content["result"]] == ["ACME-104", "ACME-107"]
    north_west = call(telematics(), NW_COORDINATOR, "late_lorries", {"depot": "DEP-NW"})
    assert [lorry["vehicle"] for lorry in north_west.structured_content["result"]] == ["ACME-207"]


def test_a_lorry_exactly_at_the_grace_is_not_late():
    feed = {"ACME-106": FEED["ACME-106"]}  # 15 minutes late
    result = call(telematics(feed=feed), COORDINATOR, "late_lorries", {"depot": "DEP-MID"})
    assert result.structured_content["result"] == []


def test_late_lorries_come_by_expected_time_then_vehicle_whatever_the_feeds_order():
    feed = {
        "ACME-108": Position("ACME-108", "DEP-MID", "A38", "09:00", 40, "A. Driver"),
        "ACME-103": Position("ACME-103", "DEP-MID", "A38", "09:00", 30, "A. Driver"),
        "ACME-102": Position("ACME-102", "DEP-MID", "A38", "08:00", 20, "A. Driver"),
    }
    result = call(telematics(feed=feed), COORDINATOR, "late_lorries", {"depot": "DEP-MID"})
    assert [lorry["vehicle"] for lorry in result.structured_content["result"]] == ["ACME-102", "ACME-103", "ACME-108"]


def test_late_lorries_at_the_other_depot_are_refused():
    result = call(telematics(), COORDINATOR, "late_lorries", {"depot": "DEP-NW"})
    assert result.is_error and "Your sign-in is for DEP-MID only, not DEP-NW." in text(result)


def test_late_lorries_needs_the_fleet_scope():
    result = call(
        telematics(), ("acme-other", "dock:read", "DEP-MID", "acme-other"), "late_lorries", {"depot": "DEP-MID"}
    )
    assert result.is_error and "needs the scope fleet:read" in text(result)


# the resource


def test_the_lorry_resource_holds_the_same_view_as_the_tool():
    body = read(telematics(), COORDINATOR, "telematics://lorries/ACME-104")
    assert json.loads(body) == lorry_view(FEED["ACME-104"]).model_dump()


def test_the_resource_refuses_the_other_depots_lorry_in_the_same_words():
    assert read_error(telematics(), COORDINATOR, "telematics://lorries/ACME-207") == (OTHER_LORRY)


def test_the_resource_names_a_lorry_not_on_the_feed():
    assert read_error(telematics(), COORDINATOR, "telematics://lorries/ACME-999") == (
        "No lorry ACME-999 on the feed for your depot. Check the vehicle id on the booking."
    )


@pytest.mark.parametrize("vehicle", ["ACME-1%0Afoo", "ACME-" + "1" * 50, "acme-104"])
def test_the_resource_refuses_a_vehicle_id_that_is_not_one_before_it_is_audited(vehicle):
    audit = AuditLog()
    assert read_error(telematics(audit), COORDINATOR, f"telematics://lorries/{vehicle}") == (
        "A vehicle id is ACME- and three digits, such as ACME-104."
    )
    assert audit.lines == []


def test_the_resource_needs_the_fleet_scope():
    who = ("acme-other", "dock:read", "DEP-MID", "acme-other")
    assert "needs the scope fleet:read" in read_error(telematics(), who, "telematics://lorries/ACME-104")


# the audit trail


def test_every_call_and_read_writes_one_audit_line_with_who_and_which_lorry():
    audit = AuditLog()
    server = telematics(audit)
    call(server, COORDINATOR, "lorry_eta", {"vehicle": "ACME-104"})
    call(server, COORDINATOR, "lorry_eta", {"vehicle": "ACME-207"})
    call(server, COORDINATOR, "late_lorries", {"depot": "DEP-MID"})
    read(server, COORDINATOR, "telematics://lorries/ACME-104")
    read_error(server, COORDINATOR, "telematics://lorries/ACME-999")
    assert [(line["tool"], line["arguments"], line["outcome"]) for line in audit.lines] == [
        ("lorry_eta", {"vehicle": "ACME-104"}, "done"),
        ("lorry_eta", {"vehicle": "ACME-207"}, "refused"),
        ("late_lorries", {"depot": "DEP-MID"}, "done"),
        ("lorry", {"vehicle": "ACME-104"}, "done"),
        ("lorry", {"vehicle": "ACME-999"}, "failed"),
    ]
    assert {(line["client_id"], line["subject"], line["at"]) for line in audit.lines} == {
        ("acme-coordinator", "acme-coordinator", "2027-01-15T08:00:00+00:00")
    }


# the coordinator's grant on both servers


def test_the_coordinators_grant_reads_both_servers_and_proposes_and_no_more():
    audit, yard = AuditLog(), sample_yard()
    dock = make_dock_server(yard, audit, now=lambda: T0)
    assert not call(telematics(audit), COORDINATOR, "late_lorries", {"depot": "DEP-MID"}).is_error
    assert not call(dock, COORDINATOR, "free_bays", {"depot": "DEP-MID"}).is_error
    assert not call(dock, COORDINATOR, "propose_move", {"booking_id": "BK-MID-004", "bay": 6}).is_error
    for name, arguments in (
        ("waiting", {"depot": "DEP-MID"}),
        ("decide", {"proposal_id": "PR-0001", "decision": "approve"}),
    ):
        result = call(dock, COORDINATOR, name, arguments)
        assert result.is_error and "needs the scope dock:approve" in text(result), name
    assert yard.bookings["BK-MID-004"].bay == 7


# replan_facts


def test_the_facts_for_a_re_plan_come_through_both_servers():
    audit = AuditLog()
    dock = make_dock_server(sample_yard(), audit, now=lambda: T0)

    async def run() -> ReplanFacts:
        signed_in(*COORDINATOR)
        return await replan_facts(telematics(audit), dock, "BK-MID-004", "ACME-104")

    assert asyncio.run(run()) == ReplanFacts("BK-MID-004", "ACME-104", "DEP-MID", "07:40", 40, [6, 8])
    assert [line["tool"] for line in audit.lines] == ["lorry_eta", "free_bays"]


def test_the_free_bays_are_read_at_the_lorrys_depot():
    audit = AuditLog()
    yard = sample_yard()
    yard.bookings["BK-NW-001"].bay = 6  # DEP-NW's bay 6 is taken; DEP-MID's is not

    async def run() -> ReplanFacts:
        signed_in(*NW_COORDINATOR)
        return await replan_facts(telematics(audit), make_dock_server(yard, audit), "BK-NW-007", "ACME-207")

    assert asyncio.run(run()).free_bays == [8]
    assert audit.lines[-1]["arguments"] == {"depot": "DEP-NW"}


def test_a_refused_read_stops_before_the_dock_server_is_asked():
    audit = AuditLog()

    async def run() -> ReplanFacts:
        signed_in(*COORDINATOR)
        return await replan_facts(telematics(audit), make_dock_server(sample_yard(), audit), "BK-NW-007", "ACME-207")

    with pytest.raises(ToolError, match=OTHER_LORRY):
        asyncio.run(run())
    assert [line["tool"] for line in audit.lines] == ["lorry_eta"]


def test_a_booking_at_another_depot_than_the_lorrys_is_refused_before_the_dock_server_is_asked():
    audit = AuditLog()

    async def run() -> ReplanFacts:
        signed_in(*COORDINATOR)
        return await replan_facts(telematics(audit), make_dock_server(sample_yard(), audit), "BK-NW-004", "ACME-104")

    with pytest.raises(ToolError, match="BK-NW-004 is not at DEP-MID, where ACME-104 is heading."):
        asyncio.run(run())
    assert [line["tool"] for line in audit.lines] == ["lorry_eta"]


def test_a_refused_dock_read_is_raised_too():
    audit = AuditLog()

    async def run() -> ReplanFacts:
        signed_in("acme-fleet-only", "fleet:read", "DEP-MID", "acme-fleet-only")
        return await replan_facts(telematics(audit), make_dock_server(sample_yard(), audit), "BK-MID-004", "ACME-104")

    with pytest.raises(ToolError, match="needs the scope dock:read"):
        asyncio.run(run())


# listing_findings


def test_both_servers_listings_have_no_findings():
    assert asyncio.run(listing_findings(telematics(), read_only=True)) == []
    assert asyncio.run(listing_findings(make_dock_server(sample_yard(), AuditLog()))) == []


def test_the_dock_server_can_change_bookings_so_it_is_not_a_read_only_server():
    assert asyncio.run(listing_findings(make_dock_server(sample_yard(), AuditLog()), read_only=True)) == [
        "decide can change something, on a server that only reads.",
        "propose_move can change something, on a server that only reads.",
    ]


class Leaky(BaseModel):
    vehicle: str
    driver: str


def careless_server() -> MCPServer:
    server = MCPServer("careless", log_level="WARNING")

    @server.tool(name="where")
    async def where(vehicle: str) -> Leaky:
        """Where a lorry is."""
        return Leaky(vehicle=vehicle, driver="A. Driver")

    @server.tool(name="note", annotations=ToolAnnotations(read_only_hint=False, destructive_hint=False))
    async def note(text: str, depot: str) -> str:
        """Leave a note."""
        return text

    @server.tool(name="clear", annotations=ToolAnnotations(destructive_hint=True))
    async def clear() -> int:
        """Clear the notes."""
        return 0

    @server.tool(name="count", annotations=ToolAnnotations(title="Count"))
    async def count() -> int:
        """Count the lorries."""
        return 0

    return server


def test_a_careless_servers_listing_is_questioned_tool_by_tool():
    assert asyncio.run(listing_findings(careless_server(), read_only=True)) == [
        "clear can change something, on a server that only reads.",
        "count does not say whether it changes anything.",
        "note can change something, on a server that only reads.",
        "note takes any text in depot.",
        "note takes any text in text.",
        "where does not say whether it changes anything.",
        "where takes any text in vehicle.",
        "where can return a driver's name.",
    ]


def test_a_tool_that_changes_something_is_fine_where_changes_are_allowed():
    assert "note can change something, on a server that only reads." not in asyncio.run(
        listing_findings(careless_server())
    )
