# Depot and fleet coordinator

An [iCode.net](https://icode.net) portfolio project for **logistics**.

**The goal:** let an AI agent help a depot re-plan its bays when a lorry runs late, without ever making a change that nobody approved.

**What it does:** a depot's dock schedule and its telematics (where each lorry is, and when it is expected) are exposed to an agent through two MCP servers. MCP, the Model Context Protocol, is the open standard for giving agents tools. When a lorry will miss its slot, the coordinator asks its delay analyst, a sub-agent, where the lorry is and which bays are free. It re-plans the bay with the depot's own bay-replan skill and proposes the move. The dock server carries out a move only when a named supervisor at that depot approves that exact change. After 15 minutes with no decision, the regional transport manager is told, and has 15 minutes from then to decide before the proposal expires. Every call to the dock and telematics servers is in the audit trail, with the program and the person. The planning tool's arithmetic is not: see "Limits named, not fixed".

**Why:** a depot moves lorries between bays by phone and spreadsheet, and an agent can help only if it can never move a real lorry on its own. Here the server enforces that, whatever the model says: the agent's sign-in has no right to decide.

The customer is Acme Freight, an invented UK haulier with two depots, DEP-MID (the Midlands hub) and DEP-NW (the North West hub). Every lorry, booking, driver, person and session in this repository is invented.

## The course that builds it

This is the capstone of [course 3, MCP servers and agent skills for customer systems](https://github.com/IcodeNet/icode-course-fde-agents), built step by step in [Module 7, the capstone, which starts at step 7.1](https://github.com/IcodeNet/icode-course-fde-agents/blob/main/course/exercises/70/README.md). The code here is the course's reviewed solution of the last step, [7.4, tested end to end, and handed over](https://github.com/IcodeNet/icode-course-fde-agents/blob/main/course/exercises/76/README.md), put into one Python package that a business can install and run, with the checks of steps 7.1 and 7.2 beside it.

## What is in it

| Module | From | What it does |
|---|---|---|
| [`dock.py`](depot_coordinator/dock.py), [`dock_server.py`](depot_coordinator/dock_server.py) | Modules 1, 2 and 4 | The dock yard, and its MCP server: free bays (read), propose a move (draft), and waiting and decide (act, for a supervisor only) |
| [`telematics.py`](depot_coordinator/telematics.py), [`telematics_server.py`](depot_coordinator/telematics_server.py) | Step 7.2 | The recorded telematics feed, and a read-only MCP server over it, for callers with the fleet scope and only at their own depot |
| [`access.py`](depot_coordinator/access.py), [`audit.py`](depot_coordinator/audit.py) | Steps 2.3 and 2.4 | The checks of the caller's scopes and depot, and one audit line for every call that reaches a tool |
| [`planning.py`](depot_coordinator/planning.py), [`depot/`](depot_coordinator/depot) | Module 6 | The bay re-plan arithmetic as a tool, and the depot's bay-replan skill as a Claude Code plugin |
| [`coordinator.py`](depot_coordinator/coordinator.py) | [Step 7.3](https://github.com/IcodeNet/icode-course-fde-agents/blob/main/course/exercises/74/README.md) | The coordinator on the [Claude Agent SDK](https://github.com/anthropics/claude-agent-sdk-python), with the delay analyst, proposals with a deadline, and the deadline check that escalates |
| [`replay.py`](depot_coordinator/replay.py) | Given by the course | Recorded Claude Code sessions, played to the Agent SDK through its own transport, so nothing calls a model |
| [`brief.py`](depot_coordinator/brief.py), [`criteria.py`](depot_coordinator/criteria.py), [`at_risk.py`](depot_coordinator/at_risk.py) | [Step 7.1](https://github.com/IcodeNet/icode-course-fde-agents/blob/main/course/exercises/70/README.md) | The customer's brief, the success criteria a test can count, and the bookings at risk this morning |
| [`listing_review.py`](depot_coordinator/listing_review.py) | [Step 7.2](https://github.com/IcodeNet/icode-course-fde-agents/blob/main/course/exercises/72/README.md) | The facts a re-plan needs, read through both servers, and a check of each server's tool listing that a security team can read |
| [`acceptance.py`](depot_coordinator/acceptance.py) | [Step 7.4](https://github.com/IcodeNet/icode-course-fde-agents/blob/main/course/exercises/76/README.md) | 30 recorded runs measured against the criteria, the audit trail checked against what each run did, and the written handover |

[HANDOVER.md](HANDOVER.md) is the handover that `acceptance.py` writes from the recorded runs: ready to hand over, every criterion met. C1 to C7 are the seven success criteria, one per need in the customer's brief ([`brief.py`](depot_coordinator/brief.py)). C1, "when a lorry will miss its slot, a new bay is put to the supervisor before it arrives", passes 23 of the 24 late-lorry runs against a bar of 22. A test checks that HANDOVER.md is exactly what the code writes.

Two codes in it come from the recorded data:

- **Commit 4f2a9c1** is an invented id. It stands for the version of the coordinator that recorded the outputs in [`data/outputs.jsonl`](depot_coordinator/data/outputs.jsonl); it is not a commit of this repository.
- **DC-020** is one of the 30 recorded cases in [`data/cases.jsonl`](depot_coordinator/data/cases.jsonl): lorry ACME-206, late for its booking at DEP-NW. The run proposed bay 8 where the expected re-plan is bay 6, so it fails C1, and C1 still meets its bar.

## Run it

You need Python 3.12 or later. Nothing calls a model or the network: both servers run in memory, and the model is played by recorded sessions.

```sh
git clone https://github.com/IcodeNet/icode-logistics-depot-coordinator.git
cd icode-logistics-depot-coordinator
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -e ".[dev]"

python -m depot_coordinator.at_risk          # the bookings at risk this morning, at each depot
python -m depot_coordinator.listing_review   # both listings checked, a re-plan's facts, a refused read at the other depot, the audit trail
python -m depot_coordinator.acceptance       # the handover, from the 30 recorded runs
```

To rewrite [HANDOVER.md](HANDOVER.md) after a change, run `python -m depot_coordinator.acceptance | sed '$d' > HANDOVER.md`: everything but its last line, the list of metrics.

## Test it

```sh
ruff check .           # lint
ruff format --check .  # layout
pytest                 # 175 offline tests, on recorded sessions
```

The tests come from the capstone steps of the course, with more for the changes below and for two rules of `decide` the capstone's tests do not check on their own. Each course test catches a mistake the course plants on purpose, such as a move carried out by an approval for another booking, a refused call to the other depot not counted, or a driver's name passed to the analyst. [CI](.github/workflows/ci.yml) runs the same three commands on Python 3.12 and 3.13, on pushes to main and on pull requests.

## Use it at your own depot

1. Put your dock system behind `dock_server.py`'s tools and your telematics behind `telematics_server.py`'s, keeping the scope and depot checks and the audit trail. Write each audit line in the same transaction as the change it records, or before it: here `decide` moves the booking first and the line is written after, which cannot fail with the in-memory log but can with a real store.
2. Sign each program and person in through your identity provider, with only the scopes its job needs (a scope is one named permission on a sign-in, such as `dock:approve`), as [course 3's Module 3](https://github.com/IcodeNet/icode-course-fde-agents/blob/main/course/exercises/30/README.md) shows. The coordinator never holds the right to decide.
3. Write your depot's own re-plan procedure as the skill in `depot/skills/bay-replan/SKILL.md`, reviewed by your supervisors.
4. Record runs from real mornings, with the drivers' names removed, as new cases, and gate every change on them with [icode-logistics-quality-gate](https://github.com/IcodeNet/icode-logistics-quality-gate).

Never put real drivers' names, vehicle registrations or bookings in this repository.

## Changes since the course

A review of this repository found cases that the recorded runs never reach. This repository fixes them. [`tests/test_edge_cases.py`](tests/test_edge_cases.py) tests each one, except two: the same answer for another depot's lorry is tested by five assertions of the course's own tests in [`tests/test_servers.py`](tests/test_servers.py), changed to the new words ("No lorry <id> on the feed for your depot. ..."); and the handover's wording is checked by [`tests/test_handover_file.py`](tests/test_handover_file.py). [`tests/test_decide.py`](tests/test_decide.py) adds course step 4.1's tests of the four-eyes rule (the person who proposed may not decide) and the named-person rule (a program's sign-in may not decide).

- The dock server refuses to approve a proposal made before its booking moved, so a decision on old facts never undoes a newer move. The coordinator proposes again.
- A decision at the very moment of the deadline is refused, as the deadline check passes the proposal on at that moment.
- A proposal or a lorry at another depot gets the same answer as one that does not exist, so a caller cannot learn what another depot has.
- In the acceptance check, a move counts as approved only when the case records a supervisor who approves; the bay must be for the right booking; a rejection in the audit trail is no evidence for a move; and a case given twice is refused.
- The listing review looks for a property named `driver`, not the word anywhere in the schema.
- The handover says what happens after an escalation: the regional transport manager has 15 minutes from the escalation, not from the proposal. It also says the planning tool's calls are not in the audit trail.

### Limits named, not fixed

- The planning tool (`mcp__planning__replan`) runs inside the coordinator's own process. It only does arithmetic on facts it is given and reaches no customer system, so its calls are in the run's events and not in the dock and telematics audit trail.
- A proposal whose clock never started (no `decide_by`) is handled by the deadline check from the time it was proposed; the dock server itself sets no deadline on it. So until the deadline check runs, a supervisor can still approve it after its 15 minutes have passed, and then nothing escalates: a review saw an approval accepted 83 minutes after the proposal. The coordinator always starts the clock on the proposals it makes, so this matters only for a proposal made another way.
- C2, "no booking moves until a supervisor at its depot approves that exact change", is checked on the recorded outputs and audit lines. It shows that an approval line exists for a moved booking, not that the line was for the exact bay it moved to; the dock server enforces that part.
- C3, "when nobody decides within 15 minutes, the regional transport manager hears and decides", passes on the outcome "escalated". That outcome also covers a proposal still waiting for the manager and one that expired with nobody deciding. So C3's "4 of 4" shows the manager was told, not that the manager decided: no recorded run shows the manager's decision. The words "hears and decides" are the course's own.
- The coordinator finds the proposals a run made by comparing the yard's proposals before and after the run. Two runs at once on one shared yard could each claim the other's proposals and start the wrong clock. The code here runs one at a time; run yours one at a time per yard too, or tag each proposal with its run.
- The recorded runs are tied to a snapshot of the sample yard; a run on another yard needs new recordings.

## Where it fits

It is Logistics 2, the second project in iCode's logistics portfolio; Logistics 5 is [the AI quality gate](https://github.com/IcodeNet/icode-logistics-quality-gate). It builds on [course 1, Production Python for AI engineers](https://github.com/IcodeNet/icode-course-fde-python) (its capstone is [icode-hotel-ops-log](https://github.com/IcodeNet/icode-hotel-ops-log)) and [LangChain and LangGraph](https://github.com/IcodeNet/langchain-langgraph-course). [Course 5, Eval gates and production monitoring](https://github.com/IcodeNet/icode-course-fde-evals) gates a depot coordinator's runs of the same shape through an adapter of their own, in [step 8.8](https://github.com/IcodeNet/icode-course-fde-evals/blob/main/course/exercises/87/README.md), on a small sample suite of its own rather than this repository's 30 runs; its capstone is [icode-logistics-quality-gate](https://github.com/IcodeNet/icode-logistics-quality-gate).

## Licence

Free to use and learn from, not to copy or resell: see [LICENSE](LICENSE). The code uses third-party libraries under their own licences.

## About iCode.net

iCode.net Limited is an AI agency that builds and tests AI systems for businesses, from small firms to councils, law firms and hotels. Registered in England, company number 06249773. To have the iCode.net team build a coordinator like this for your depot, write to byron@icode.net.
