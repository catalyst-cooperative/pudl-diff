"""A change to a table's primary key is reported.

The table is then compared as one without a primary key.
"""

import polars as pl
import pytest

from tests.unit.spec.helpers import diff

BOTH_PRIMARY_KEYS = pytest.mark.xfail(
    reason="Currently, only the left dataset's primary key is read."
)


@BOTH_PRIMARY_KEYS
def test_a_change_to_the_primary_key_is_a_change():
    """Test that changing only the primary key makes the table differ."""
    table = pl.DataFrame({"a": [1, 2], "b": ["x", "y"]})

    result = diff(
        {"t": table},
        {"t": table},
        primary_keys={"t": ["a"]},
        right_primary_keys={"t": ["a", "b"]},
    )

    assert not result.report.tables["t"].is_identical


@BOTH_PRIMARY_KEYS
def test_a_table_whose_primary_key_changed_is_compared_without_one():
    """Test that a changed row is then a delete and a create."""
    left = pl.DataFrame({"a": [1, 2], "b": ["x", "y"]})
    right = pl.DataFrame({"a": [1, 2], "b": ["x", "changed"]})

    result = diff(
        {"t": left},
        {"t": right},
        primary_keys={"t": ["a"]},
        right_primary_keys={"t": ["a", "b"]},
    )

    row_diff = result.report.model_dump()["tables"]["t"]["row_diff"]
    assert row_diff["non_pk_diff"]["symmetric_difference_count"] == 2
