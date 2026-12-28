---
name: "bay-replan"
description: "Use when a lorry will miss its booked slot and its bay must be re-planned: the depot's procedure for choosing a new bay and slot, and for proposing the move."
---

# Re-planning a bay

1. Ask the lorry's booked time, how many minutes late it is, and which bays are free from when.
2. Call mcp__planning__replan with those facts. Never work out times yourself: the tool does the arithmetic.
3. Propose the move to the bay it returns, with mcp__dock__propose_move. Never decide it: a supervisor does.
4. If no bay is free, propose nothing, and tell the supervisor the lorry needs a slot tomorrow.
