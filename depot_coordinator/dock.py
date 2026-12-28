"""The dock yard of Modules 1 and 2, given, with what Module 4 needs: a version on each booking, and proposals that
wait for a decision.

Acme Freight is an invented haulier. DEP-MID is the Midlands hub and DEP-NW the North West hub; every booking, lorry,
driver and person is made up.
"""

from dataclasses import dataclass, field
from typing import Annotated, Literal

from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import BaseModel, ConfigDict, Field

BAYS = range(1, 9)
DepotId = Annotated[
    Literal["DEP-MID", "DEP-NW"],
    Field(description="The depot: DEP-MID (the Midlands hub) or DEP-NW (the North West hub)."),
]
BookingId = Annotated[str, Field(pattern=r"^BK-(MID|NW)-\d{3}$", description="A booking id, such as BK-MID-004.")]
ProposalId = Annotated[str, Field(pattern=r"^PR-\d{4,}$", description="A proposal id, such as PR-0001.")]
BayNumber = Annotated[int, Field(ge=1, le=8, description="A bay number, from 1 to 8.")]
READ = ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False)
DRAFT = ToolAnnotations(read_only_hint=False, destructive_hint=False, idempotent_hint=False, open_world_hint=False)
# The act tier: it changes a booking, which overwrites where a lorry goes.
ACT = ToolAnnotations(read_only_hint=False, destructive_hint=True, idempotent_hint=False, open_world_hint=False)

Status = Literal["waiting", "approved", "rejected", "done", "expired"]


@dataclass
class Booking:
    booking_id: str
    depot: str
    bay: int
    vehicle: str
    arrives: str
    driver: str  # personal data that no tool result needs
    version: int = 1  # one more every time the booking changes


@dataclass
class Proposal:
    """A change that waits for a decision. Who proposed and who decided are each kept twice: the program (its client
    id) and the person (the "sub" claim of their token, the identity provider's id for them, such as emp-2214)."""

    proposal_id: str
    booking_id: str
    from_bay: int
    to_bay: int
    proposed_by: str  # the client id of the program that proposed, such as acme-coordinator
    booking_version: int  # the booking's version when the proposal was made
    proposer: str = ""  # the subject of the person or program that proposed
    status: Status = "waiting"
    decided_by: str | None = None  # the deciding person's name, for display
    decider: str | None = None  # the deciding person's subject, for the record and the four-eyes rule
    decided_at: float | None = None  # seconds since 1 January 1970
    proposed_at: float = 0.0  # seconds since 1 January 1970
    # Who may decide, and until when. Every way to decide checks both. Step 4.4 sets them: decide_by when a
    # proposal's run starts, and, when nobody decides in time, needs becomes the regional scope with a new decide_by.
    needs: str = "dock:approve"  # the scope a decider must hold
    decide_by: float | None = None  # no decision counts after this time; None means no deadline


@dataclass
class Yard:
    bookings: dict[str, Booking]
    proposals: dict[str, Proposal] = field(default_factory=dict)

    def at(self, depot: str) -> list[Booking]:
        return sorted((b for b in self.bookings.values() if b.depot == depot), key=lambda b: (b.bay, b.arrives))

    def free_bays(self, depot: str) -> list[int]:
        taken = {b.bay for b in self.at(depot)}
        return [bay for bay in BAYS if bay not in taken]


class ProposalView(BaseModel):
    """A proposal as a tool shows it."""

    model_config = ConfigDict(extra="forbid")
    proposal_id: str
    booking_id: str
    vehicle: str
    from_bay: int
    to_bay: int
    proposed_by: str
    status: Status
    decided_by: str | None


def view(yard: Yard, proposal: Proposal) -> ProposalView:
    booking = yard.bookings[proposal.booking_id]
    return ProposalView(
        proposal_id=proposal.proposal_id,
        booking_id=proposal.booking_id,
        vehicle=booking.vehicle,
        from_bay=proposal.from_bay,
        to_bay=proposal.to_bay,
        proposed_by=proposal.proposed_by,
        status=proposal.status,
        decided_by=proposal.decided_by,
    )


def propose(yard: Yard, booking_id: str, bay: int, proposed_by: str, proposer: str = "", at: float = 0.0) -> Proposal:
    """Record a proposal and change nothing else, as in Modules 1 and 2. `proposer` is the caller's subject."""
    booking = yard.bookings.get(booking_id)
    if booking is None:
        raise ToolError(f"No booking {booking_id} today. Check the booking id and propose again.")
    if booking.bay == bay:
        raise ToolError(f"{booking_id} is already at bay {bay}. Choose another bay.")
    proposal_id = f"PR-{len(yard.proposals) + 1:04d}"
    proposal = Proposal(
        proposal_id,
        booking_id,
        booking.bay,
        bay,
        proposed_by,
        booking.version,
        proposer=proposer or proposed_by,
        proposed_at=at,
    )
    yard.proposals[proposal_id] = proposal
    return proposal


DRIVERS = ("J. Okafor", "M. Lewis", "P. Novak", "S. Iqbal", "R. Evans", "T. Byrne")
TODAY = [(1, 4, "06:00"), (2, 2, "06:20"), (3, 4, "06:40"), (4, 7, "07:00"), (5, 1, "07:20"), (6, 3, "07:40")]
TODAY += [(7, 4, "08:00"), (8, 5, "08:20")]


def sample_yard() -> Yard:
    """A fresh yard: eight bookings at each depot. Bays 6 and 8 are free at both."""
    bookings = {}
    for depot, offset in (("DEP-MID", 100), ("DEP-NW", 200)):
        for number, bay, arrives in TODAY:
            booking_id = f"BK-{depot[4:]}-{number:03d}"
            driver = DRIVERS[(number + offset // 100) % len(DRIVERS)]
            bookings[booking_id] = Booking(booking_id, depot, bay, f"ACME-{offset + number:03d}", arrives, driver)
    return Yard(bookings)
