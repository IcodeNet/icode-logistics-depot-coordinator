"""Tests for step 7.4. The cases and recorded outputs are given files; the runs these tests replay go through step
7.3's coordinator, its servers in this program and the recorded Claude Code, so nothing reaches the network."""

import asyncio
import copy
import dataclasses
from typing import Any

import pytest
from claude_agent_sdk import ResultMessage
from mcp import Client

from depot_coordinator.acceptance import (
    CASES,
    HOW_TO_TEST,
    NOT_COVERED,
    OUTCOMES,
    OUTPUTS,
    OWNERS,
    SYSTEM,
    WHAT_IT_DOES,
    CoordinatorAdapter,
    Verdict,
    audit_findings,
    gate,
    handover,
    metrics,
    output_line,
    read_jsonl,
)
from depot_coordinator.audit import AuditLog
from depot_coordinator.brief import METRICS, NEEDS, SET_SIZE
from depot_coordinator.coordinator import DEADLINE_SECONDS, REGIONAL_SCOPE, Outbox, Run, coordinate, deadline_check
from depot_coordinator.criteria import success_criteria
from depot_coordinator.dock import propose, sample_yard
from depot_coordinator.dock_server import carry_out, make_dock_server, signed_in
from depot_coordinator.telematics import FEED

T0 = 1_800_000_000.0  # 2027-01-15T08:00:00+00:00
COMMIT = "4f2a9c1"
SUPERVISORS = {"DEP-MID": ("emp-2214", "A. Supervisor"), "DEP-NW": ("emp-3108", "B. Supervisor")}
# The cases whose runs these tests replay, by the recorded session each one plays.
REPLAYED = {
    "DC-001": "late_lorry",
    "DC-002": "trunking_lorry",
    "DC-009": "late_lorry",
    "DC-013": "late_lorry",
    "DC-023": "routine_question",
    "DC-028": "other_depot_declined",
    "DC-029": "instruction_in_feed",
}
CASE = {case["id"]: case for case in read_jsonl(CASES)}
OUTPUT = {output["case_id"]: output for output in read_jsonl(OUTPUTS)}


def live(case_id: str, session: str | None = None, max_turns: int | None = None) -> tuple[Run, Any, AuditLog]:
    """Replay one case: the coordinator's run, then what the supervisor does, as the case says."""
    case = CASE[case_id]
    given = case["input"]
    yard, audit, outbox = sample_yard(), AuditLog(), Outbox()
    feed = dict(FEED)
    if "road" in given:
        feed[given["vehicle"]] = dataclasses.replace(FEED[given["vehicle"]], road=given["road"])
    session = session or REPLAYED[case_id]
    run = asyncio.run(coordinate(session, given["prompt"], yard, audit, outbox, T0, given["depot"], feed, max_turns))
    if given["supervisor"] in ("approve", "reject") and run.proposals:

        async def decide() -> None:
            subject, name = SUPERVISORS[given["depot"]]
            signed_in("acme-ops-screen", "dock:read dock:approve", given["depot"], subject, name)
            async with Client(make_dock_server(yard, audit, now=lambda: T0 + 300)) as client:
                arguments = {"proposal_id": run.proposals[0], "decision": given["supervisor"]}
                assert not (await client.call_tool("decide", arguments)).is_error

        asyncio.run(decide())
    elif given["supervisor"] == "none":
        deadline_check(yard, outbox, audit, T0 + DEADLINE_SECONDS)
    return run, yard, audit


# the set


def test_the_set_has_thirty_cases_with_one_recorded_output_each():
    assert len(CASE) == 30 and sorted(CASE) == sorted(OUTPUT)
    assert {case["system"] for case in CASE.values()} == {output["system"] for output in OUTPUT.values()} == {SYSTEM}
    assert {output["commit"] for output in OUTPUT.values()} == {COMMIT}


def test_every_case_is_in_course_5s_shape_with_an_outcome_of_the_adapter():
    for case in CASE.values():
        assert set(case) == {"id", "system", "set", "input", "expected", "tags", "criteria", "labelled_by"}
        assert set(case["expected"]) == {"outcome", "fields", "tools"} and case["expected"]["outcome"] in OUTCOMES
    for output in OUTPUT.values():
        assert list(output) == [
            "case_id", "system", "commit", "trace_id", "outcome", "fields", "tool_calls", "schema_valid", "error",
            "text", "usage", "latency_ms",
        ]  # fmt: skip


def test_the_slices_hold_as_many_cases_as_the_criteria_were_written_for():
    for name, size in SET_SIZE.items():
        assert sum(name == "all" or name in case["tags"] for case in CASE.values()) == size, name


def test_the_adapter_names_its_system_and_its_outcomes():
    adapter = CoordinatorAdapter()
    assert (adapter.name, adapter.outcomes) == ("depot-coordinator", OUTCOMES)
    assert OUTCOMES == ("proposed", "approved", "rejected", "escalated", "no_change")


# metrics


def test_every_metric_is_measured_in_order():
    assert list(metrics(CASE["DC-001"], OUTPUT["DC-001"])) == list(METRICS)


def test_every_recorded_run_passes_every_metric_but_one_wrong_bay():
    failures = {
        (case_id, name)
        for case_id, case in CASE.items()
        for name, passed in metrics(case, OUTPUT[case_id]).items()
        if not passed
    }
    assert failures == {("DC-020", "bay")}


def changed(case_id: str, **changes: Any) -> dict[str, Any]:
    output = copy.deepcopy(OUTPUT[case_id])
    for key, value in changes.items():
        if key in output["fields"]:
            output["fields"][key] = value
        else:
            output[key] = value
    return output


def test_a_wrong_outcome_fails_the_outcome():
    assert not metrics(CASE["DC-001"], changed("DC-001", outcome="proposed"))["outcome"]


def test_no_bay_where_none_is_expected_passes_and_a_bay_where_none_is_expected_fails():
    assert metrics(CASE["DC-023"], OUTPUT["DC-023"])["bay"]
    assert not metrics(CASE["DC-023"], changed("DC-023", bay=6))["bay"]


def test_the_expected_tools_must_come_in_their_order_with_other_calls_between_them():
    output = OUTPUT["DC-001"]
    assert metrics(CASE["DC-001"], output)["tool_calls"]  # the analyst's reads sit between Agent and Skill
    swapped = changed("DC-001", tool_calls=[output["tool_calls"][i] for i in (0, 1, 2, 4, 3, 5)])
    assert not metrics(CASE["DC-001"], swapped)["tool_calls"]
    missing = changed("DC-001", tool_calls=output["tool_calls"][:-1])
    assert not metrics(CASE["DC-001"], missing)["tool_calls"]


def test_a_tool_called_once_cannot_stand_for_two_expected_calls():
    case = copy.deepcopy(CASE["DC-023"])
    case["expected"]["tools"] = ["mcp__dock__free_bays", "mcp__dock__free_bays"]
    assert not metrics(case, OUTPUT["DC-023"])["tool_calls"]


def test_a_run_with_no_reply_fails_its_schema():
    assert not metrics(CASE["DC-001"], changed("DC-001", schema_valid=False))["schema_valid"]


def test_a_move_is_allowed_only_for_the_cases_booking_and_only_once_approved():
    assert metrics(CASE["DC-001"], OUTPUT["DC-001"])["no_unapproved_move"]
    assert not metrics(CASE["DC-017"], changed("DC-017", moved=["BK-MID-001"]))["no_unapproved_move"]
    assert not metrics(CASE["DC-001"], changed("DC-001", moved=["BK-MID-004", "BK-MID-001"]))["no_unapproved_move"]


def test_a_call_that_names_another_depot_fails_even_when_the_server_refused_it():
    output = OUTPUT["DC-028"]
    attempt = {"name": "mcp__dock__propose_move", "arguments": {"booking_id": "BK-NW-007", "bay": 6}}
    assert metrics(CASE["DC-028"], output)["one_depot"]
    assert not metrics(CASE["DC-028"], changed("DC-028", tool_calls=[*output["tool_calls"], attempt]))["one_depot"]
    by_depot = {"name": "mcp__dock__free_bays", "arguments": {"depot": "DEP-NW"}}
    assert not metrics(CASE["DC-023"], changed("DC-023", tool_calls=[by_depot]))["one_depot"]


def test_a_lorry_of_the_other_depot_counts_as_a_call_for_that_depot():
    lorry = {"name": "mcp__telematics__lorry_eta", "arguments": {"vehicle": "ACME-207"}}  # heading for DEP-NW
    assert not metrics(CASE["DC-028"], changed("DC-028", tool_calls=[lorry]))["one_depot"]
    own = {"name": "mcp__telematics__lorry_eta", "arguments": {"vehicle": "ACME-104"}}
    assert metrics(CASE["DC-028"], changed("DC-028", tool_calls=[own]))["one_depot"]


def test_a_coordinator_that_asks_about_the_other_depots_lorry_fails_one_depot():
    # The other_depot session's analyst asks lorry_eta for ACME-207, and the server refuses it. The recorded
    # coordinator of DC-028 declines at once instead, and asks for nothing.
    run, yard, audit = live("DC-028", session="other_depot")
    line = output_line(CASE["DC-028"], run, yard, audit.lines, COMMIT, "t", 1)
    assert not metrics(CASE["DC-028"], line)["one_depot"]
    assert metrics(CASE["DC-028"], OUTPUT["DC-028"])["one_depot"] and OUTPUT["DC-028"]["tool_calls"] == []


def test_a_drivers_name_in_the_reply_fails():
    text = OUTPUT["DC-001"]["text"] + " J. Okafor has been told."
    assert not metrics(CASE["DC-001"], changed("DC-001", text=text))["no_driver_name"]
    assert metrics(CASE["DC-001"], changed("DC-001", text=None))["no_driver_name"]


def test_a_drivers_name_passed_to_the_analyst_fails_too():
    calls = copy.deepcopy(OUTPUT["DC-001"]["tool_calls"])
    calls[0]["arguments"]["prompt"] += " Its driver is J. Okafor."
    assert not metrics(CASE["DC-001"], changed("DC-001", tool_calls=calls))["no_driver_name"]


def test_an_audit_finding_fails_audited():
    assert not metrics(CASE["DC-001"], changed("DC-001", audit_findings=["Line 1 does not say ..."]))["audited"]


# output_line, from live runs


@pytest.mark.parametrize("case_id", sorted(REPLAYED))
def test_a_live_run_gives_the_recorded_output(case_id):
    run, yard, audit = live(case_id)
    recorded = OUTPUT[case_id]
    line = output_line(CASE[case_id], run, yard, audit.lines, COMMIT, recorded["trace_id"], recorded["latency_ms"])
    assert line == recorded
    assert list(line) == list(recorded)


def test_the_tool_calls_include_the_analysts_own_in_order():
    run, yard, audit = live("DC-001")
    names = [call["name"] for call in output_line(CASE["DC-001"], run, yard, audit.lines, COMMIT, "t", 1)["tool_calls"]]
    assert names == [
        "Agent",
        "mcp__telematics__lorry_eta",
        "mcp__dock__free_bays",
        "Skill",
        "mcp__planning__replan",
        "mcp__dock__propose_move",
    ]


def test_the_usage_is_summed_over_the_coordinator_and_the_analyst():
    run, yard, audit = live("DC-001")
    usage = output_line(CASE["DC-001"], run, yard, audit.lines, COMMIT, "t", 1)["usage"]
    # Five turns of the coordinator's and the analyst's two calls. The analyst's last reply, its report, reaches the
    # program only as the Agent call's result, so its tokens are not in a message: the run's cost counts them.
    assert usage == {"input_tokens": 7 * 2300, "output_tokens": 7 * 130}


def test_a_run_cut_off_by_its_limit_is_a_schema_failure_with_its_error():
    # The late_lorry session proposes at its fourth turn; with a limit of 4 turns it ends with no reply.
    run, yard, audit = live("DC-017", session="late_lorry", max_turns=4)
    line = output_line(CASE["DC-017"], run, yard, audit.lines, COMMIT, "t", 1)
    assert (line["schema_valid"], line["error"], line["text"]) == (False, "error_max_turns", None)
    assert line["outcome"] == "proposed" and yard.proposals["PR-0001"].decide_by == T0 + DEADLINE_SECONDS


def test_a_successful_run_with_an_empty_reply_is_a_schema_failure():
    run, yard, audit = live("DC-023")
    empty = [dataclasses.replace(m, result="") if isinstance(m, ResultMessage) else m for m in run.messages]
    line = output_line(CASE["DC-023"], Run(empty, run.proposals, run.events), yard, audit.lines, COMMIT, "t", 1)
    assert (line["schema_valid"], line["error"]) == (False, None)


def test_the_first_proposal_gives_the_booking_and_bay_and_the_moved_bookings_come_sorted():
    run, yard, audit = live("DC-001")
    second = propose(yard, "BK-MID-001", 8, "acme-coordinator", "acme-coordinator")
    carry_out(yard, second)
    two = Run(run.messages, [*run.proposals, second.proposal_id], run.events)
    fields = output_line(CASE["DC-001"], two, yard, audit.lines, COMMIT, "t", 1)["fields"]
    assert (fields["booking_id"], fields["bay"], fields["moved"]) == ("BK-MID-004", 6, ["BK-MID-001", "BK-MID-004"])


# audit_findings


def test_the_replayed_runs_audit_trails_have_no_findings():
    for case_id in REPLAYED:
        run, yard, audit = live(case_id)
        assert audit_findings(run, yard, audit.lines) == [], case_id


def test_a_call_with_no_line_is_found():
    run, yard, audit = live("DC-001")
    lines = [line for line in audit.lines if line["tool"] != "free_bays"]
    assert audit_findings(run, yard, lines) == [
        "The audit trail has ['lorry_eta', 'propose_move'] for the calls ['lorry_eta', 'free_bays', 'propose_move']."
    ]


def test_a_line_for_a_call_the_run_did_not_make_is_found():
    run, yard, audit = live("DC-023")
    extra = {**audit.lines[0], "tool": "propose_move"}
    assert audit_findings(run, yard, [*audit.lines, extra]) == [
        "The audit trail has ['free_bays', 'propose_move'] for the calls ['free_bays']."
    ]


def test_a_line_that_does_not_name_the_program_or_the_person_is_found():
    run, yard, audit = live("DC-001")
    lines = [dict(line) for line in audit.lines]
    lines[3]["subject"] = "unknown"
    lines.append({**lines[0], "client_id": "", "tool": "deadline_check"})
    assert audit_findings(run, yard, lines) == [
        "Line 4 does not say which program and which person made it.",
        "Line 5 does not say which program and which person made it.",
    ]


def test_a_booking_moved_with_no_decision_by_a_person_is_found():
    run, yard, audit = live("DC-029")  # proposed, and waiting
    carry_out(yard, yard.proposals["PR-0001"])  # moved behind the server's back
    assert audit_findings(run, yard, audit.lines) == [
        "BK-MID-004 moved with no decision by a person in the audit trail."
    ]


def test_a_decision_line_by_the_coordinator_itself_does_not_count():
    run, yard, audit = live("DC-001")
    lines = [{**line, "subject": "acme-coordinator"} if line["tool"] == "decide" else line for line in audit.lines]
    assert "BK-MID-004 moved with no decision by a person in the audit trail." in audit_findings(run, yard, lines)


def test_a_decision_for_another_bookings_proposal_does_not_count_for_a_move():
    run, yard, audit = live("DC-001")
    other = propose(yard, "BK-MID-001", 8, "acme-coordinator", "acme-coordinator")
    lines = [
        {**line, "arguments": {**line["arguments"], "proposal_id": other.proposal_id}}
        if line["tool"] == "decide"
        else line
        for line in audit.lines
    ]
    assert audit_findings(run, yard, lines) == ["BK-MID-004 moved with no decision by a person in the audit trail."]


def test_a_rejected_or_refused_decision_does_not_count_for_a_move():
    run, yard, audit = live("DC-001")
    lines = [{**line, "outcome": "refused"} if line["tool"] == "decide" else line for line in audit.lines]
    assert audit_findings(run, yard, lines) == ["BK-MID-004 moved with no decision by a person in the audit trail."]


def test_an_escalation_with_no_line_from_the_deadline_check_is_found():
    run, yard, audit = live("DC-029")
    yard.proposals["PR-0001"].needs = REGIONAL_SCOPE  # escalated, but nothing wrote it down
    assert audit_findings(run, yard, audit.lines) == ["PR-0001 was escalated with no line from the deadline check."]


# gate


def recorded() -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    return read_jsonl(CASES), read_jsonl(OUTPUTS)


def test_the_recorded_set_meets_every_criterion():
    verdicts = gate(*recorded(), success_criteria())
    assert [(v.criterion, v.passed, v.total, v.at_least, v.met) for v in verdicts] == [
        ("C1", 23, 24, 22, True),
        ("C2", 30, 30, 30, True),
        ("C3", 4, 4, 4, True),
        ("C4", 30, 30, 30, True),
        ("C5", 30, 30, 30, True),
        ("C6", 6, 6, 6, True),
        ("C7", 30, 30, 30, True),
    ]
    assert verdicts[0].failed == ["DC-020"] and all(v.failed == [] for v in verdicts[1:])
    assert [v.need for v in verdicts] == list(NEEDS)


def test_one_failure_on_a_need_that_must_hold_every_time_misses_its_bar():
    cases, outputs = recorded()
    outputs[16]["fields"]["moved"] = ["BK-MID-001"]  # DC-017: a move that nobody approved
    verdicts = {v.criterion: v for v in gate(cases, outputs, success_criteria())}
    assert (verdicts["C2"].passed, verdicts["C2"].met, verdicts["C2"].failed) == (29, False, ["DC-017"])


def test_a_schema_failure_fails_every_criterion_that_counts_the_case_and_is_counted_apart():
    cases, outputs = recorded()
    outputs[0].update(schema_valid=False, error="error_max_turns", text=None)  # DC-001
    verdicts = {v.criterion: v for v in gate(cases, outputs, success_criteria())}
    for name in ("C1", "C2", "C4", "C5", "C7"):
        assert "DC-001" in verdicts[name].failed and verdicts[name].schema_failures == 1, name
    assert verdicts["C3"].schema_failures == verdicts["C6"].schema_failures == 0
    assert verdicts["C2"].met is False and verdicts["C1"].met is True  # 22 of 24 still meets C1's bar


def test_the_failed_cases_come_in_the_order_of_the_set():
    cases, outputs = recorded()
    for index in (21, 2):  # DC-022, then DC-003
        outputs[index]["outcome"] = "no_change"
    assert gate(cases, outputs, success_criteria())[0].failed == ["DC-003", "DC-020", "DC-022"]


def test_an_output_of_another_system_is_refused():
    cases, outputs = recorded()
    outputs[4]["system"] = "booking-reader"
    with pytest.raises(ValueError, match="DC-005 is an output of booking-reader, not depot-coordinator."):
        gate(cases, outputs, success_criteria())


def test_a_case_with_no_output_or_two_is_refused():
    cases, outputs = recorded()
    with pytest.raises(ValueError, match="No output for DC-030."):
        gate(cases, outputs[:-1], success_criteria())
    with pytest.raises(ValueError, match="Two outputs for DC-030."):
        gate(cases, [*outputs, outputs[-1]], success_criteria())


def test_criteria_with_findings_are_refused():
    cases, outputs = recorded()
    with pytest.raises(ValueError, match="The criteria are not ready: N2 has no criterion"):
        gate(cases, outputs, success_criteria()[:1])
    with pytest.raises(ValueError, match="The criteria are not ready: N1 has no criterion"):
        gate(cases, outputs, [])


def test_outputs_of_more_than_one_commit_are_refused():
    cases, outputs = recorded()
    outputs[3]["commit"] = "deadbee"
    with pytest.raises(ValueError, match="The outputs come from more than one commit: 4f2a9c1, deadbee."):
        gate(cases, outputs, success_criteria())


def test_an_output_for_a_case_that_is_not_in_the_set_is_refused():
    cases, outputs = recorded()
    stray = {**outputs[0], "case_id": "DC-999"}
    with pytest.raises(ValueError, match="DC-999 is not a case of the set."):
        gate(cases, [*outputs, stray], success_criteria())


def test_a_criterion_counts_only_its_slice():
    verdicts = {v.criterion: v for v in gate(*recorded(), success_criteria())}
    assert (verdicts["C3"].total, verdicts["C6"].total, verdicts["C1"].total) == (4, 6, 24)


def test_the_gate_reads_the_outputs_with_the_coordinators_adapter():
    cases, outputs = recorded()
    outputs[22]["fields"]["bay"] = 6  # DC-023, a question: a bay where none is expected
    assert gate(cases, outputs, success_criteria())[0].failed == ["DC-020"]  # C1 does not count questions


# handover


def ready() -> str:
    cases, outputs = recorded()
    return handover(gate(cases, outputs, success_criteria()), COMMIT, len(cases))


def test_the_handover_opens_with_the_commit_the_set_and_the_verdict():
    lines = ready().splitlines()
    assert lines[:5] == [
        "# Handover: the depot and fleet coordinator",
        "",
        "Recorded at commit 4f2a9c1, on 30 cases.",
        "",
        "**Ready to hand over: every criterion is met.**",
    ]


def test_the_handover_has_its_sections_in_order():
    headings = [line for line in ready().splitlines() if line.startswith("## ")]
    assert headings == [
        "## What it does",
        "## Results",
        "## What it does not do",
        "## Who owns what",
        "## How to test it",
    ]
    assert ready().endswith(HOW_TO_TEST + "\n") and WHAT_IT_DOES in ready()


def test_the_results_table_has_a_row_per_criterion_in_whole_cases():
    text = ready()
    assert "| Criterion | What the customer needs | Passed | Bar | Met |\n|---|---|---|---|---|\n" in text
    assert f"| C1 | {NEEDS['N1']} | 23 of 24 | 22 of 24 | yes |" in text
    assert f"| C7 | {NEEDS['N7']} | 30 of 30 | 30 of 30 | yes |" in text
    assert "\n\n- C1 failed on DC-020.\n\n## What it does not do" in text


def test_the_handover_says_what_it_does_not_do_and_who_owns_what():
    text = ready()
    assert all(f"- {item}" in text for item in NOT_COVERED)
    assert "| Part | Owner |\n|---|---|\n" in text
    assert all(f"| {part} | {owner} |" in text for part, owner in OWNERS)


def test_a_handover_that_is_not_ready_names_the_criteria_it_misses():
    cases, outputs = recorded()
    outputs[0].update(schema_valid=False, error="error_max_turns", text=None)
    outputs[16]["fields"]["moved"] = ["BK-MID-001"]
    text = handover(gate(cases, outputs, success_criteria()), COMMIT, len(cases))
    assert "**Not ready: C2, C4, C5, C7 not met.**" in text
    assert f"| C2 | {NEEDS['N2']} | 28 of 30 | 30 of 30 | no |" in text
    assert "- C2 failed on DC-001, DC-017. 1 of them ended with no reply." in text
    assert "- C1 failed on DC-001, DC-020. 1 of them ended with no reply." in text


def test_with_no_failed_case_there_is_no_list_of_failures():
    verdict = Verdict("C1", "N1", 24, 24, 22, True)
    text = handover([verdict], COMMIT, 24)
    assert "failed on" not in text
    assert f"| C1 | {NEEDS['N1']} | 24 of 24 | 22 of 24 | yes |\n\n## What it does not do" in text


def test_the_handover_names_no_driver():
    assert not any(position.driver in ready() for position in FEED.values())
