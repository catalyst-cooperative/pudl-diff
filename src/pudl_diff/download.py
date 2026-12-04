"""Downloading a dataset to local disk before comparing it.

A comparison scans each large table several times, so reading a remote dataset in
place transfers much of it more than once. Copying it first transfers each file once.
A dataset in a zip archive has to be extracted before it can be compared at all.
"""

import contextlib
import logging
import os
import shutil
import tempfile
import time
import zipfile
from collections.abc import Generator, Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from upath import UPath

from pudl_diff.dataset import PudlDiffDataset
from pudl_diff.logs import get_logger

logger: logging.Logger = get_logger(__name__)

MAX_DOWNLOADS = 8
"""How many files are copied at once."""
_ARCHIVE_DESCRIPTOR_NAME = "datapackage.json"
"""What PUDL's Parquet archives call their datapackage descriptor."""
_PARTIAL_SUFFIX = ".partial"
"""Ends the name of a file while it's being written."""
_ATTEMPTS = 4
"""How many times to try copying a file before giving up."""
_RETRY_DELAY = 2.0
"""Seconds to wait before the first retry, doubling before each one after it."""
_S3_TIMEOUTS = {"connect_timeout": 30, "read_timeout": 120}
"""s3fs's own are a few seconds, which large files on a busy connection exceed."""


def is_archive(dataset: PudlDiffDataset) -> bool:
    """Whether a dataset's root is a zip archive, which has to be extracted."""
    return dataset.root.name.endswith(".zip") and not dataset.root.is_dir()


def is_remote(dataset: PudlDiffDataset) -> bool:
    """Whether a dataset is somewhere other than the local filesystem."""
    return dataset.root.protocol not in ("", "file", "local")


@contextlib.contextmanager
def download[DatasetT: PudlDiffDataset](
    dataset: DatasetT,
    directory: str | os.PathLike[str] | None = None,
    table_names: Sequence[str] = (),
) -> Generator[DatasetT]:
    """Download a dataset to local disk, to compare the copy in its place.

    The copy is of the same class as `dataset`, and reports on it record the same
    root as reports on `dataset` would. A dataset whose root is a zip archive is
    extracted. Any file that can't be copied in full raises an error, so that a
    partial copy is never compared.

    Args:
        dataset: The dataset to copy, whose root is a directory or a zip archive,
            local or remote. Storage options needed to read it, such as credentials,
            are those of its `root`.
        directory: Where to put the copy. It is created if necessary, files already
            in it are overwritten, and it is left in place. By default the copy goes
            into a temporary directory, which is removed on exit. A local dataset
            that isn't an archive is only copied if a directory is given.
        table_names: The tables to copy. By default, every table that
            `dataset.parquet_table_names()` lists, or every one in an archive.
            Tables that the dataset doesn't have are skipped.

    Yields:
        The local copy, or `dataset` itself if it didn't need copying.

    Raises:
        ValueError: If `directory` is the dataset's own root, or holds Parquet files
            that would be mistaken for ones belonging to the dataset.
        OSError: If the dataset can't be read, or a file can't be copied in full.
        zipfile.BadZipFile: If an archive is damaged.
    """
    if directory is None and not is_archive(dataset) and not is_remote(dataset):
        yield dataset
        return

    with contextlib.ExitStack() as cleanup:
        if directory is None:
            target = Path(
                cleanup.enter_context(
                    tempfile.TemporaryDirectory(prefix="pudl_diff_download_")
                )
            )
        else:
            target = Path(directory).expanduser()
            target.mkdir(parents=True, exist_ok=True)
        target = target.resolve()
        if not is_remote(dataset) and target == Path(dataset.root.path).resolve():
            raise ValueError(f"Can't copy the dataset at {target} onto itself.")

        logger.info(f"Copying {dataset.root} to {target}.")
        if is_archive(dataset):
            descriptor_name = _ARCHIVE_DESCRIPTOR_NAME
            _extract(dataset.root, target, table_names)
        else:
            descriptor_name = dataset.descriptor_name
            _copy_tables(dataset, target, table_names)
        yield type(dataset)(
            target,
            descriptor_name=descriptor_name,
            display_root=dataset.display_root,
        )


def _check_leftovers(
    target: Path, copied: set[str], table_names: Sequence[str]
) -> None:
    """Refuse to leave files in `target` that would pass for part of the dataset."""
    present = {path.name for path in target.glob("*.parquet")}
    if table_names:
        present &= {f"{name}.parquet" for name in table_names}
    if leftovers := sorted(present - copied):
        raise ValueError(
            f"{target} holds Parquet files that aren't in the dataset being copied "
            f"there, and would be compared as if they were: {', '.join(leftovers)}. "
            "Remove them, or use another directory."
        )


def _patient(source: UPath) -> UPath:
    """`source`, allowing longer for S3 to respond, unless it says how long to."""
    if source.protocol not in ("s3", "s3a"):
        return source
    given = source.storage_options.get("config_kwargs", {})
    return UPath(source, config_kwargs=_S3_TIMEOUTS | given)


def _copy_file(source: UPath, destination: Path) -> None:
    """Copy one file, trying again if that fails for a reason that might pass."""
    source = _patient(source)
    for attempt in range(1, _ATTEMPTS):
        try:
            _copy_once(source, destination)
        except FileNotFoundError, PermissionError:
            raise
        # Storage libraries raise many unrelated types of exception.
        except Exception as e:  # noqa: BLE001
            logger.warning(
                f"Attempt {attempt} of {_ATTEMPTS} to copy {source} failed, retrying: "
                f"{type(e).__name__}: {e}"
            )
            time.sleep(_RETRY_DELAY * 2 ** (attempt - 1))
        else:
            return
    _copy_once(source, destination)


def _copy_once(source: UPath, destination: Path) -> None:
    """Copy one file, which only gets its name once all of it has arrived."""
    partial = destination.with_name(destination.name + _PARTIAL_SUFFIX)
    try:
        expected = source.stat().st_size
        source.fs.get_file(source.path, str(partial))
        if (actual := partial.stat().st_size) != expected:
            raise OSError(
                f"Only copied {actual:,} of the {expected:,} bytes of {source}."
            )
        partial.replace(destination)
    finally:
        partial.unlink(missing_ok=True)


def _copy_tables(
    dataset: PudlDiffDataset, target: Path, table_names: Sequence[str]
) -> None:
    """Copy a dataset's descriptor and tables into `target`."""
    if table_names:
        tables = [
            name
            for name in dict.fromkeys(table_names)
            if dataset.table_path(name).exists()
        ]
    else:
        tables = dataset.parquet_table_names()
        if not tables:
            raise FileNotFoundError(f"No Parquet files found in {dataset.root}.")
    sources = [dataset.table_path(name) for name in tables]
    _check_leftovers(target, {source.name for source in sources}, table_names)

    # A dataset without a descriptor can still be compared, but one left over from
    # something else mustn't describe it.
    descriptor = dataset.root / dataset.descriptor_name
    if descriptor.exists():
        sources.append(descriptor)
    else:
        (target / dataset.descriptor_name).unlink(missing_ok=True)

    def copy(source: UPath) -> None:
        _copy_file(source, target / source.name)

    executor = ThreadPoolExecutor(max_workers=MAX_DOWNLOADS)
    try:
        list(executor.map(copy, sources))
    finally:
        # After a failure, don't start on the files still waiting.
        executor.shutdown(cancel_futures=True)


def _extract(archive: UPath, target: Path, table_names: Sequence[str]) -> None:
    """Extract a dataset's descriptor and tables from a zip archive into `target`."""
    with tempfile.TemporaryDirectory(prefix="pudl_diff_zip_") as scratch:
        if archive.protocol in ("", "file", "local"):
            local_archive = Path(archive.path)
        else:
            local_archive = Path(scratch) / archive.name
            _copy_file(archive, local_archive)
        with zipfile.ZipFile(local_archive) as zf:
            # Only files at the top level, so nothing is written outside `target`.
            members = [name for name in zf.namelist() if Path(name).name == name]
            tables = [name for name in members if name.endswith(".parquet")]
            if table_names:
                wanted = {f"{name}.parquet" for name in table_names}
                tables = [name for name in tables if name in wanted]
            elif not tables:
                raise FileNotFoundError(f"No Parquet files found in {archive}.")
            _check_leftovers(target, set(tables), table_names)
            (target / _ARCHIVE_DESCRIPTOR_NAME).unlink(missing_ok=True)
            if _ARCHIVE_DESCRIPTOR_NAME in members:
                tables.append(_ARCHIVE_DESCRIPTOR_NAME)
            for name in tables:
                partial = target / f"{name}{_PARTIAL_SUFFIX}"
                try:
                    with zf.open(name) as source, partial.open("wb") as destination:
                        shutil.copyfileobj(source, destination)
                    partial.replace(target / name)
                finally:
                    partial.unlink(missing_ok=True)
