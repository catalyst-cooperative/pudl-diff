"""Comparing two small datasets as a user of the tool would, for the spec tests.

This is a plain function rather than a fixture, so that the tests calling it are
type checked without annotating their arguments.
"""

import json
from dataclasses import dataclass
from pathlib import Path

import polars as pl

from pudl_diff.datapackage import Datapackage, Field, Resource, TableSchema
from pudl_diff.dataset import PudlDiffDataset
from pudl_diff.dataset_report import PudlDiffReport
from pudl_diff.runner import run_dataset_diff


@dataclass(frozen=True)
class StructuredDiff:
    """What a comparison leaves behind: the JSON report, and the Parquet files beside it.

    Spec tests assert only on this, never on the tool's internal objects, so that they
    keep describing the product however its implementation changes.
    """

    report: PudlDiffReport
    """The report, as it reads back from its JSON."""
    output_path: Path
    """The directory holding the Parquet files of the differing rows."""

    def only_in_left(self, table_name: str) -> pl.DataFrame:
        """The rows of `table_name` only in the left table, from the file the report names.

        For a table with a primary key, they include the old values of updated rows.
        """
        return self._read(table_name, "left")

    def only_in_right(self, table_name: str) -> pl.DataFrame:
        """The same as `only_in_left()`, for the right table: created and new values."""
        return self._read(table_name, "right")

    def _read(self, table_name: str, side: str) -> pl.DataFrame:
        row_diff = self.report.tables[table_name].row_diff
        assert row_diff is not None
        output = (
            row_diff.left_only_parquet
            if side == "left"
            else row_diff.right_only_parquet
        )
        assert output is not None
        return pl.read_parquet(self.output_path / output.path)


def _write_dataset(
    root: Path,
    tables: dict[str, pl.DataFrame | None],
    primary_keys: dict[str, list[str]],
) -> PudlDiffDataset:
    root.mkdir(parents=True, exist_ok=True)
    resources: list[Resource] = []
    for name, df in tables.items():
        columns = [] if df is None else df.columns
        schema = TableSchema(fields=[Field(name=column) for column in columns])
        if primary_keys.get(name):
            schema["primaryKey"] = primary_keys[name]
        resources.append(Resource(name=name, schema=schema))
        if df is not None:
            df.write_parquet(root / f"{name}.parquet")
    datapackage = Datapackage(resources=resources)
    (root / "datapackage.json").write_text(json.dumps(datapackage))
    return PudlDiffDataset(root)


def diff(
    tmp_path: Path,
    left: dict[str, pl.DataFrame | None],
    right: dict[str, pl.DataFrame | None],
    primary_keys: dict[str, list[str]] | None = None,
) -> StructuredDiff:
    """Compare two datasets built from the tables given, with the default options.

    Each dataset is a dict of table name to DataFrame, listed in its datapackage and
    written to `tmp_path / "left"` or `tmp_path / "right"`, so call this at most once
    per test. A table whose DataFrame is `None` is listed, but has no Parquet file.
    Files already in those directories are left there. `primary_keys` gives the key
    columns of the tables that have one, the same on both sides.
    """
    primary_keys = primary_keys or {}
    output_path = tmp_path / "out"
    report = run_dataset_diff(
        _write_dataset(tmp_path / "left", left, primary_keys),
        _write_dataset(tmp_path / "right", right, primary_keys),
        output_path,
    )
    return StructuredDiff(
        report=PudlDiffReport.model_validate_json(report.model_dump_json()),
        output_path=output_path,
    )
