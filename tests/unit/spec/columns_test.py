"""The diff of the columns is complete and minimal."""

import polars as pl
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from tests.unit.spec.helpers import assert_complete_and_minimal, diff

DTYPES = [
    pl.Int64(),
    pl.Float64(),
    pl.String(),
    pl.Boolean(),
    pl.Enum(["a", "b"]),
    pl.Enum(["a", "b", "c"]),
]
"""The dtypes columns are drawn from, including two enums that differ only in values."""

schemas = st.dictionaries(
    st.sampled_from(["w", "x", "y", "z"]), st.sampled_from(DTYPES), min_size=1
)
"""Strategy for a table's columns, from so few names that two tables often share some."""


@pytest.mark.xfail(
    reason="Currently, the report records only the names of created and deleted "
    "columns, not their dtypes."
)
@settings(max_examples=200, deadline=None)
@given(schemas, schemas)
def test_the_column_diff_is_complete_and_minimal(
    left: dict[str, pl.DataType], right: dict[str, pl.DataType]
):
    """Test that the column diff in the report is complete and minimal.

    A column is a name and a dtype. The report gives no dtype for a created or
    deleted column, so those are `None` here.
    """
    result = diff({"t": pl.DataFrame(schema=left)}, {"t": pl.DataFrame(schema=right)})

    schema_diff = result.report.tables["t"].schema_diff
    assert schema_diff is not None
    updated = schema_diff.dtype_changes.items()
    assert_complete_and_minimal(
        left=[(name, str(dtype)) for name, dtype in left.items()],
        right=[(name, str(dtype)) for name, dtype in right.items()],
        left_only=[(name, None) for name in schema_diff.columns_only_in_left]
        + [(name, left_dtype) for name, (left_dtype, _) in updated],
        right_only=[(name, None) for name in schema_diff.columns_only_in_right]
        + [(name, right_dtype) for name, (_, right_dtype) in updated],
    )


def test_a_change_to_an_enums_values_is_a_dtype_change():
    """Test that an enum that gained a value changed its dtype.

    This is a rare case in the property test, so we have an explicit example to make
    sure we're testing it.
    """
    result = diff(
        {"t": pl.DataFrame(schema={"e": pl.Enum(["a", "b"])})},
        {"t": pl.DataFrame(schema={"e": pl.Enum(["a", "b", "c"])})},
    )

    schema_diff = result.report.tables["t"].schema_diff
    assert schema_diff is not None
    assert schema_diff.dtype_changes == {
        "e": ("Enum(categories=['a', 'b'])", "Enum(categories=['a', 'b', 'c'])")
    }
