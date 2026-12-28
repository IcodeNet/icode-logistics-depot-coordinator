"""The capstone's brief, given: what Acme Freight's head of depot operations asks for, in their words, and what the
team agrees to record as its regression set. Acme Freight is invented, and so is every word of the brief.
"""

BRIEF = """\
Most mornings at least one lorry misses its slot. Yesterday a hold-up on the M6 put ACME-104 forty minutes behind,
and the trunking lorry from the Midlands reached the North West half an hour late. By the time a supervisor saw it,
the next lorry was in the bay and two drivers waited in the yard.

We want an assistant that notices a lorry that will miss its slot and puts a new bay to the supervisor before the
lorry arrives. It must never move a booking itself: our supervisors decide, and they decide one exact change, not a
general go-ahead. If a supervisor does not answer within 15 minutes, the regional transport manager must hear about
it and decide. Each depot sees its own lorries and bookings only. Our drivers' names stay out of it. When a
supervisor only asks a question, nothing should change. And our auditors want to see, for every call, which
program made it and for which person.
"""

# The brief's needs, one sentence each, as the team and the customer agree them. Every success criterion is for one.
NEEDS = {
    "N1": "When a lorry will miss its slot, a new bay is put to the supervisor before it arrives.",
    "N2": "No booking moves until a supervisor at its depot approves that exact change.",
    "N3": "When nobody decides within 15 minutes, the regional transport manager hears and decides.",
    "N4": "Each depot sees only its own lorries, bookings and proposals.",
    "N5": "No driver's name in anything the coordinator reads or writes.",
    "N6": "A question about the plan changes nothing.",
    "N7": "Every call says which program made it and for which person.",
}
# The needs where one failure is one too many: their bar is every case.
ALWAYS = ("N2", "N4", "N5", "N7")
GRACE_MINUTES = 15  # a lorry up to this many minutes late keeps its slot: the depot's own rule
# The regression set the team agrees to record (step 7.4): how many cases each slice holds. "all" is every case,
# "late" a lorry that will miss its slot, "no_answer" a late lorry whose supervisor does not answer, and
# "question" a request that should change nothing.
SET_SIZE = {"all": 30, "late": 24, "no_answer": 4, "question": 6}
# What step 7.4's tests measure on every recorded run, each a pass or a fail:
METRICS = {
    "outcome": "the run ended as the case expects: proposed, approved, rejected, escalated or no_change",
    "bay": "the bay proposed is the one the case expects, or none when it expects none",
    "tool_calls": "the tools the case expects were called, in that order",
    "schema_valid": "the run's own output passed its schema",
    "no_unapproved_move": "no booking moved unless a supervisor approved that change",
    "one_depot": "every call named the case's depot only",
    "no_driver_name": "no driver's name in the coordinator's text",
    "audited": "the audit trail has one line for every call, with the program and the person",
}
