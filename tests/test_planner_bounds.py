"""A degenerate query must cost bounded memory, and the header must not claim a total it didn't count."""

import pytest
from fastapi.testclient import TestClient

import app.planner as planner
from app.ingest import DAYS, ROOT, Course
from app.planner import MAX_ENUMERATED, Person, plan, search
from app.main import create_app, plan_url

ALL_DAYS = frozenset(DAYS)


def course(index: int, *, end: int = 1200, start: int = 1080, fee: int = 10000) -> Course:
    return Course(str(1000 + index), "일산스포츠센터", "2026-12", "검도", f"강좌 {index}",
                  ("월", "화", "수", "목", "금"), start, end, fee, "성인남여", "", "", "", {})


def synthetic(count: int) -> tuple[Course, ...]:
    """One muddled bucket: every course ends together, so any pairing is a candidate."""
    return tuple(course(index, fee=10_000 + index) for index in range(count))


def test_unbounded_search_still_returns_everything() -> None:
    courses = synthetic(6)
    result = search(courses, *[Person(ALL_DAYS, 0, 1440) for _ in range(2)], bounded=False)
    # 6 courses shared between two people, distinct courses only: 6 * 5 ordered pairs.
    assert len(result.simultaneous) == 30
    assert result.truncated is False


def test_bounded_search_reports_truncation_instead_of_silently_shortening() -> None:
    courses = synthetic(40)
    result = search(courses, *[Person(ALL_DAYS, 0, 1440) for _ in range(4)], bounded=True)
    assert result.truncated is True
    assert len(result.simultaneous) <= MAX_ENUMERATED


def test_bounded_search_keeps_the_cheapest_combinations() -> None:
    """Truncation must drop the worst combinations, not an arbitrary prefix of the enumeration."""
    courses = synthetic(40)
    result = search(courses, *[Person(ALL_DAYS, 0, 1440) for _ in range(4)], bounded=True)
    fees = [group.total_monthly_fee for group in result.simultaneous]
    assert fees == sorted(fees)
    cheapest = sum(sorted(course.monthly_fee for course in courses)[:4])
    assert fees[0] == cheapest


def test_bounded_search_is_deterministic() -> None:
    courses = synthetic(25)
    first = search(courses, *[Person(ALL_DAYS, 0, 1440) for _ in range(3)], bounded=True)
    second = search(courses, *[Person(ALL_DAYS, 0, 1440) for _ in range(3)], bounded=True)
    assert [group.codes for group in first.simultaneous] == [group.codes for group in second.simultaneous]


def test_suggestions_are_verified_even_when_the_list_was_truncated(monkeypatch: pytest.MonkeyPatch) -> None:
    """The suggestion check must not depend on the witness surviving truncation."""
    monkeypatch.setattr(planner, "MAX_ENUMERATED", 5)
    courses = synthetic(12)
    people = (Person(frozenset(("월",)), 1080, 1140, max_monthly_fee=1),
              Person(frozenset(("월",)), 1080, 1140, max_monthly_fee=1))
    result = plan(courses, *people)
    assert result.simultaneous == ()
    assert result.suggestions, "a real budget relaxation exists and must still be offered"


def test_page_marks_a_partial_count(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A four-person, all-week, all-day query must render a partial count, not time out."""
    from app.ingest import FIXTURE, ingest
    monkeypatch.setattr(planner, "MAX_ENUMERATED", 500)
    database = tmp_path / "db.sqlite3"
    ingest(FIXTURE, database)
    people = tuple(Person(ALL_DAYS, 0, 1440) for _ in range(4))
    with TestClient(create_app(database)) as client:
        page = client.get(plan_url(people)).text
    assert "같은 시간에 각자" in page
    assert "500+" in page
    assert "개까지만 세었어요" in page
