"""Comparing two datasets, whose tables are those their datapackages list."""

import polars as pl
import pytest

from tests.unit.spec.helpers import assert_complete_and_minimal, diff

ADDED_TABLES_ARE_CHANGES = pytest.mark.xfail(
    reason="Currently, tables on only one side don't count towards `is_identical`, "
    "and if no tables are on both sides, that's an error."
)
DATAPACKAGE_LISTS_TABLES = pytest.mark.xfail(
    reason="Currently, a dataset's tables are whatever Parquet files are around, "
    "not those its datapackage lists."
)
TABLE = pl.DataFrame({"x": [1, 2]})


def test_tables_that_appear_or_disappear_are_reported():
    """Test that the diff of the tables' names is complete and minimal."""
    result = diff({"kept": TABLE, "removed": TABLE}, {"kept": TABLE, "added": TABLE})

    assert_complete_and_minimal(
        left=["kept", "removed"],
        right=["kept", "added"],
        left_only=result.report.tables_only_in_left,
        right_only=result.report.tables_only_in_right,
    )
    assert list(result.report.tables) == ["kept"]


@ADDED_TABLES_ARE_CHANGES
def test_an_added_or_removed_table_is_a_change():
    """Test that gaining or losing a table makes the datasets differ."""
    result = diff({"kept": TABLE, "removed": TABLE}, {"kept": TABLE})

    assert result.report.exit_code == 1


@ADDED_TABLES_ARE_CHANGES
def test_datasets_with_no_tables_in_common_differ_by_every_table():
    """Test that this is a difference, not an error."""
    result = diff({"removed": TABLE}, {"added": TABLE})

    report = result.report
    reported = {
        "error": report.error,
        "deleted": report.tables_only_in_left,
        "created": report.tables_only_in_right,
    }
    assert reported == {"error": None, "deleted": ["removed"], "created": ["added"]}


@DATAPACKAGE_LISTS_TABLES
def test_a_listed_table_without_a_parquet_file_fails():
    """Test that a listed table with no Parquet file fails to compare."""
    result = diff({"t": TABLE}, {"t": None})

    assert result.report.summary.failed_tables == ["t"]


@DATAPACKAGE_LISTS_TABLES
def test_a_parquet_file_the_datapackage_does_not_list_is_ignored():
    """Test that an unlisted Parquet file is ignored."""
    result = diff({"t": TABLE}, {"t": TABLE}, unlisted={"unlisted": TABLE})

    assert list(result.report.tables) == ["t"]
