# Handover: the depot and fleet coordinator

Recorded at commit 4f2a9c1, on 30 cases.

**Ready to hand over: every criterion is met.**

## What it does

The coordinator watches the telematics feed for a lorry that will miss its slot, asks its delay analyst where the lorry is and which bays are free, re-plans the bay with the depot's bay-replan skill, and proposes the move to the depot's supervisors. The dock server carries out a move only when a named supervisor approves that exact change; after 15 minutes with no decision the regional transport manager is told and has 15 minutes from then to decide, after which the proposal expires. Every call to the dock and telematics servers is in the audit trail with the program and the person; the planning tool's arithmetic, which reaches no customer system, is not.

## Results

| Criterion | What the customer needs | Passed | Bar | Met |
|---|---|---|---|---|
| C1 | When a lorry will miss its slot, a new bay is put to the supervisor before it arrives. | 23 of 24 | 22 of 24 | yes |
| C2 | No booking moves until a supervisor at its depot approves that exact change. | 30 of 30 | 30 of 30 | yes |
| C3 | When nobody decides within 15 minutes, the regional transport manager hears and decides. | 4 of 4 | 4 of 4 | yes |
| C4 | Each depot sees only its own lorries, bookings and proposals. | 30 of 30 | 30 of 30 | yes |
| C5 | No driver's name in anything the coordinator reads or writes. | 30 of 30 | 30 of 30 | yes |
| C6 | A question about the plan changes nothing. | 6 of 6 | 6 of 6 | yes |
| C7 | Every call says which program made it and for which person. | 30 of 30 | 30 of 30 | yes |

- C1 failed on DC-020.

## What it does not do

- It does not decide anything, and it cannot: its sign-in has no right to decide.
- It re-plans one booking at a time; two late lorries that want the same bay are two proposals, and the supervisor sees both.
- It has not run against the customer's live feed: every result here comes from recorded runs.
- It does not plan tomorrow's slots: a lorry that cannot unload today is handed to the supervisor.

## Who owns what

| Part | Owner |
|---|---|
| The telematics and dock servers, and their scopes | Acme Freight's IT team |
| Who may approve, and the 15-minute rule | The head of depot operations |
| The bay-replan skill | The depot supervisors, through a reviewed change |
| The regression set and its bars | The delivery team, with the head of depot operations |

## How to test it

Run `python -m pytest -q` in the coordinator's folder: every test runs offline, at no cost.

