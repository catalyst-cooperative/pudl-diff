"""Integration tests comparing PUDL's published outputs, read from S3.

These need network access. They compare the latest stable release with the last
nightly build, so the data changes from day to day: they check that the comparisons
work, and agree however the data is read, not what differences they find.
"""

import os
import sys
from pathlib import Path

import pytest
from pytest_console_scripts import ScriptRunner

from pudl_diff.dataset_report import PudlDiffReport

# Every run reads from the public bucket, so CI only does so on one platform.
pytestmark = [
    pytest.mark.network,
    pytest.mark.skipif(
        "CI" in os.environ and sys.platform != "linux",
        reason="CI only reads PUDL's public data on Linux.",
    ),
]

STABLE = "s3://pudl.catalyst.coop/stable"
NIGHTLY = "s3://pudl.catalyst.coop/nightly"
TABLES = (
    "core_eia__entity_plants",
    "core_eia860__scd_boilers",
    "out_eia__yearly_utilities",
    "core_ferc1__yearly_steam_plants_sched402",
)
"""Tables of a few MB at most, so that the tests don't transfer much data."""


def _anonymous_env() -> dict[str, str]:
    """An environment without AWS credentials, like that of a member of the public."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("AWS_")}
    return env | {
        "AWS_CONFIG_FILE": os.devnull,
        "AWS_SHARED_CREDENTIALS_FILE": os.devnull,
        "AWS_EC2_METADATA_DISABLED": "true",
        # The output has emoji, which Windows' default encoding can't represent.
        "PYTHONUTF8": "1",
    }


def _results(report: PudlDiffReport) -> dict[str, object]:
    """The findings of a report, leaving out timings and other incidentals.

    The files of differing rows are left out, since the order of their rows, and so
    their contents' hashes, needn't be the same from one comparison to the next.
    """
    return {
        name: (
            table.is_identical,
            table.schema_diff,
            table.row_count_diff,
            table.row_diff
            and table.row_diff.model_dump(
                exclude={"left_only_parquet", "right_only_parquet"}
            ),
        )
        for name, table in report.tables.items()
    }


def _compare(script_runner: ScriptRunner, out: Path, *args: str) -> PudlDiffReport:
    """Compare stable with nightly using the CLI, and return its report."""
    ret = script_runner.run(
        ["pudl_diff", *TABLES, "-l", STABLE, "-r", NIGHTLY, "-o", str(out), *args],
        env=_anonymous_env(),
    )
    # 0 or 1, depending on whether the data has changed since the release.
    assert ret.returncode in (0, 1), ret.stderr
    report = PudlDiffReport.model_validate_json(
        (out / "pudl_diff_report.json").read_text(encoding="utf-8")
    )
    assert report.success
    assert set(report.tables) == set(TABLES)
    assert report.left_dataset.root == STABLE
    assert report.right_dataset.root == NIGHTLY
    return report


@pytest.mark.script_launch_mode("subprocess")
def test_remote_and_downloaded_comparisons_agree(
    script_runner: ScriptRunner, tmp_path: Path
) -> None:
    """Reading from S3 and downloading first find the same things."""
    remote = _compare(script_runner, tmp_path / "remote")
    left_dir, right_dir = tmp_path / "stable", tmp_path / "nightly"
    downloaded = _compare(
        script_runner,
        tmp_path / "downloaded",
        *("--left-dir", str(left_dir), "--right-dir", str(right_dir)),
    )

    for directory in (left_dir, right_dir):
        assert {p.stem for p in directory.glob("*.parquet")} == set(TABLES)
    assert _results(downloaded) == _results(remote)


@pytest.mark.script_launch_mode("subprocess")
def test_download_into_temporary_directories(
    script_runner: ScriptRunner, tmp_path: Path
) -> None:
    """`--download` works against the public bucket without credentials."""
    _compare(script_runner, tmp_path / "out", "--download")
