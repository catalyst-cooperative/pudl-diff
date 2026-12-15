"""Floating point values within the tolerance (`rtol` and `atol`) are equal."""

import polars as pl
import pytest

from tests.unit.spec.helpers import diff


@pytest.mark.parametrize("key", [["id"], []], ids=["primary key", "no primary key"])
@pytest.mark.parametrize(
    ("left_value", "right_value", "identical"),
    [(1.0, 1.000001, True), (0.0, 1e-9, True), (1.0, 1.1, False)],
    ids=["within rtol", "within atol", "outside both"],
)
def test_floats_are_equal_only_within_the_tolerance(
    key: list[str], left_value: float, right_value: float, identical: bool
):
    """The default tolerance is `rtol=1e-5` and `atol=1e-8`."""
    left = pl.DataFrame({"id": [1], "v": [left_value]})
    right = pl.DataFrame({"id": [1], "v": [right_value]})

    result = diff({"t": left}, {"t": right}, primary_keys={"t": key})

    assert result.report.tables["t"].is_identical is identical
