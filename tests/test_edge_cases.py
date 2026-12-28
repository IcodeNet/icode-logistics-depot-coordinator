"""Edge cases found in review after the code left the course, each with the fix this repository makes.

The tests from the course's capstone steps are in the other files; these cover cases the recorded runs never reach.
"""

import pytest

from depot_coordinator.acceptance import CASES, OUTPUTS, audit_findings, gate, metrics, read_jsonl
from depot_coordinator.access import Caller, Refused
from depot_coordinator.audit import ToolError
from depot_coordinator.criteria import success_criteria
from depot_coordinator.dock import propose, sample_yard
from depot_coordinator.dock_server import carry_out, decide, not_found
from depot_coordinator.listing_review import property_names
from tests.test_acceptance import CASE, OUTPUT, live

MID = Caller(client_id="acme-ops-screen", scopes=["dock:approve"], depot="DEP-MID", subject="emp-2214", name="S. One")
NW = Caller(client_id="acme-ops-screen", scopes=["dock:approve"], depot="DEP-NW", subject="emp-3301", name="S. Two")

# dock server


def test_an_approval_of_a_proposal_made_before_the_booking_moved_is_refused():
    yard = sample_yard()
    first = propose(yard, "BK-MID-004", 6, "acme-coordinator", "acme-coordinator")
    second = propose(yard, "BK-MID-004", 8, "acme-coordinator", "acme-coordinator")
    decide(yard, first.proposal_id, "approve", MID)
    with pytest.raises(ToolError, match="BK-MID-004 has changed since PR-0002 was made. Propose the move again."):
        decide(yard, second.proposal_id, "approve", MID)
    assert (yard.bookings["BK-MID-004"].bay, second.status) == (6, "waiting")
    assert (second.decided_by, second.decider, second.decided_at) == (None, None, None)


def test_carry_out_on_its_own_refuses_a_proposal_made_before_the_booking_moved():
    yard = sample_yard()
    first = propose(yard, "BK-MID-004", 6, "acme-coordinator", "acme-coordinator")
    second = propose(yard, "BK-MID-004", 8, "acme-coordinator", "acme-coordinator")
    carry_out(yard, first)
    with pytest.raises(ToolError, match="BK-MID-004 has changed since PR-0002 was made. Propose the move again."):
        carry_out(yard, second)
    assert (yard.bookings["BK-MID-004"].bay, second.status) == (6, "waiting")


def test_a_decision_at_the_deadline_itself_is_refused():
    yard = sample_yard()
    proposal = propose(yard, "BK-MID-004", 6, "acme-coordinator", "acme-coordinator")
    proposal.decide_by = 900.0
    with pytest.raises(ToolError, match="passed its deadline"):
        decide(yard, proposal.proposal_id, "approve", MID, at=900.0)


def test_another_depots_proposal_gets_the_same_words_as_one_that_does_not_exist():
    yard = sample_yard()
    proposal = propose(yard, "BK-MID-004", 6, "acme-coordinator", "acme-coordinator")
    with pytest.raises(Refused) as other:
        decide(yard, proposal.proposal_id, "approve", NW)
    with pytest.raises(ToolError) as missing:
        decide(yard, "PR-0099", "approve", NW)
    assert str(other.value) == not_found("PR-0001") and str(missing.value) == not_found("PR-0099")


# acceptance


def test_a_move_counts_as_approved_only_when_the_case_records_an_approval():
    output = {**OUTPUT["DC-009"], "outcome": "approved"}  # DC-009's supervisor rejects
    output["fields"] = {**output["fields"], "moved": ["BK-MID-004"]}
    assert metrics(CASE["DC-009"], output)["no_unapproved_move"] is False


def test_the_right_bay_for_another_booking_is_not_the_right_bay():
    output = {**OUTPUT["DC-001"], "fields": {**OUTPUT["DC-001"]["fields"], "booking_id": "BK-MID-001"}}
    assert metrics(CASE["DC-001"], output)["bay"] is False


def test_a_rejection_in_the_audit_trail_is_no_evidence_for_a_move():
    run, yard, audit = live("DC-001")
    lines = [
        {**line, "arguments": {**line["arguments"], "decision": "reject"}} if line["tool"] == "decide" else line
        for line in audit.lines
    ]
    assert "BK-MID-004 moved with no decision by a person in the audit trail." in audit_findings(run, yard, lines)


def test_a_case_given_twice_is_refused_before_any_count():
    cases = read_jsonl(CASES)
    with pytest.raises(ValueError, match="Two cases DC-001."):
        gate([*cases, cases[0]], read_jsonl(OUTPUTS), success_criteria())


# listing review


def test_only_a_property_named_driver_is_found_not_the_word_in_a_description():
    schema = {"type": "object", "description": "No driver's name here.", "properties": {"lorry": {"type": "string"}}}
    nested = {"type": "object", "properties": {"crew": {"type": "object", "properties": {"driver": {}}}}}
    assert "driver" not in property_names(schema) and "driver" in property_names(nested)


def test_a_property_named_driver_inside_a_list_is_found():
    schema = {"anyOf": [{"type": "null"}, {"type": "object", "properties": {"driver": {"type": "string"}}}]}
    assert "driver" in property_names(schema)
