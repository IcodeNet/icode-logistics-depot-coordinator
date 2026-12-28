"""Step 7.1's bookings at risk this morning: the bookings whose lorry will miss its slot, from the yard and the
telematics feed. Everything runs offline: the yard and the feed are given and invented. Run it with
`python -m depot_coordinator.at_risk`.
"""

from collections.abc import Mapping
from dataclasses import dataclass

from depot_coordinator.brief import GRACE_MINUTES
from depot_coordinator.dock import Yard, sample_yard
from depot_coordinator.telematics import FEED, Position


@dataclass(frozen=True)
class AtRisk:
    """A booking whose lorry will miss its slot: when it is booked, when the feed expects it, and by how much."""

    booking_id: str
    vehicle: str
    bay: int
    booked: str  # HH:MM
    expected: str  # HH:MM
    minutes_late: int


def minutes(clock: str) -> int:
    """Minutes since midnight of an "HH:MM" time. Given."""
    hours, _, mins = clock.partition(":")
    return int(hours) * 60 + int(mins)


def at_risk(yard: Yard, feed: Mapping[str, Position], depot: str) -> list[AtRisk]:
    """The bookings at `depot` whose lorry will miss its slot, sorted by booked time, then booking id.

    A booking is at risk when its vehicle is on the feed, heading for this depot, and expected more than
    GRACE_MINUTES after the booked time (booking.arrives). Work out the minutes late from the two times; a lorry
    exactly GRACE_MINUTES late keeps its slot. A lorry that is not on the feed is not on the road, and is left out.
    Times are of today, as in step 6.2: a lorry booked at 23:50 and expected at 00:30 is not seen as late.
    """
    found = []
    for booking in yard.at(depot):
        position = feed.get(booking.vehicle)
        if position is None or position.depot != depot:
            continue
        late = minutes(position.expected) - minutes(booking.arrives)
        if late > GRACE_MINUTES:
            found.append(
                AtRisk(booking.booking_id, booking.vehicle, booking.bay, booking.arrives, position.expected, late)
            )
    return sorted(found, key=lambda risk: (minutes(risk.booked), risk.booking_id))


def show() -> None:
    yard = sample_yard()
    for depot in ("DEP-MID", "DEP-NW"):
        for risk in at_risk(yard, FEED, depot):
            print(f"{depot}: {risk.booking_id} ({risk.vehicle}) booked {risk.booked}, expected {risk.expected},",
                  f"{risk.minutes_late} minutes late, at bay {risk.bay}")  # fmt: skip


if __name__ == "__main__":
    show()
