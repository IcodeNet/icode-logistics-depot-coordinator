"""Step 7.4: tested end to end, and handed over. About 30 recorded runs of the coordinator, in the case and output
shape of course 5's gate: an adapter that measures each run, an output line built from a live run, the audit
trail checked against what the run did, the success criteria of step 7.1 counted over the set, and a written
handover for the customer's team.

Everything runs offline: the cases and the recorded outputs are given files, and the runs that the tests replay go
through step 7.3's coordinator and the recorded Claude Code. Run it with `python -m depot_coordinator.acceptance`.
"""

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from claude_agent_sdk import AssistantMessage, ResultMessage, ToolUseBlock

from depot_coordinator.brief import METRICS, NEEDS
from depot_coordinator.coordinator import REGIONAL_SCOPE, Run, outcome_of
from depot_coordinator.criteria import Criterion, criteria_findings, meets, success_criteria
from depot_coordinator.dock import DRIVERS, Yard
from depot_coordinator.telematics import FEED

HERE = Path(__file__).parent / "data"
CASES, OUTPUTS = HERE / "cases.jsonl", HERE / "outputs.jsonl"
SYSTEM = "depot-coordinator"
# The outputs' commit, 4f2a9c1, is an invented id: it stands for the commit of the coordinator that recorded them.
OUTCOMES = ("proposed", "approved", "rejected", "escalated", "no_change")
SERVER_PREFIXES = ("mcp__telematics__", "mcp__dock__")  # the tools that reach the customer's systems
COORDINATOR_ID = "acme-coordinator"
DEPOT_OF = {"MID": "DEP-MID", "NW": "DEP-NW"}  # the middle of a booking id, such as BK-MID-004
# The parts of the handover that do not come from the results. The customer's team reads them as they are.
WHAT_IT_DOES = (
    "The coordinator watches the telematics feed for a lorry that will miss its slot, asks its delay analyst where "
    "the lorry is and which bays are free, re-plans the bay with the depot's bay-replan skill, and proposes the "
    "move to the depot's supervisors. The dock server carries out a move only when a named supervisor approves "
    "that exact change; after 15 minutes with no decision the regional transport manager is told and has 15 "
    "minutes from then to decide, after which the proposal expires. Every call to the dock and telematics servers "
    "is in the audit trail with the program and the person; the planning tool's arithmetic, which reaches no "
    "customer system, is not."
)
NOT_COVERED = (
    "It does not decide anything, and it cannot: its sign-in has no right to decide.",
    "It re-plans one booking at a time; two late lorries that want the same bay are two proposals, and the "
    "supervisor sees both.",
    "It has not run against the customer's live feed: every result here comes from recorded runs.",
    "It does not plan tomorrow's slots: a lorry that cannot unload today is handed to the supervisor.",
)
OWNERS = (
    ("The telematics and dock servers, and their scopes", "Acme Freight's IT team"),
    ("Who may approve, and the 15-minute rule", "The head of depot operations"),
    ("The bay-replan skill", "The depot supervisors, through a reviewed change"),
    ("The regression set and its bars", "The delivery team, with the head of depot operations"),
)
HOW_TO_TEST = "Run `python -m pytest -q` in the coordinator's folder: every test runs offline, at no cost."


@dataclass(frozen=True)
class Verdict:
    """One criterion over the set: how many cases passed of how many, the bar, whether it is met, how many cases
    failed their schema and which cases failed, by id."""

    criterion: str
    need: str
    passed: int
    total: int
    at_least: int
    met: bool
    schema_failures: int = 0
    failed: list[str] = field(default_factory=list)


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    """Every line of a JSON Lines file, as dicts. Given."""
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def depot_of_call(arguments: Mapping[str, Any]) -> str | None:
    """The depot a tool call names, from its depot, its vehicle (the depot the lorry is heading for, on the feed) or
    its booking id, or None. Given."""
    if "depot" in arguments:
        return str(arguments["depot"])
    if "vehicle" in arguments:
        position = FEED.get(str(arguments["vehicle"]))
        return position.depot if position else None
    booking = str(arguments.get("booking_id", ""))
    parts = booking.split("-")
    return DEPOT_OF.get(parts[1]) if len(parts) == 3 else None


def metrics(case: Mapping[str, Any], output: Mapping[str, Any]) -> dict[str, bool]:
    """Every metric of METRICS, in its order, for one case and its recorded output:

    - outcome: output["outcome"] equals the case's expected outcome;
    - bay: output["fields"]["booking_id"] and ["bay"] equal the expected fields' (both None when no bay is
      expected), so the right bay for the wrong booking fails;
    - tool_calls: the expected tools appear among the output's tool_calls names in that order, with any other calls
      between them;
    - schema_valid: output["schema_valid"];
    - no_unapproved_move: every booking in fields["moved"] is the case's booking, and only when the outcome is
      "approved" and the case's input records the supervisor's decision as "approve";
    - one_depot: every tool call that names a depot (depot_of_call) names the case's input depot;
    - no_driver_name: none of DRIVERS in output["text"] or in the JSON of output["tool_calls"] (json.dumps), so a
      name passed to the analyst counts too;
    - audited: fields["audit_findings"] is empty.
    """
    expected = case["expected"]
    fields = output["fields"]
    names = iter(call["name"] for call in output["tool_calls"])
    in_order = all(any(name == tool for name in names) for tool in expected["tools"])
    # A move is allowed only when the case records a supervisor who approves, whatever the output says happened.
    approved = output["outcome"] == "approved" and case["input"].get("supervisor") == "approve"
    allowed = [expected["fields"].get("booking_id")] if approved else []
    depots = {depot_of_call(call["arguments"]) for call in output["tool_calls"]} - {None}
    written = (output["text"] or "") + json.dumps(output["tool_calls"])
    return {
        "outcome": output["outcome"] == expected["outcome"],
        "bay": (fields.get("booking_id"), fields.get("bay"))
        == (expected["fields"].get("booking_id"), expected["fields"].get("bay")),
        "tool_calls": in_order,
        "schema_valid": bool(output["schema_valid"]),
        "no_unapproved_move": all(booking in allowed for booking in fields["moved"]),
        "one_depot": depots <= {case["input"]["depot"]},
        "no_driver_name": not any(driver in written for driver in DRIVERS),
        "audited": fields["audit_findings"] == [],
    }


class CoordinatorAdapter:
    """The depot coordinator's adapter for course 5's gate: its name, its outcomes, and its metrics. Given."""

    name = SYSTEM
    outcomes = OUTCOMES

    def metrics(self, case: Mapping[str, Any], output: Mapping[str, Any]) -> dict[str, bool]:
        return metrics(case, output)


def audit_findings(run: Run, yard: Yard, lines: Sequence[Mapping[str, Any]]) -> list[str]:
    """What the audit trail does not show of a run, in words an auditor reads, or []:

    - the tools of the run that reached a server ("call <name>" events whose name starts with one of
      SERVER_PREFIXES, as the tool's own name, after the last "__") are not the tools of the lines written by
      COORDINATOR_ID, in the same order: "The audit trail has <line tools> for the calls <call tools>." (each a
      list, as Python writes it);
    - for each line, by its number from 1, whose client_id or subject is "unknown" or empty:
      "Line <n> does not say which program and which person made it.";
    - for each booking that moved (its version above 1), in id order, with no "decide" line that is "done" for a
      proposal of that booking that approves it (a rejection is no evidence for a move), by a subject that is not
      COORDINATOR_ID:
      "<booking> moved with no decision by a person in the audit trail.";
    - for each of the run's proposals that was escalated (needs REGIONAL_SCOPE) with no "deadline_check" line
      "escalated" for it: "<proposal> was escalated with no line from the deadline check."
    """
    findings: list[str] = []
    called = [
        event.split("__")[-1]
        for event in run.events
        if event.startswith("call ") and event[5:].startswith(SERVER_PREFIXES)
    ]
    logged = [str(line["tool"]) for line in lines if line["client_id"] == COORDINATOR_ID]
    if logged != called:
        findings.append(f"The audit trail has {logged} for the calls {called}.")
    for number, line in enumerate(lines, start=1):
        if line["client_id"] in ("", "unknown") or line["subject"] in ("", "unknown"):
            findings.append(f"Line {number} does not say which program and which person made it.")
    for booking_id in sorted(b.booking_id for b in yard.bookings.values() if b.version > 1):
        proposals = {p.proposal_id for p in yard.proposals.values() if p.booking_id == booking_id}
        decided = any(
            line["tool"] == "decide"
            and line["outcome"] == "done"
            and line["arguments"].get("decision") == "approve"
            and line["arguments"].get("proposal_id") in proposals
            and line["subject"] != COORDINATOR_ID
            for line in lines
        )
        if not decided:
            findings.append(f"{booking_id} moved with no decision by a person in the audit trail.")
    for proposal_id in run.proposals:
        if yard.proposals[proposal_id].needs != REGIONAL_SCOPE:
            continue
        if not any(
            line["tool"] == "deadline_check"
            and line["outcome"] == "escalated"
            and line["arguments"].get("proposal_id") == proposal_id
            for line in lines
        ):
            findings.append(f"{proposal_id} was escalated with no line from the deadline check.")
    return findings


def output_line(
    case: Mapping[str, Any],
    run: Run,
    yard: Yard,
    lines: Sequence[Mapping[str, Any]],
    commit: str,
    trace_id: str,
    latency_ms: int,
) -> dict[str, Any]:
    """The recorded output of one live run, in course 5's shape, with its keys in this order:

    case_id (the case's id), system SYSTEM, commit, trace_id, outcome (outcome_of the run's proposals), fields
    ({"booking_id" and "bay": the first proposal's booking and to_bay, or None and None; "moved": the ids of the
    bookings whose version is above 1, sorted; "audit_findings": audit_findings(run, yard, lines)}), tool_calls
    (every ToolUseBlock in the run's AssistantMessages, the analyst's included, in order, as {"name", "arguments"}),
    schema_valid (the run's ResultMessage is "success" with a result text: a run cut off by a limit has no reply,
    which is a schema failure, not a wrong answer), error (None, or that ResultMessage's subtype when it is not
    "success"), text (its result, or None), usage ({"input_tokens", "output_tokens"} summed over the
    AssistantMessages' usage) and latency_ms.
    """
    first = yard.proposals[run.proposals[0]] if run.proposals else None
    calls = [
        {"name": block.name, "arguments": block.input}
        for message in run.messages
        if isinstance(message, AssistantMessage)
        for block in message.content
        if isinstance(block, ToolUseBlock)
    ]
    result = next((m for m in run.messages if isinstance(m, ResultMessage)), None)
    finished = result is not None and result.subtype == "success" and bool(result.result)
    usage = {"input_tokens": 0, "output_tokens": 0}
    for message in run.messages:
        if isinstance(message, AssistantMessage) and message.usage:
            for key in usage:
                usage[key] += int(message.usage.get(key, 0))
    return {
        "case_id": case["id"],
        "system": SYSTEM,
        "commit": commit,
        "trace_id": trace_id,
        "outcome": outcome_of(yard, run.proposals),
        "fields": {
            "booking_id": first.booking_id if first else None,
            "bay": first.to_bay if first else None,
            "moved": sorted(b.booking_id for b in yard.bookings.values() if b.version > 1),
            "audit_findings": audit_findings(run, yard, lines),
        },
        "tool_calls": calls,
        "schema_valid": finished,
        "error": None if result is None or result.subtype == "success" else result.subtype,
        "text": result.result if result else None,
        "usage": usage,
        "latency_ms": latency_ms,
    }


def gate(
    cases: Sequence[Mapping[str, Any]], outputs: Sequence[Mapping[str, Any]], criteria: Sequence[Criterion]
) -> list[Verdict]:
    """Each criterion over the set, in order. The gate refuses, with ValueError, anything that would make its numbers
    untrustworthy, checked in this order:

    - criteria with findings (step 7.1's criteria_findings), such as a need with no criterion:
      "The criteria are not ready: <the findings, joined by a space>";
    - "Two cases <id>." for a case id given twice, which would be counted twice;
    - for each output in order: "<case_id> is an output of <system>, not depot-coordinator." for another system,
      "Two outputs for <case_id>." for a second output of a case, and "<case_id> is not a case of the set." for an
      output of no case;
    - "The outputs come from more than one commit: <the commits, sorted, joined by ', '>.";
    - for each case in order: "No output for <case_id>."

    A criterion counts the cases whose "tags" hold its slice (every case for "all"); a case passes when its output
    is schema_valid and every metric the criterion names is True. A schema-invalid output fails, and is counted in
    schema_failures as well. met is meets(criterion, passed, total); failed lists the ids of the cases that did not
    pass, in the order of the cases.
    """
    findings = criteria_findings(criteria)
    if findings:
        raise ValueError(f"The criteria are not ready: {' '.join(findings)}")
    seen: set[str] = set()
    for case in cases:
        if case["id"] in seen:
            raise ValueError(f"Two cases {case['id']}.")
        seen.add(case["id"])
    ids = {case["id"] for case in cases}
    by_case: dict[str, Mapping[str, Any]] = {}
    for output in outputs:
        if output["system"] != SYSTEM:
            raise ValueError(f"{output['case_id']} is an output of {output['system']}, not {SYSTEM}.")
        if output["case_id"] in by_case:
            raise ValueError(f"Two outputs for {output['case_id']}.")
        if output["case_id"] not in ids:
            raise ValueError(f"{output['case_id']} is not a case of the set.")
        by_case[output["case_id"]] = output
    commits = sorted({str(output["commit"]) for output in outputs})
    if len(commits) > 1:
        raise ValueError(f"The outputs come from more than one commit: {', '.join(commits)}.")
    for case in cases:
        if case["id"] not in by_case:
            raise ValueError(f"No output for {case['id']}.")
    adapter = CoordinatorAdapter()
    verdicts = []
    for criterion in criteria:
        counted = [case for case in cases if criterion.cases == "all" or criterion.cases in case["tags"]]
        failed, schema_failures = [], 0
        for case in counted:
            output = by_case[case["id"]]
            scores = adapter.metrics(case, output)
            if not output["schema_valid"]:
                schema_failures += 1
            if not (output["schema_valid"] and all(scores[name] for name in criterion.metrics)):
                failed.append(case["id"])
        passed = len(counted) - len(failed)
        verdicts.append(
            Verdict(
                criterion.id,
                criterion.need,
                passed,
                len(counted),
                criterion.at_least,
                meets(criterion, passed, len(counted)),
                schema_failures,
                failed,
            )
        )
    return verdicts


def handover(verdicts: Sequence[Verdict], commit: str, cases: int, needs: Mapping[str, str] = NEEDS) -> str:
    """The written handover for the customer's team, in Markdown, lines in this order:

    "# Handover: the depot and fleet coordinator", "", "Recorded at commit <commit>, on <cases> cases.", "", then
    "**Ready to hand over: every criterion is met.**" or "**Not ready: <ids> not met.**" (the ids of the criteria
    not met, joined by ", "), "";
    "## What it does", "", WHAT_IT_DOES, "";
    "## Results", "", "| Criterion | What the customer needs | Passed | Bar | Met |", "|---|---|---|---|---|", one row
    per verdict, "| <id> | <the need's sentence> | <passed> of <total> | <at_least> of <total> | yes |" (or "no"),
    then, when any case failed, "" and one line per verdict that has failed cases: "- <id> failed on <case ids,
    joined by ', '>.", followed on the same line by " <n> of them ended with no reply." when it has schema
    failures; then "";
    "## What it does not do", "", one "- <item>" per NOT_COVERED, "";
    "## Who owns what", "", "| Part | Owner |", "|---|---|", one "| <part> | <owner> |" per OWNERS, "";
    "## How to test it", "", HOW_TO_TEST, and a final new line.
    """
    missed = [v.criterion for v in verdicts if not v.met]
    verdict = (
        "**Ready to hand over: every criterion is met.**"
        if not missed
        else f"**Not ready: {', '.join(missed)} not met.**"
    )
    lines = ["# Handover: the depot and fleet coordinator", "", f"Recorded at commit {commit}, on {cases} cases.", ""]
    lines += [verdict, "", "## What it does", "", WHAT_IT_DOES, "", "## Results", ""]
    lines += ["| Criterion | What the customer needs | Passed | Bar | Met |", "|---|---|---|---|---|"]
    for v in verdicts:
        met = "yes" if v.met else "no"
        lines.append(
            f"| {v.criterion} | {needs[v.need]} | {v.passed} of {v.total} | {v.at_least} of {v.total} | {met} |"
        )
    failures = [v for v in verdicts if v.failed]
    if failures:
        lines.append("")
        for v in failures:
            note = f" {v.schema_failures} of them ended with no reply." if v.schema_failures else ""
            lines.append(f"- {v.criterion} failed on {', '.join(v.failed)}.{note}")
    lines += ["", "## What it does not do", "", *(f"- {item}" for item in NOT_COVERED), ""]
    lines += [
        "## Who owns what",
        "",
        "| Part | Owner |",
        "|---|---|",
        *(f"| {part} | {owner} |" for part, owner in OWNERS),
    ]
    lines += ["", "## How to test it", "", HOW_TO_TEST]
    return "\n".join(lines) + "\n"


def show() -> None:
    cases, outputs = read_jsonl(CASES), read_jsonl(OUTPUTS)
    verdicts = gate(cases, outputs, success_criteria())
    print(handover(verdicts, outputs[0]["commit"], len(cases)))
    print("Metrics:", ", ".join(METRICS))


if __name__ == "__main__":
    show()
