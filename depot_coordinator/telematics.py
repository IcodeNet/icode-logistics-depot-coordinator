"""The recorded telematics feed of the capstone's morning, given: where each lorry on the road is now, which depot it
is heading for and when it is expected there. Invented, like every lorry and driver in the course.

Two lorries are the brief's trouble: ACME-104, held up on the M6, and ACME-207, a trunking lorry (one that runs
between the two depots) that left DEP-MID late. ACME-106 is exactly at the depot's grace limit, and the others are on
time or nearly.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Position:
    vehicle: str
    depot: str  # the depot it is heading for
    road: str  # where the lorry is, in words a supervisor reads
    expected: str  # when it is expected at that depot today, as HH:MM
    minutes_late: int  # against its booking
    driver: str  # personal data that no tool result needs


FEED = {
    "ACME-104": Position(
        "ACME-104",
        "DEP-MID",
        "M6 northbound, near junction 15",
        "07:40",
        40,
        "J. Okafor",
    ),
    "ACME-105": Position("ACME-105", "DEP-MID", "A50, near Uttoxeter", "07:20", 0, "M. Lewis"),
    "ACME-106": Position(
        "ACME-106",
        "DEP-MID",
        "M6 southbound, trunk run from DEP-NW, near junction 19",
        "07:55",
        15,
        "S. Iqbal",
    ),
    "ACME-107": Position(
        "ACME-107",
        "DEP-MID",
        "M1 southbound, near junction 24",
        "08:35",
        35,
        "R. Evans",
    ),
    "ACME-204": Position("ACME-204", "DEP-NW", "M62 westbound, near junction 10", "07:05", 5, "P. Novak"),
    "ACME-207": Position(
        "ACME-207",
        "DEP-NW",
        "M6 northbound, trunk run from DEP-MID, near junction 16",
        "08:30",
        30,
        "T. Byrne",
    ),
}
