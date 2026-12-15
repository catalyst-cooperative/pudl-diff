"""Comparing two small datasets as a user of the tool would, for the spec tests."""

import json
import tempfile
from collections import Counter
from collections.abc import Hashable, Sequence
from dataclasses import dataclass
from pathlib import Path

import polars as pl

from pudl_diff.datapackage import Datapackage, Field, Resource, TableSchema
from pudl_diff.dataset import PudlDiffDataset
from pudl_diff.dataset_report import PudlDiffReport
from pudl_diff.runner import run_dataset_diff
from pudl_diff.table_report import DiffOptions


@dataclass(frozen=True)
class StructuredDiff:
    """What a comparison leaves behind: the JSON report, and the Parquet files beside it.

    Spec tests assert only on this, never on the tool's internal objects, so that they
    keep describing the product however its implementation changes.
    """

    report: PudlDiffReport
    """The report, as it reads back from its JSON."""
    only_in_left: dict[str, pl.DataFrame]
    """Each table's rows from the left-only file the report names: deleted rows, and
    the left values of updated ones."""
    only_in_right: dict[str, pl.DataFrame]
    """The same, from the right-only file: created rows, and the right values."""


def _write_dataset(
    root: Path,
    tables: dict[str, pl.DataFrame | None],
    primary_keys: dict[str, list[str]],
    unlisted: dict[str, pl.DataFrame],
) -> PudlDiffDataset:
    root.mkdir()
    resources: list[Resource] = []
    for name, df in tables.items():
        columns = [] if df is None else df.columns
        schema = TableSchema(fields=[Field(name=column) for column in columns])
        if primary_keys.get(name):
            schema["primaryKey"] = primary_keys[name]
        resources.append(Resource(name=name, schema=schema))
        if df is not None:
            df.write_parquet(root / f"{name}.parquet")
    for name, df in unlisted.items():
        df.write_parquet(root / f"{name}.parquet")
    (root / "datapackage.json").write_text(json.dumps(Datapackage(resources=resources)))
    return PudlDiffDataset(root)


def diff(
    left: dict[str, pl.DataFrame | None],
    right: dict[str, pl.DataFrame | None],
    *,
    primary_keys: dict[str, list[str]] | None = None,
    right_primary_keys: dict[str, list[str]] | None = None,
    unlisted: dict[str, pl.DataFrame] | None = None,
    options: DiffOptions | None = None,
) -> StructuredDiff:
    """Compare two datasets built from the tables given, with `options`, or the defaults.

    Each dataset is a dict of table name to DataFrame, listed in its datapackage. A
    table whose DataFrame is `None` is listed, but has no Parquet file, and the
    `unlisted` tables have a Parquet file in both datasets, but aren't listed.
    `primary_keys` gives the key columns of the tables that have one, on both sides
    unless `right_primary_keys` gives the right side's.
    """
    primary_keys = primary_keys or {}
    right_primary_keys = (
        primary_keys if right_primary_keys is None else right_primary_keys
    )
    unlisted = unlisted or {}
    with tempfile.TemporaryDirectory() as tmp:
        output_path = Path(tmp) / "out"
        report = run_dataset_diff(
            _write_dataset(Path(tmp) / "left", left, primary_keys, unlisted),
            _write_dataset(Path(tmp) / "right", right, right_primary_keys, unlisted),
            output_path,
            options=options,
        )
        report = PudlDiffReport.model_validate_json(report.model_dump_json())
        only_in_left, only_in_right = {}, {}
        for name, table in report.tables.items():
            if table.row_diff and table.row_diff.left_only_parquet:
                path = output_path / table.row_diff.left_only_parquet.path
                only_in_left[name] = pl.read_parquet(path)
            if table.row_diff and table.row_diff.right_only_parquet:
                path = output_path / table.row_diff.right_only_parquet.path
                only_in_right[name] = pl.read_parquet(path)
    return StructuredDiff(report, only_in_left, only_in_right)


def assert_complete_and_minimal[T: Hashable](
    left: Sequence[T],
    right: Sequence[T],
    left_only: Sequence[T],
    right_only: Sequence[T],
) -> None:
    """Assert that `right_only - left_only == right - left`, and nothing is in both.

    Each is a multiset: the number of copies of a thing counts.
    """
    change = Counter(right_only)
    change.subtract(left_only)
    expected = Counter(right)
    expected.subtract(left)
    assert change == expected
    assert not set(left_only) & set(right_only)
