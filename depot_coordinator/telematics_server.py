"""Step 7.2's telematics server, given: where each lorry is and when it is expected, read-only, for callers with
the fleet scope and only at their own depot, with an audit line for every call."""

import re
import time
from collections.abc import Callable, Mapping
from typing import Annotated

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ResourceError, ToolError
from pydantic import BaseModel, ConfigDict, Field

from depot_coordinator.access import Caller, Refused, require_depot, require_scope
from depot_coordinator.audit import AuditLog, guard
from depot_coordinator.dock import READ, DepotId
from depot_coordinator.telematics import Position

LATE_AFTER = 15  # minutes: a lorry later than this misses its slot, the depot's grace of step 7.1
FLEET_SCOPE = "fleet:read"
# The coordinator's grant on the two servers, and nothing more: read the fleet and the yard, and propose.
COORDINATOR_SCOPES = "fleet:read dock:read dock:propose"
LORRY = "telematics://lorries/{vehicle}"  # the resource of one lorry, by its vehicle id
VEHICLE_PATTERN = r"^ACME-\d{3}$"
VehicleId = Annotated[str, Field(pattern=VEHICLE_PATTERN, description="A lorry's vehicle id, such as ACME-104.")]


class LorryView(BaseModel):
    """A lorry as the telematics server shows it: never its driver."""

    model_config = ConfigDict(extra="forbid")
    vehicle: str
    depot: str
    road: str
    expected: str
    minutes_late: int


def lorry_view(position: Position) -> LorryView:
    """The lorry as a tool shows it: every field of the position but the driver."""
    return LorryView(
        vehicle=position.vehicle,
        depot=position.depot,
        road=position.road,
        expected=position.expected,
        minutes_late=position.minutes_late,
    )


def make_telematics_server(
    feed: Mapping[str, Position], audit: AuditLog, now: Callable[[], float] = time.time
) -> MCPServer:
    """The "acme-telematics" server, version "1.0.0", read-only. Every call goes through run = guard(audit, now), so
    it writes one audit line, and checks the caller in this order: require_scope FLEET_SCOPE, then the lorry or the
    depot, then require_depot.

    - lorry_eta(vehicle: VehicleId) -> LorryView, annotations READ: "Where a lorry is now and when it is expected at
      its depot." A vehicle not on the feed raises ToolError("No lorry <vehicle> on the feed for your depot. Check
      the vehicle id on the booking."), and a lorry heading for another depot is refused with the same words.
    - late_lorries(depot: DepotId) -> list[LorryView], annotations READ: "The lorries heading for your depot that
      will miss their slot." Those with minutes_late above LATE_AFTER, by expected time, then vehicle id.
    - the resource template LORRY (name "lorry", mime_type "application/json"): the lorry_eta view as JSON, with the
      same checks, audited as the tool "lorry". A resource's parameter is plain text, so a vehicle id that does not
      match VEHICLE_PATTERN is refused first, with ResourceError("A vehicle id is ACME- and three digits, such as
      ACME-104."), before the audit guard, as the tool's schema refuses it before the tool runs. A resource reports
      a refusal or an error as a ResourceError with the same words, because the SDK hides any other exception from
      the client.
    """
    server = MCPServer("acme-telematics", version="1.0.0", log_level="WARNING")
    run = guard(audit, now)

    def find(caller: Caller, vehicle: str) -> LorryView:
        require_scope(caller, FLEET_SCOPE)
        position = feed.get(vehicle)
        # The same words for a lorry not on the feed and one heading for another depot, so a caller cannot learn
        # that another depot's lorry exists.
        missing = f"No lorry {vehicle} on the feed for your depot. Check the vehicle id on the booking."
        if position is None:
            raise ToolError(missing)
        if caller.depot is not None and caller.depot != position.depot:
            raise Refused(missing)
        require_depot(caller, position.depot)
        return lorry_view(position)

    @server.tool(name="lorry_eta", annotations=READ)
    async def lorry_eta(vehicle: VehicleId) -> LorryView:
        """Where a lorry is now and when it is expected at its depot."""

        async def work(caller: Caller) -> LorryView:
            return find(caller, vehicle)

        result: LorryView = await run("lorry_eta", {"vehicle": vehicle}, work)
        return result

    @server.tool(name="late_lorries", annotations=READ)
    async def late_lorries(depot: DepotId) -> list[LorryView]:
        """The lorries heading for your depot that will miss their slot."""

        async def work(caller: Caller) -> list[LorryView]:
            require_scope(caller, FLEET_SCOPE)
            require_depot(caller, depot)
            late = [p for p in feed.values() if p.depot == depot and p.minutes_late > LATE_AFTER]
            return [lorry_view(p) for p in sorted(late, key=lambda p: (p.expected, p.vehicle))]

        result: list[LorryView] = await run("late_lorries", {"depot": depot}, work)
        return result

    @server.resource(LORRY, name="lorry", mime_type="application/json")
    async def lorry(vehicle: str) -> str:
        """One lorry: where it is now and when it is expected at its depot."""
        if re.fullmatch(VEHICLE_PATTERN, vehicle) is None:
            raise ResourceError("A vehicle id is ACME- and three digits, such as ACME-104.")

        async def work(caller: Caller) -> str:
            return find(caller, vehicle).model_dump_json()

        try:
            text: str = await run("lorry", {"vehicle": vehicle}, work)
        except ToolError as error:
            raise ResourceError(str(error)) from error
        return text

    return server
