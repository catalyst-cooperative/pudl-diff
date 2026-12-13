"""Spec: the row diff of two tables with the same name is complete and minimal."""

import math
import tempfile
from collections import Counter
from pathlib import Path

import polars as pl
from hypothesis import event, given, settings
from hypothesis import strategies as st

from pudl_diff.table_report import PkRowDiffSummary
from tests.unit.spec.helpers import diff

Value = int | float | str | None
Row = tuple[Value, ...]
"""A row's values, in the order of the table's columns."""

FLOATS = [0.0, -0.0, 1.0, math.nan, math.inf, -math.inf]
"""The floats that values are drawn from: those that compare in unusual ways."""


@st.composite
def table_pairs(draw: st.DrawFn) -> tuple[list[str], pl.DataFrame, pl.DataFrame]:
    """A primary key, perhaps empty or compound, and two tables with the same columns.

    The values are drawn from so few that the tables often share rows and keys, so
    that most pairs have unchanged rows as well as creates, deletes and updates.
    Keys are integers, and other columns are integers or floats, with nulls.
    The right table's columns are in a different order.
    """
    key = [f"key{i}" for i in range(draw(st.integers(0, 2)))]
    values = {
        f"value{i}": draw(st.sampled_from([pl.Int64, pl.Float64]))
        for i in range(draw(st.integers(1, 2)))
    }
    schema = dict.fromkeys(key, pl.Int64) | values
    columns = list(schema)
    row = st.tuples(
        *[st.integers(0, 2) for _ in key],
        *[
            st.none()
            | (st.integers(0, 2) if dtype == pl.Int64 else st.sampled_from(FLOATS))
            for dtype in values.values()
        ],
    )

    def table() -> pl.DataFrame:
        rows = draw(
            st.lists(row, max_size=10, unique_by=lambda r: r[: len(key)])
            if key
            else st.lists(row, max_size=10)
        )
        return pl.DataFrame(rows, schema=schema, orient="row")

    left, right = table(), table()
    return key, left, right.select(draw(st.permutations(columns)))


def rows(df: pl.DataFrame, columns: list[str]) -> list[Row]:
    """The rows of `df`, with its values equal if the tool counts them as equal.

    The tool counts every NaN as equal, as Python doesn't, so they're replaced by a
    string. Python already counts `-0.0` and `0.0` as equal, as the tool does.
    """
    return [
        tuple(
            "NaN" if isinstance(value, float) and math.isnan(value) else value
            for value in row
        )
        for row in df.select(columns).rows()
    ]


def signed_counts(plus: list[Row], minus: list[Row]) -> dict[Row, int]:
    """How many more times each row is in `plus` than in `minus`, leaving out zeros."""
    counts = Counter(plus)
    counts.subtract(minus)
    return {row: count for row, count in counts.items() if count}


def identities(rows: list[Row], key: list[str]) -> set[Row]:
    """The identities of `rows`: their keys, or with no key, the rows themselves."""
    return {row[: len(key)] if key else row for row in rows}


@settings(max_examples=200, deadline=None)
@given(table_pairs())
def test_the_row_diff_is_complete_and_minimal(
    pair: tuple[list[str], pl.DataFrame, pl.DataFrame],
):
    """Rows only in one table are the differences, and nothing else.

    Complete: taking the left-only rows from the old table and adding the right-only
    ones gives the new table. Minimal: no row is in both, and with a primary key, a key
    in both is an update, of which there is one per key.
    """
    key, old, new = pair
    columns = old.columns
    with tempfile.TemporaryDirectory() as tmp:
        result = diff(Path(tmp), {"t": old}, {"t": new}, primary_keys={"t": key})
        left_only = rows(result.only_in_left("t"), columns)
        right_only = rows(result.only_in_right("t"), columns)
    deleted = identities(left_only, key) - identities(right_only, key)
    created = identities(right_only, key) - identities(left_only, key)
    updated = identities(left_only, key) & identities(right_only, key)
    event("primary key" if key else "no primary key")
    event("has floats" if pl.Float64 in old.schema.values() else "no floats")
    event("has deletes" if deleted else "no deletes")
    event("has creates" if created else "no creates")
    event("has updates" if updated else "no updates")
    event("has duplicates" if old.is_duplicated().any() else "no duplicates")
    event("differs" if left_only or right_only else "identical")

    assert signed_counts(right_only, left_only) == signed_counts(
        rows(new, columns), rows(old, columns)
    )
    assert not set(left_only) & set(right_only)
    if key:
        for side in (left_only, right_only):
            assert len(identities(side, key)) == len(side)
        row_diff = result.report.tables["t"].row_diff
        assert row_diff is not None
        assert isinstance(row_diff.pk_diff, PkRowDiffSummary)
        assert row_diff.pk_diff.changed_row_count == len(updated)
