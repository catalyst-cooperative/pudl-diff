"""The diff of the rows is complete and minimal."""

import math

import polars as pl
from hypothesis import given, settings
from hypothesis import strategies as st

from tests.unit.spec.helpers import assert_complete_and_minimal, diff

VALUES = {
    pl.Int64: st.integers(0, 2),
    pl.Float64: st.sampled_from([0.0, -0.0, 1.0, math.nan, math.inf, -math.inf]),
}
"""Values for each dtype, so few that tables often share rows and keys."""


@st.composite
def table_pairs(draw: st.DrawFn) -> tuple[list[str], pl.DataFrame, pl.DataFrame]:
    """A primary key, perhaps empty or compound, and two tables with shuffled columns."""
    key = [f"key{i}" for i in range(draw(st.integers(0, 2)))]
    values = [f"value{i}" for i in range(draw(st.integers(1, 2)))]
    schema = dict.fromkeys(key, pl.Int64) | {
        column: draw(st.sampled_from(list(VALUES))) for column in values
    }
    row = st.fixed_dictionaries(
        dict.fromkeys(key, VALUES[pl.Int64])
        | {column: st.none() | VALUES[schema[column]] for column in values}
    )
    unique_keys = (lambda r: tuple(r[column] for column in key)) if key else None
    table = st.lists(row, max_size=10, unique_by=unique_keys)
    left = pl.DataFrame(draw(table), schema=schema)
    right = pl.DataFrame(draw(table), schema=schema)
    shuffled = st.permutations(list(schema))
    return key, left.select(draw(shuffled)), right.select(draw(shuffled))


def rows(df: pl.DataFrame, columns: list[str]) -> list[tuple[object, ...]]:
    """The rows of `df`, with NaN as a string, since the tool counts NaNs as equal."""
    return [
        tuple("NaN" if isinstance(v, float) and math.isnan(v) else v for v in row)
        for row in df.select(columns).rows()
    ]


@settings(max_examples=200, deadline=None)
@given(table_pairs())
def test_the_row_diff_is_complete_and_minimal(
    pair: tuple[list[str], pl.DataFrame, pl.DataFrame],
):
    """Test that the row diff in the report is complete and minimal.

    With a primary key, also test that no key is in a file twice, and that each key in
    both files is counted as one update.
    """
    key, left, right = pair
    columns = left.columns

    result = diff({"t": left}, {"t": right}, primary_keys={"t": key})

    left_only = rows(result.only_in_left["t"], columns)
    right_only = rows(result.only_in_right["t"], columns)
    assert_complete_and_minimal(
        rows(left, columns), rows(right, columns), left_only, right_only
    )
    if key:
        left_keys = result.only_in_left["t"].select(key)
        right_keys = result.only_in_right["t"].select(key)
        assert not left_keys.is_duplicated().any()
        assert not right_keys.is_duplicated().any()
        pk_diff = result.report.model_dump()["tables"]["t"]["row_diff"]["pk_diff"]
        assert pk_diff["changed_row_count"] == left_keys.join(right_keys, on=key).height
