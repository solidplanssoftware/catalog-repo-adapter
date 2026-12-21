"""How a test run is told to isolate a tier by directory, and which writes are counted."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from repo_adapter_api import RepositoryConfigDocument

from pytest_tool import tool
from pytest_tool.__tests__.document import configuration, run_tiers
from pytest_tool.pytest_plugins.directory_isolation import (
    database_path,
    directory_of,
    outside_roots,
    written_path,
)


def _config(**values: object) -> RepositoryConfigDocument:
    """The config as an adapter receives it: the serialized document."""
    return values


def test_a_run_holding_a_directory_isolated_tier_loads_the_plugin_naming_it() -> None:
    command = tool.test(
        configuration=configuration,
        paths=[Path("pkg")],
        tiers=run_tiers(directory_isolated=["unit", "integration"]),
    )

    assert command is not None
    flag, _bootstrap, plugin_directory, *rest = command.args
    assert flag == "-c"
    assert (Path(plugin_directory) / "directory_isolation.py").is_file()
    assert rest[:7] == [
        "-p",
        "directory_isolation",
        # One argument: given apart, the directory is collected as a path.
        f"--writable-directory={tool.writable_directory(configuration=configuration)}",
        "--directory-isolated-tier",
        "unit",
        "--directory-isolated-tier",
        "integration",
    ]


def test_a_run_holding_no_directory_isolated_tier_loads_no_plugin() -> None:
    """Which tiers are directory-isolated is the repository's declaration, handed to the run."""
    command = tool.test(configuration=configuration, paths=[Path("pkg")])

    assert command is not None
    assert "directory_isolation" not in command.args


@pytest.mark.parametrize(
    ("database", "path"),
    [
        ("", None),
        (":memory:", None),
        ("records.db", "records.db"),
        ("file:records.db", "records.db"),
        ("file:///C:/work/records.db", "C:/work/records.db"),
        ("file:/srv/records.db?cache=shared", "/srv/records.db"),
        # A database opened read-only, or in memory, writes nothing.
        ("file:///C:/work/records.db?mode=ro", None),
        ("file:shared?mode=memory&cache=shared", None),
    ],
)
def test_a_database_s_file_is_read_off_its_name(
    database: str, path: str | None
) -> None:
    assert database_path(database=database) == path


def test_an_open_is_a_write_only_where_its_mode_or_flags_write() -> None:
    assert written_path(event="open", args=("a.txt", "r", os.O_RDONLY)) is None
    assert written_path(event="open", args=("a.txt", "w", os.O_WRONLY)) == "a.txt"
    assert written_path(event="open", args=("a.txt", None, os.O_CREAT)) == "a.txt"
    assert written_path(event="open", args=("a.txt", "rb+", None)) == "a.txt"


def test_making_a_directory_already_there_writes_nothing(tmp_path: Path) -> None:
    assert written_path(event="os.mkdir", args=(str(tmp_path), 0o777, -1)) is None
    made = tmp_path / "new"
    assert written_path(event="os.mkdir", args=(str(made), 0o777, -1)) == str(made)


def test_a_rename_writes_its_destination() -> None:
    assert written_path(event="os.rename", args=("from", "to", -1, -1)) == "to"


def test_a_name_beside_a_directory_descriptor_is_that_directory_s(
    tmp_path: Path,
) -> None:
    """`shutil.rmtree` removes by name inside a directory it holds open."""
    absolute = str(tmp_path / "a.txt")
    assert written_path(event="os.remove", args=(absolute, 7)) == absolute
    assert written_path(event="os.remove", args=("a.txt", -1)) == "a.txt"
    if directory_of(descriptor=0) is None:
        # A platform that cannot read a descriptor back judges no such write.
        assert written_path(event="os.remove", args=("a.txt", 7)) is None
        return
    descriptor = os.open(tmp_path, os.O_RDONLY)
    try:
        removed = written_path(event="os.remove", args=("a.txt", descriptor))
        renamed = written_path(
            event="os.rename", args=("b.txt", "c.txt", descriptor, descriptor)
        )
    finally:
        os.close(descriptor)
    assert Path(str(removed)) == tmp_path / "a.txt"
    assert Path(str(renamed)) == tmp_path / "c.txt"


def test_only_a_path_outside_every_root_is_counted(tmp_path: Path) -> None:
    root = os.path.normcase(os.path.realpath(tmp_path / "temp"))
    inside = tmp_path / "temp" / "deep" / "a.txt"
    outside = tmp_path / "elsewhere" / "a.txt"
    # A sibling sharing the root's name as a prefix is outside it.
    sibling = tmp_path / "temp-other" / "a.txt"
    assert outside_roots(path=inside, roots=(root,)) is None
    assert outside_roots(path=str(outside), roots=(root,)) is not None
    assert outside_roots(path=sibling, roots=(root,)) is not None


def test_bytecode_and_descriptors_are_never_counted(tmp_path: Path) -> None:
    root = os.path.normcase(os.path.realpath(tmp_path / "temp"))
    bytecode = tmp_path / "src" / "__pycache__" / "a.cpython-313.pyc"
    assert outside_roots(path=bytecode, roots=(root,)) is None
    assert outside_roots(path=3, roots=(root,)) is None
