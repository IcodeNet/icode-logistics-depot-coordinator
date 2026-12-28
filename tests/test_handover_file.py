"""HANDOVER.md is the handover that step 7.4's code writes from the recorded runs, so it cannot fall behind them."""

from pathlib import Path

from depot_coordinator.acceptance import CASES, OUTPUTS, gate, handover, read_jsonl
from depot_coordinator.criteria import success_criteria

HANDOVER = Path(__file__).resolve().parent.parent / "HANDOVER.md"


def test_the_handover_in_the_repository_is_the_one_the_code_writes():
    cases, outputs = read_jsonl(CASES), read_jsonl(OUTPUTS)
    written = handover(gate(cases, outputs, success_criteria()), outputs[0]["commit"], len(cases))
    assert HANDOVER.read_text(encoding="utf-8") == written.rstrip("\n") + "\n", "run the README's command to rewrite it"
