"""Step 4.1's dock server, given: free_bays and whoami (read), propose_move (draft), waiting and decide (act, for
supervisors), every call through step 2.4's audit guard, and `signed_in`, which sets the caller where the MCP SDK's
sign-in puts it. `in_process` hands the server to the Claude Agent SDK, which runs it in this program.
"""

import time
from collections.abc import Awaitable, Callable
from typing import Any, Literal

from claude_agent_sdk import McpSdkServerConfig
from mcp.server.auth.middleware.auth_context import auth_context_var
from mcp.server.auth.middleware.bearer_auth import AuthenticatedUser
from mcp.server.auth.provider import AccessToken
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from depot_coordinator.access import DEPOT_OF, Caller, Refused, require_depot, require_scope
from depot_coordinator.audit import AuditLog, guard
from depot_coordinator.dock import (
    ACT,
    DRAFT,
    READ,
    BayNumber,
    Booking,
    BookingId,
    DepotId,
    Proposal,
    ProposalId,
    ProposalView,
    Yard,
    propose,
    view,
)

Decision = Literal["approve", "reject"]


def add_module_2_tools(server: MCPServer, yard: Yard, run: Callable[..., Awaitable[Any]]) -> None:
    """free_bays and whoami, with step 2.3's checks, so the listing keeps what agents use, each through `run`
    (step 2.4's guard), so they are audited as every other tool is. Given."""

    @server.tool(name="free_bays", annotations=READ)
    async def free_bays(depot: DepotId) -> list[int]:
        """The bays at your depot that have no booking today."""

        async def work(caller: Caller) -> list[int]:
            require_scope(caller, "dock:read")
            require_depot(caller, depot)
            return yard.free_bays(depot)

        result: list[int] = await run("free_bays", {"depot": depot}, work)
        return result

    @server.tool(name="whoami", annotations=READ)
    async def whoami() -> Caller:
        """Who this server thinks you are: your client id, your scopes, your depot, your subject and your name."""

        async def work(caller: Caller) -> Caller:
            return caller

        result: Caller = await run("whoami", {}, work)
        return result


def stale(proposal: Proposal) -> str:
    """The answer to a decision on a proposal whose booking has changed since it was made."""
    return f"{proposal.booking_id} has changed since {proposal.proposal_id} was made. Propose the move again."


def not_found(proposal_id: str) -> str:
    """The same answer for a proposal that does not exist and one at another depot, so neither says the other
    depot's proposals exist."""
    return f"No proposal {proposal_id} at your depot. Call waiting to see the proposals at your depot."


def carry_out(yard: Yard, proposal: Proposal) -> Booking:
    """Make the change a proposal describes: the booking moves to proposal.to_bay and its version goes up by one.
    The proposal's status becomes "done". Returns the booking. A proposal made on an older version of the booking
    (it has moved since) raises ToolError, and nothing changes: a decision on old facts must not undo a newer move."""
    booking = yard.bookings[proposal.booking_id]
    if booking.version != proposal.booking_version:
        raise ToolError(stale(proposal))
    booking.bay = proposal.to_bay
    booking.version += 1
    proposal.status = "done"
    return booking


def decide(yard: Yard, proposal_id: str, decision: Decision, caller: Caller, at: float = 0.0) -> Proposal:
    """A supervisor's decision on one proposal, made at time `at`, checked in this order:

    1. require_scope(caller, "dock:approve").
    2. A named person: a caller with no name raises
       Refused("A decision needs a named person. Sign in as yourself, not as a program.").
    3. An unknown proposal raises ToolError(not_found(id)), and one at another depot than the caller's raises
       Refused(not_found(id)), the same words, so a caller cannot learn that another depot's proposal exists.
    4. require_depot(caller, the depot of the proposal's booking), for a caller with no depot.
    5. The caller's subject is the proposal's proposer, whatever program either of them used:
       Refused("You proposed <id>; another person decides it.").
    6. A proposal that is not "waiting": ToolError("<id> is already <status>.").
    7. require_scope(caller, proposal.needs): after an escalation (step 4.4) only the regional transport manager.
    8. A proposal at or past its decide_by, the moment the deadline check passes it on: ToolError("<id> passed its
       deadline; the deadline check passes it on.").
    9. An approval of a proposal whose booking has moved since: ToolError(stale(proposal)), and nothing changes.
    Then "reject" sets the status to "rejected"; "approve" calls carry_out. Either way decided_by is the caller's
    name, decider the caller's subject and decided_at `at`.
    """
    require_scope(caller, "dock:approve")
    if not caller.name:
        raise Refused("A decision needs a named person. Sign in as yourself, not as a program.")
    proposal = yard.proposals.get(proposal_id)
    if proposal is None:
        raise ToolError(not_found(proposal_id))
    depot = yard.bookings[proposal.booking_id].depot
    if caller.depot is not None and caller.depot != depot:
        raise Refused(not_found(proposal_id))
    require_depot(caller, depot)
    if caller.subject == proposal.proposer:
        raise Refused(f"You proposed {proposal_id}; another person decides it.")
    if proposal.status != "waiting":
        raise ToolError(f"{proposal_id} is already {proposal.status}.")
    require_scope(caller, proposal.needs)
    if proposal.decide_by is not None and at >= proposal.decide_by:
        raise ToolError(f"{proposal_id} passed its deadline; the deadline check passes it on.")
    if decision == "approve" and yard.bookings[proposal.booking_id].version != proposal.booking_version:
        raise ToolError(stale(proposal))
    proposal.decided_by = caller.name
    proposal.decider = caller.subject
    proposal.decided_at = at
    if decision == "reject":
        proposal.status = "rejected"
    else:
        carry_out(yard, proposal)
    return proposal


def make_dock_server(yard: Yard, audit: AuditLog, now: Callable[[], float] = time.time) -> MCPServer:
    """The "acme-dock" server, version "1.7.0": free_bays and whoami (add_module_2_tools, given `run`), and three
    tools, one per tier, all five run through run = guard(audit, now), so every call writes one audit line:

    - propose_move(booking_id, bay) -> ProposalView, DRAFT: require_scope "dock:propose", require_depot of the
      booking (DEPOT_OF the middle of its id), then propose() with the caller's client_id as proposed_by, the
      caller's subject as proposer, at now().
    - waiting(depot) -> list[ProposalView], READ: require_scope "dock:approve", require_depot; the proposals at that
      depot whose status is "waiting", in id order.
    - decide(proposal_id, decision) -> ProposalView, ACT: decide() for the current caller, at now().
    """
    server = MCPServer("acme-dock", version="1.7.0", log_level="WARNING")
    run = guard(audit, now)
    add_module_2_tools(server, yard, run)

    @server.tool(name="propose_move", annotations=DRAFT)
    async def propose_move(booking_id: BookingId, bay: BayNumber) -> ProposalView:
        """Propose moving a booking at your depot to another bay. It changes nothing until a supervisor approves it."""

        async def work(caller: Caller) -> ProposalView:
            require_scope(caller, "dock:propose")
            require_depot(caller, DEPOT_OF[booking_id.split("-")[1]])
            return view(yard, propose(yard, booking_id, bay, caller.client_id, caller.subject, at=now()))

        result: ProposalView = await run("propose_move", {"booking_id": booking_id, "bay": bay}, work)
        return result

    @server.tool(name="waiting", annotations=READ)
    async def waiting(depot: DepotId) -> list[ProposalView]:
        """The proposals at your depot that wait for a supervisor's decision."""

        async def work(caller: Caller) -> list[ProposalView]:
            require_scope(caller, "dock:approve")
            require_depot(caller, depot)
            here = [p for p in yard.proposals.values() if yard.bookings[p.booking_id].depot == depot]
            return [view(yard, p) for p in sorted(here, key=lambda p: p.proposal_id) if p.status == "waiting"]

        result: list[ProposalView] = await run("waiting", {"depot": depot}, work)
        return result

    @server.tool(name="decide", annotations=ACT)
    async def decide_tool(proposal_id: ProposalId, decision: Decision) -> ProposalView:
        """Approve or reject a proposal, as the supervisor of its depot. Approving moves the booking at once."""

        async def work(caller: Caller) -> ProposalView:
            return view(yard, decide(yard, proposal_id, decision, caller, now()))

        result: ProposalView = await run("decide", {"proposal_id": proposal_id, "decision": decision}, work)
        return result

    return server


def signed_in(client_id: str, scopes: str, depot: str, subject: str, name: str | None = None) -> None:
    """Set the signed-in caller for what follows, where the SDK's sign-in puts it: the program (client_id), who
    signed in (subject, the token's "sub") and a person's name. Given, for tests and the demo."""
    claims = {"depot": depot, "sub": subject, **({"name": name} if name else {})}
    access = AccessToken(token="t", client_id=client_id, scopes=scopes.split(), subject=subject, claims=claims)
    auth_context_var.set(AuthenticatedUser(access))


def in_process(server: MCPServer) -> McpSdkServerConfig:
    """The Agent SDK's config for an MCP server that runs in this program. The SDK takes a low-level
    `mcp.server.Server`; mcp 2.4.1's MCPServer keeps one in `_lowlevel_server`, a private name that
    tests/test_sdk.py pins, so an upgrade that renames it fails a test rather than a lesson."""
    return {"type": "sdk", "name": server.name, "instance": server._lowlevel_server}
