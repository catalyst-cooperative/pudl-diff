"""Rows are compared over the comparable columns.

Those are the columns with the same name and the same dtype on both sides. A column
that was created, deleted or changed its dtype is left out of the row diff, but is
still in the column diff.
"""

import polars as pl
import pytest

from tests.unit.spec.helpers import diff

COMPARABLE_COLUMNS = pytest.mark.xfail(
    reason="Currently, rows are only compared over the shared columns of PK tables "
    "where columns were created or deleted, and columns whose dtype changed don't get "
    "left out."
)


def test_rows_are_compared_over_shared_columns_with_a_primary_key():
    """Test that the columns on only one side are still in the column diff."""
    left = pl.DataFrame({"id": [1, 2], "v": ["a", "b"], "dropped": [0, 0]})
    right = pl.DataFrame({"id": [1, 2], "v": ["a", "changed"], "added": [0, 0]})

    result = diff({"t": left}, {"t": right}, primary_keys={"t": ["id"]})

    table = result.report.model_dump()["tables"]["t"]
    assert table["schema_diff"]["columns_only_in_left"] == ["dropped"]
    assert table["schema_diff"]["columns_only_in_right"] == ["added"]
    assert table["row_diff"]["pk_diff"]["column_changes"] == {"v": 1}


@COMPARABLE_COLUMNS
def test_rows_are_compared_over_shared_columns_without_a_primary_key():
    """Test that rows are compared over shared columns without a primary key."""
    left = pl.DataFrame({"x": [1, 2], "dropped": [0, 0]})
    right = pl.DataFrame({"x": [1, 3], "added": [0, 0]})

    result = diff({"t": left}, {"t": right})

    row_diff = result.report.model_dump()["tables"]["t"]["row_diff"]
    assert row_diff["non_pk_diff"]["symmetric_difference_count"] == 2


@COMPARABLE_COLUMNS
def test_a_column_whose_dtype_changed_is_left_out_without_a_primary_key():
    """Only `x` is compared, since `y` changed from strings to integers."""
    left = pl.DataFrame({"x": [1, 2], "y": ["a", "b"]})
    right = pl.DataFrame({"x": [1, 3], "y": [0, 0]})

    result = diff({"t": left}, {"t": right})

    row_diff = result.report.model_dump()["tables"]["t"]["row_diff"]
    assert row_diff["non_pk_diff"]["symmetric_difference_count"] == 2


@COMPARABLE_COLUMNS
def test_a_column_whose_dtype_changed_is_left_out_with_a_primary_key():
    """Only `w`'s change counts, since `v` changed from strings to integers."""
    left = pl.DataFrame({"id": [1, 2], "v": ["a", "b"], "w": [0, 0]})
    right = pl.DataFrame({"id": [1, 2], "v": [0, 0], "w": [0, 1]})

    result = diff({"t": left}, {"t": right}, primary_keys={"t": ["id"]})

    row_diff = result.report.model_dump()["tables"]["t"]["row_diff"]
    assert row_diff["pk_diff"]["column_changes"] == {"w": 1}


@COMPARABLE_COLUMNS
def test_a_widened_column_is_left_out_too():
    """A widened column should be looked into, whether by accident or on purpose."""
    left = pl.DataFrame({"id": [1, 2], "v": [1, 2], "w": [0, 0]})
    right = pl.DataFrame({"id": [1, 2], "v": [1.0, 2.5], "w": [0, 1]})

    result = diff({"t": left}, {"t": right}, primary_keys={"t": ["id"]})

    row_diff = result.report.model_dump()["tables"]["t"]["row_diff"]
    assert row_diff["pk_diff"]["column_changes"] == {"w": 1}


@COMPARABLE_COLUMNS
def test_a_key_column_whose_dtype_changed_leaves_the_table_without_a_key():
    """With `id` no longer comparable, rows are matched on `v` alone."""
    left = pl.DataFrame({"id": [1, 2], "v": ["x", "y"]})
    right = pl.DataFrame({"id": ["1", "2"], "v": ["x", "changed"]})

    result = diff({"t": left}, {"t": right}, primary_keys={"t": ["id"]})

    row_diff = result.report.model_dump()["tables"]["t"]["row_diff"]
    assert row_diff["non_pk_diff"]["symmetric_difference_count"] == 2
