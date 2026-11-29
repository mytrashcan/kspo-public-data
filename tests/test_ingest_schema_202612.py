"""The provider re-published the dataset with new column names and repeated historical rows.

These tests pin the two behaviours that broke when it did: the parser must accept the new header,
and one 강좌번호 must resolve to the snapshot whose period still covers the target month.
"""

from pathlib import Path

import pytest

from app.ingest import FIXTURE_202612, current_courses, parse_csv

NEW_HEADER = ["일련번호", "강좌번호", "강좌서브번호", "시작월", "강좌코드명", "강좌명",
              "시작종료시간", "정원", "요일", "강습반", "강좌금액", "시작종료일자", "링크주소"]


def row(**overrides: str) -> dict[str, str]:
    base = dict(zip(NEW_HEADER, [
        "B0421", "1022624", "41", "2026-12-26", "검도", "검도 21시(월~금)", "21:00~21:50",
        "20", "월,화,수,목,금", "성인남여및청소년", "70000",
        "2026-12-01~9999-12-31", "https://www.ksponco.or.kr/spm",
    ]))
    base.update(overrides)
    return base


def csv_bytes(*rows: dict[str, str]) -> bytes:
    import csv
    import io
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=NEW_HEADER)
    writer.writeheader()
    writer.writerows(rows)
    return buffer.getvalue().encode("cp949")


def test_new_header_is_read_into_the_same_fields() -> None:
    parsed = parse_csv(csv_bytes(row()))
    assert parsed.as_of_month == "2026-12"
    course = parsed.courses[0]
    # 종목/금액/링크 come from 강좌코드명/강좌금액/링크주소 in the new export.
    assert (course.sport, course.monthly_fee, course.link) == ("검도", 70000, "https://www.ksponco.or.kr/spm")
    assert (course.start, course.end) == (1260, 1310)
    assert course.days == ("월", "화", "수", "목", "금")


def test_old_and_new_exports_agree_on_the_canonical_fields() -> None:
    from app.ingest import FIXTURE

    old = {course.code: course for course in parse_csv(FIXTURE.read_bytes()).courses}
    new = {course.code: course for course in parse_csv(FIXTURE_202612.read_bytes()).courses}
    shared = set(old) & set(new)
    assert shared, "the 2026-12 fixture must overlap the 2026-10 one for this comparison to mean anything"
    for code in shared:
        assert (old[code].sport, old[code].days, old[code].start, old[code].end) == \
               (new[code].sport, new[code].days, new[code].start, new[code].end)


def test_row_whose_period_ended_is_not_the_current_snapshot() -> None:
    """The export repeats every 강좌번호 once per snapshot; the expired ones must not win."""
    parsed = parse_csv(csv_bytes(
        row(시작월="2026-12-23", 시작종료일자="2023-12-01~2023-12-31", 강좌명="검도 21시(월~금)김제휴"),
        row(시작월="2026-12-26", 시작종료일자="2026-12-01~9999-12-31", 강좌명="검도 21시(월~금)"),
    ))
    current = current_courses(parsed.courses, parsed.as_of_month)
    assert len(current) == 1
    assert current[0].coverage_end == "9999-12-31"
    # The verbatim source columns survive regardless of which snapshot wins.
    assert current[0].raw["시작종료일자"] == "2026-12-01~9999-12-31"
    assert current[0].raw["강좌명"] == "검도 21시(월~금)"


def test_a_month_with_only_expired_rows_yields_nothing() -> None:
    """Guessing would be worse than an empty list: an ended period is not a class to plan around."""
    parsed = parse_csv(csv_bytes(row(시작종료일자="2023-12-01~2023-12-31")))
    assert current_courses(parsed.courses, parsed.as_of_month) == []


@pytest.mark.parametrize("column", ["강좌번호", "시작월", "요일", "시작종료시간", "강좌금액"])
def test_missing_required_column_is_still_rejected(column: str) -> None:
    import csv
    import io
    buffer = io.StringIO()
    fields = [name for name in NEW_HEADER if name != column]
    writer = csv.DictWriter(buffer, fieldnames=fields)
    writer.writeheader()
    payload = buffer.getvalue().encode("cp949")
    with pytest.raises(ValueError, match="헤더"):
        parse_csv(payload)


def test_fixture_202612_is_one_snapshot_per_course() -> None:
    parsed = parse_csv(Path(FIXTURE_202612).read_bytes())
    current = current_courses(parsed.courses, parsed.as_of_month)
    assert len(current) == len({course.code for course in current})
    assert len(current) < len(parsed.courses), "fixture must contain the duplicate snapshots it guards against"
    assert {"1029879", "1022624", "21365", "1016477"} <= {course.code for course in current}
