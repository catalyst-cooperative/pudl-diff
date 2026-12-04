"""Tests of downloading datasets to local disk."""

import contextlib
import zipfile
from collections.abc import Iterator
from pathlib import Path

import pytest
from pytest_mock import MockerFixture
from upath import UPath

from pudl_diff.dataset import PudlDiffDataset
from pudl_diff.download import _patient, download

FILES = {
    "datapackage.json": b'{"resources": []}',
    "a.parquet": b"aaa",
    "b.parquet": b"bbbb",
}


def _contents(root: Path) -> dict[str, bytes]:
    return {path.name: path.read_bytes() for path in root.iterdir()}


@pytest.fixture(autouse=True)
def sleep(mocker: MockerFixture):
    """Don't wait between attempts to copy a file."""
    return mocker.patch("time.sleep")


@pytest.fixture
def remote(tmp_path) -> Iterator[UPath]:
    """A dataset in an in-memory filesystem, standing in for a remote one."""
    root = UPath(f"memory://{tmp_path.name}/dataset")
    root.mkdir(parents=True)
    for name, data in FILES.items():
        (root / name).write_bytes(data)
    yield root
    root.fs.rm(root.path, recursive=True)


@pytest.fixture(params=["directory", "local_zip", "remote_zip"])
def source(request, tmp_path, remote) -> UPath:
    """Each kind of dataset that has to be copied, with the same files."""
    if request.param == "directory":
        return remote
    path = tmp_path / "pudl_parquet.zip"
    with zipfile.ZipFile(path, "w") as zf:
        for name, data in FILES.items():
            zf.writestr(name, data)
        zf.writestr("nested/c.parquet", b"c")
    if request.param == "local_zip":
        return UPath(path)
    destination = remote.parent / path.name
    destination.write_bytes(path.read_bytes())
    return destination


def _download(
    dataset: PudlDiffDataset, directory: Path | None = None
) -> dict[str, bytes]:
    """Download a dataset, and return what the copy held."""
    with download(dataset, directory) as copy:
        return _contents(Path(copy.root.path))


class _Subclass(PudlDiffDataset):
    pass


def test_temporary_copy_is_removed_even_on_error(source):
    """A temporary copy keeps the class and display root, and doesn't outlive use."""
    original = _Subclass(source)

    with contextlib.suppress(KeyError), download(original) as copy:
        root = Path(copy.root.path)
        assert _contents(root) == FILES
        raise KeyError

    assert isinstance(copy, _Subclass)
    assert copy.display_root == original.display_root
    assert not root.exists()


def test_named_directory_is_created_overwritten_and_kept(source, tmp_path):
    """A named directory is filled again each time, and not removed."""
    original = PudlDiffDataset(source)
    target = tmp_path / "new" / "copy"
    for _ in range(2):
        with download(original, target):
            pass
        assert _contents(target) == FILES
        (target / "a.parquet").write_bytes(b"stale")


def test_only_requested_tables_are_copied(source):
    """Missing tables are left for the comparison to report."""
    original = PudlDiffDataset(source)

    with download(original, table_names=["a", "a", "missing"]) as copy:
        assert set(_contents(Path(copy.root.path))) == {
            "a.parquet",
            "datapackage.json",
        }


def test_leftover_tables_are_refused(source, tmp_path):
    """Stale tables would be compared as part of the dataset."""
    original = PudlDiffDataset(source)
    target = tmp_path / "copy"
    target.mkdir()
    (target / "old.parquet").write_bytes(b"old")

    with pytest.raises(ValueError, match=r"old\.parquet"):
        _download(original, target)
    # A table that isn't being compared doesn't matter.
    with download(original, target, ["a"]):
        pass


def test_local_directory_is_only_copied_into_a_named_one(tmp_path):
    """A local dataset is already local."""
    source = tmp_path / "source"
    source.mkdir()
    (source / "a.parquet").write_bytes(b"aaa")
    original = PudlDiffDataset(source)
    target = tmp_path / "copy"
    target.mkdir()
    # A descriptor left over from something else mustn't describe this copy.
    (target / "datapackage.json").write_text("{}")

    with download(original) as copy:
        assert copy is original
    with download(original, target):
        assert _contents(target) == {"a.parquet": b"aaa"}
    with pytest.raises(ValueError, match="itself"):
        _download(original, source)


@pytest.mark.parametrize("kind", ["directory", "archive"])
def test_a_dataset_without_tables_is_an_error(kind, remote, tmp_path):
    """An empty copy means the root is wrong."""
    if kind == "archive":
        root = tmp_path / "empty.zip"
        zipfile.ZipFile(root, "w").close()
    else:
        root = remote.parent / "empty"

    with pytest.raises(FileNotFoundError):
        _download(PudlDiffDataset(root))


def test_an_incomplete_download_is_an_error(remote, tmp_path, mocker: MockerFixture):
    """A truncated file is never left under its real name."""
    mocker.patch.object(
        type(remote.fs),
        "get_file",
        lambda _self, _source, destination: Path(destination).write_bytes(b""),
    )
    target = tmp_path / "copy"

    original = PudlDiffDataset(remote)
    with pytest.raises(OSError, match="Only copied"):
        _download(original, target)

    assert not list(target.iterdir())


def test_an_archive_without_a_descriptor_can_be_copied(tmp_path):
    """As for a directory, the comparison falls back on other metadata."""
    path = tmp_path / "bare.zip"
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("a.parquet", b"aaa")

    assert _download(PudlDiffDataset(path)) == {"a.parquet": b"aaa"}


@pytest.mark.parametrize(
    ("errors", "attempts", "succeeds"),
    [
        ([TimeoutError(), TimeoutError()], 3, True),
        ([TimeoutError()] * 4, 4, False),
        ([PermissionError()], 1, False),
    ],
)
def test_a_failed_file_is_tried_again(
    tmp_path, remote, mocker: MockerFixture, errors, attempts, succeeds
):
    """Passing failures are retried a few times, and others not at all."""
    pending = list(errors)
    calls = []

    def get_file(_self, _source, destination):
        calls.append(destination)
        if pending:
            raise pending.pop(0)
        Path(destination).write_bytes(FILES["a.parquet"])

    mocker.patch.object(type(remote.fs), "get_file", get_file)
    (remote / "b.parquet").unlink()
    (remote / "datapackage.json").unlink()
    outcome = contextlib.nullcontext() if succeeds else pytest.raises(type(errors[0]))

    with outcome:
        _download(PudlDiffDataset(remote), tmp_path / "copy")

    assert len(calls) == attempts


@pytest.mark.parametrize(
    ("root", "options", "expected"),
    [
        ("s3://bucket/f", {}, {"connect_timeout": 30, "read_timeout": 120}),
        (
            "s3://bucket/f",
            {"config_kwargs": {"read_timeout": 5}},
            {"connect_timeout": 30, "read_timeout": 5},
        ),
        ("gs://bucket/f", {}, None),
    ],
)
def test_s3_is_given_longer_to_respond(root, options, expected):
    """Only S3's timeouts are lengthened, and not ones that were asked for."""
    patient = _patient(UPath(root, **options))

    assert patient.storage_options.get("config_kwargs") == expected
