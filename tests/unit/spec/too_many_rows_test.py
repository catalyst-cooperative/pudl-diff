"""A table with more rows than `max_compare_rows` isn't compared by row."""

import polars as pl

from pudl_diff.table_report import DiffOptions
from tests.unit.spec.helpers import diff


def test_a_table_too_large_to_compare_says_so_and_is_not_identical():
    """Its rows weren't checked, so it isn't identical, even though they're the same."""
    table = pl.DataFrame({"x": [1, 2, 3]})

    result = diff({"t": table}, {"t": table}, options=DiffOptions(max_compare_rows=2))

    table = result.report.model_dump()["tables"]["t"]
    assert table["row_diff"]["non_pk_diff"]["skipped_reason"] == "too_many_rows"
    assert "t" not in result.only_in_left
    assert not table["is_identical"]
