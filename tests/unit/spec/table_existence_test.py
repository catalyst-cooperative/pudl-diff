"""Spec: report tables that appear or disappear."""

from pathlib import Path

import polars as pl
import pytest

from tests.unit.spec.helpers import diff


def test_tables_that_appear_or_disappear_are_reported(tmp_path: Path):
    """Tables in only one dataset are listed as removed or added, and not compared."""
    table = pl.DataFrame({"x": [1, 2]})

    result = diff(
        tmp_path,
        left={"kept": table, "removed": table},
        right={"kept": table, "added": table},
    )

    assert result.report.tables_only_in_left == ["removed"]
    assert result.report.tables_only_in_right == ["added"]
    assert list(result.report.tables) == ["kept"]


DATAPACKAGE_CENTRIC = pytest.mark.xfail(
    reason="Not yet: tables are listed from Parquet files, and added or removed tables "
    "don't count as changes. Planned for the datapackage-centric follow-up."
)


@DATAPACKAGE_CENTRIC
def test_an_added_or_removed_table_is_a_change(tmp_path: Path):
    """A dataset that only gained or lost a table isn't identical."""
    table = pl.DataFrame({"x": [1, 2]})

    result = diff(
        tmp_path, left={"kept": table, "removed": table}, right={"kept": table}
    )

    assert result.report.exit_code == 1


@DATAPACKAGE_CENTRIC
def test_datasets_with_no_tables_in_common_differ_by_every_table(tmp_path: Path):
    """With no tables in common, every table was removed or added: not an error."""
    table = pl.DataFrame({"x": [1, 2]})

    result = diff(tmp_path, left={"old": table}, right={"new": table})

    report = result.report
    assert (report.error, report.tables_only_in_left, report.tables_only_in_right) == (
        None,
        ["old"],
        ["new"],
    )


@DATAPACKAGE_CENTRIC
def test_a_listed_table_without_a_parquet_file_fails(tmp_path: Path):
    """The datapackage says which tables exist, so a missing file is an error."""
    table = pl.DataFrame({"x": [1, 2]})

    result = diff(tmp_path, left={"t": table}, right={"t": None})

    assert result.report.summary.failed_tables == ["t"]


@DATAPACKAGE_CENTRIC
def test_a_parquet_file_the_datapackage_does_not_list_is_ignored(tmp_path: Path):
    """A Parquet file that isn't in the datapackage isn't part of the dataset."""
    table = pl.DataFrame({"x": [1, 2]})
    for side in ("left", "right"):
        (tmp_path / side).mkdir()
        table.write_parquet(tmp_path / side / "unlisted.parquet")

    result = diff(tmp_path, left={"t": table}, right={"t": table})

    assert list(result.report.tables) == ["t"]
