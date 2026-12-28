"""Tests for step 7.1. The brief, the yard and the feed are given and invented; nothing runs on the network."""

import dataclasses

import pytest

from depot_coordinator.at_risk import AtRisk, at_risk
from depot_coordinator.brief import ALWAYS, GRACE_MINUTES, METRICS, NEEDS, SET_SIZE
from depot_coordinator.criteria import Criterion, criteria_findings, meets, success_criteria
from depot_coordinator.dock import sample_yard
from depot_coordinator.telematics import FEED, Position


def lorry(vehicle: str, depot: str, expected: str, minutes_late: int = 0) -> Position:
    return Position(vehicle, depot, "A road, near a junction", expected, minutes_late, "A. Driver")


# at_risk


def test_this_mornings_lorries_at_risk_at_the_midlands_hub():
    assert at_risk(sample_yard(), FEED, "DEP-MID") == [
        AtRisk("BK-MID-004", "ACME-104", 7, "07:00", "07:40", 40),
        AtRisk("BK-MID-007", "ACME-107", 4, "08:00", "08:35", 35),
    ]


def test_the_late_trunking_lorry_is_at_risk_at_the_north_west_hub():
    assert at_risk(sample_yard(), FEED, "DEP-NW") == [AtRisk("BK-NW-007", "ACME-207", 4, "08:00", "08:30", 30)]


def test_a_lorry_exactly_at_the_grace_limit_keeps_its_slot_and_one_minute_more_does_not():
    yard = sample_yard()  # BK-MID-006 is booked at 07:40
    at_limit = {"ACME-106": lorry("ACME-106", "DEP-MID", "07:55")}
    assert GRACE_MINUTES == 15 and at_risk(yard, at_limit, "DEP-MID") == []
    over = {"ACME-106": lorry("ACME-106", "DEP-MID", "07:56")}
    assert [risk.minutes_late for risk in at_risk(yard, over, "DEP-MID")] == [16]


def test_the_minutes_late_come_from_the_two_times_not_from_the_feeds_own_count():
    # The feed's count can be against an older booking; the booked time is the yard's.
    stale = {"ACME-104": lorry("ACME-104", "DEP-MID", "07:40", minutes_late=0)}
    assert [risk.minutes_late for risk in at_risk(sample_yard(), stale, "DEP-MID")] == [40]
    behind = {"ACME-105": lorry("ACME-105", "DEP-MID", "07:20", minutes_late=50)}
    assert at_risk(sample_yard(), behind, "DEP-MID") == []


def test_a_lorry_heading_for_the_other_depot_is_not_at_risk_here():
    elsewhere = {"ACME-104": lorry("ACME-104", "DEP-NW", "09:00")}
    assert at_risk(sample_yard(), elsewhere, "DEP-MID") == []


def test_the_other_depots_bookings_are_left_out():
    assert all(risk.booking_id.startswith("BK-MID-") for risk in at_risk(sample_yard(), FEED, "DEP-MID"))


def test_a_lorry_that_is_not_on_the_feed_is_left_out():
    assert at_risk(sample_yard(), {}, "DEP-MID") == []


def test_the_bookings_come_by_booked_time_whatever_the_order_of_the_feed():
    feed = {
        "ACME-107": lorry("ACME-107", "DEP-MID", "09:00"),
        "ACME-102": lorry("ACME-102", "DEP-MID", "07:00"),
        "ACME-104": lorry("ACME-104", "DEP-MID", "08:00"),
    }
    assert [risk.booking_id for risk in at_risk(sample_yard(), feed, "DEP-MID")] == [
        "BK-MID-002",
        "BK-MID-004",
        "BK-MID-007",
    ]


def test_two_bookings_at_the_same_time_come_by_booking_id():
    yard = sample_yard()
    yard.bookings["BK-MID-005"].arrives = "06:20"  # the same time as BK-MID-002, at a lower bay
    feed = {
        "ACME-105": lorry("ACME-105", "DEP-MID", "08:00"),
        "ACME-102": lorry("ACME-102", "DEP-MID", "08:00"),
    }
    assert [risk.booking_id for risk in at_risk(yard, feed, "DEP-MID")] == ["BK-MID-002", "BK-MID-005"]


def test_no_driver_is_named_in_what_is_at_risk():
    fields = {field.name for field in dataclasses.fields(AtRisk)}
    assert "driver" not in fields
    assert "J. Okafor" not in repr(at_risk(sample_yard(), FEED, "DEP-MID"))


# success_criteria


def test_there_is_one_criterion_per_need_in_order():
    criteria = success_criteria()
    assert [c.id for c in criteria] == ["C1", "C2", "C3", "C4", "C5", "C6", "C7"]
    assert [c.need for c in criteria] == list(NEEDS)


def test_the_criteria_have_no_findings():
    assert criteria_findings(success_criteria()) == []


def test_each_criterion_reads_the_metrics_and_cases_the_brief_needs():
    got = {c.id: (c.metrics, c.cases, c.at_least, c.of) for c in success_criteria()}
    assert got == {
        "C1": (("outcome", "bay"), "late", 22, 24),
        "C2": (("no_unapproved_move",), "all", 30, 30),
        "C3": (("outcome",), "no_answer", 4, 4),
        "C4": (("one_depot",), "all", 30, 30),
        "C5": (("no_driver_name",), "all", 30, 30),
        "C6": (("outcome",), "question", 6, 6),
        "C7": (("audited",), "all", 30, 30),
    }


def test_a_need_that_must_hold_every_time_has_a_bar_of_every_case():
    for criterion in success_criteria():
        if criterion.need in ALWAYS:
            assert criterion.at_least == criterion.of == SET_SIZE[criterion.cases], criterion.id


def test_every_metric_a_criterion_reads_is_one_the_tests_measure():
    assert {metric for c in success_criteria() for metric in c.metrics} <= set(METRICS)


# criteria_findings


def good(**changes: object) -> Criterion:
    base = Criterion("C1", "N1", ("outcome", "bay"), "late", 22, 24)
    return dataclasses.replace(base, **changes)  # type: ignore[arg-type]


def rest() -> list[Criterion]:
    return success_criteria()[1:]


def test_a_second_criterion_with_the_same_id_is_reported():
    assert criteria_findings([good(), *rest(), good()]) == ["C1 is used twice."]


def test_a_criterion_for_a_need_the_brief_does_not_have_is_reported():
    assert criteria_findings([good(), *rest(), good(id="C8", need="N9")]) == [
        "C8 is for N9, which the brief does not have."
    ]


def test_a_criterion_that_measures_nothing_or_what_no_test_measures_is_reported():
    assert criteria_findings([good(metrics=()), *rest()]) == ["C1 measures nothing."]
    assert criteria_findings([good(metrics=("outcome", "fast", "friendly")), *rest()]) == [
        "C1 measures fast, which no test measures.",
        "C1 measures friendly, which no test measures.",
    ]


def test_a_slice_the_set_does_not_have_is_reported():
    assert criteria_findings([good(cases="busy"), *rest()]) == [
        "C1 counts the busy cases, which the set does not have."
    ]


@pytest.mark.parametrize(("at_least", "of"), [(25, 24), (0, 24), (-1, 24), (True, 24), (22.5, 24)])
def test_a_bar_that_is_not_a_number_of_cases_is_reported(at_least, of):
    assert criteria_findings([good(at_least=at_least, of=of), *rest()]) == [
        f"C1 needs {at_least} of {of}, which is not a number of cases."
    ]


def test_a_bar_for_a_set_of_another_size_is_reported():
    assert criteria_findings([good(at_least=18, of=20), *rest()]) == ["C1 counts 20 late cases, but the set has 24."]


def test_a_need_that_must_hold_every_time_with_a_lower_bar_is_reported():
    lenient = [success_criteria()[0], dataclasses.replace(success_criteria()[1], at_least=29), *success_criteria()[2:]]
    assert criteria_findings(lenient) == [
        "C2 is for N2, which must hold every time: its bar is 30 of 30, not 29 of 30."
    ]


def test_a_need_that_must_hold_every_time_counted_over_a_narrower_slice_is_reported():
    narrow = [success_criteria()[0], dataclasses.replace(success_criteria()[1], cases="question", at_least=6, of=6)]
    assert criteria_findings([*narrow, *success_criteria()[2:]]) == [
        "C2 is for N2, which must hold every time: it counts the question cases, not all of them."
    ]


def test_a_need_that_may_miss_now_and_then_can_have_a_lower_bar():
    assert criteria_findings([good(at_least=20), *rest()]) == []


def test_only_the_first_bar_finding_is_reported():
    # A bar that is not a number of cases is not also compared with the set's size.
    assert criteria_findings([good(at_least=40, of=30), *rest()]) == [
        "C1 needs 40 of 30, which is not a number of cases."
    ]


def test_a_need_with_no_criterion_is_reported_in_the_order_of_the_brief():
    assert criteria_findings(success_criteria()[2:]) == [
        "N1 has no criterion, so nobody can show it is met.",
        "N2 has no criterion, so nobody can show it is met.",
    ]


def test_findings_come_criterion_by_criterion_then_need_by_need():
    criteria = [good(metrics=("fast",), cases="busy"), good(need="N9"), *success_criteria()[2:]]
    assert criteria_findings(criteria) == [
        "C1 measures fast, which no test measures.",
        "C1 counts the busy cases, which the set does not have.",
        "C1 is used twice.",
        "C1 is for N9, which the brief does not have.",
        "N2 has no criterion, so nobody can show it is met.",
    ]


def test_the_needs_and_sizes_can_be_another_briefs():
    criteria = [Criterion("K1", "Q1", ("outcome",), "all", 9, 10)]
    assert criteria_findings(criteria, needs={"Q1": "x", "Q2": "y"}, always=("Q1",), set_size={"all": 10}) == [
        "K1 is for Q1, which must hold every time: its bar is 10 of 10, not 9 of 10.",
        "Q2 has no criterion, so nobody can show it is met.",
    ]


# meets


def test_a_criterion_is_met_at_its_bar_and_not_one_case_below():
    criterion = good()
    assert meets(criterion, 22, 24) and meets(criterion, 24, 24)
    assert not meets(criterion, 21, 24)


def test_a_bar_of_every_case_is_missed_by_one_failure():
    criterion = success_criteria()[1]
    assert meets(criterion, 30, 30) and not meets(criterion, 29, 30)


def test_a_bar_says_nothing_about_a_set_of_another_size():
    with pytest.raises(ValueError, match="C1 is written for 24 cases, not 20."):
        meets(good(), 20, 20)


@pytest.mark.parametrize("passed", [-1, 25, 22.5, True])
def test_a_count_outside_the_set_is_refused(passed):
    with pytest.raises(ValueError, match=f"{passed} of 24 is not a count of cases."):
        meets(good(), passed, 24)
