"""Tests of decide's four-eyes and named-person rules, from course 3's step 4.1 (`course/exercises/40`).

Module 7's tests, which the other files hold, use decide but do not test these two rules on their own.
"""

import pytest

from depot_coordinator.access import Caller, Refused
from depot_coordinator.dock import propose, sample_yard
from depot_coordinator.dock_server import decide

T0 = 1_800_000_000.0  # 2027-01-15T08:00:00+00:00
SUP = Caller(
    client_id="acme-ops-screen", scopes=["dock:approve"], depot="DEP-MID", subject="emp-2214", name="A. Supervisor"
)


def proposed(yard, booking_id: str = "BK-MID-004", bay: int = 6, by: str = "acme-coordinator", proposer: str = ""):
    return propose(yard, booking_id, bay, by, proposer or by)


def test_a_program_with_the_scope_but_no_name_cannot_decide():
    yard = sample_yard()
    proposed(yard)
    program = SUP.model_copy(update={"name": None, "subject": "acme-ops-screen"})
    with pytest.raises(Refused, match=r"^A decision needs a named person\. Sign in as yourself, not as a program\.$"):
        decide(yard, "PR-0001", "approve", program)
    assert yard.proposals["PR-0001"].status == "waiting"


def test_the_same_person_through_another_program_cannot_decide_their_own_proposal():
    # A. Supervisor asked the coordinator to propose for her; she then opens the supervisors' screen.
    yard = sample_yard()
    proposed(yard, by="acme-coordinator", proposer="emp-2214")
    with pytest.raises(Refused, match=r"^You proposed PR-0001; another person decides it\.$"):
        decide(yard, "PR-0001", "approve", SUP)
    assert yard.bookings["BK-MID-004"].bay == 7


def test_another_person_on_the_same_program_may_decide():
    # Two supervisors share one program, the supervisors' screen; one proposes, the other approves.
    yard = sample_yard()
    proposed(yard, by="acme-ops-screen", proposer="emp-1180")
    assert decide(yard, "PR-0001", "approve", SUP, T0).status == "done"
