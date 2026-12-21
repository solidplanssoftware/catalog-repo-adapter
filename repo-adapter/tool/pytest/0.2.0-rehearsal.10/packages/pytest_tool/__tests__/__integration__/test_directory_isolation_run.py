"""A test writing outside the temporary directory fails, by a real run of the command.

The plugin does its work inside pytest, so what is asserted here is a pytest
run: a small tree of tests is written under a temporary root, the command the
adapter builds is started against it, and what the run reports is read back.
The run is told a temporary directory of its own, inside this test's, so a
directory beside it is outside the run's and still this test's to clean up.
"""

from __future__ import annotations

import os
import sqlite3
import subprocess
import tempfile
from pathlib import Path
from unittest.mock import patch

from repo_adapter_api import RepositoryConfigDocument

from pytest_tool import tool
from pytest_tool.__tests__.document import configuration, run_tiers

#: Where the tests the run collects are told to write outside its
#: temporary directory, read from the environment the run is started with.
_OUTSIDE = "DIRECTORY_ISOLATION_OUTSIDE"

_TESTS = (
    "import os, sqlite3, tempfile\n"
    "from pathlib import Path\n\n"
    f'OUTSIDE = Path(os.environ["{_OUTSIDE}"])\n\n\n'
    "def test_writes_a_file_outside():\n"
    '    (OUTSIDE / "written.txt").write_text("x", encoding="utf-8")\n\n\n'
    "def test_opens_a_database_outside():\n"
    '    sqlite3.connect(OUTSIDE / "made.db").close()\n\n\n'
    "def test_makes_a_directory_outside():\n"
    '    (OUTSIDE / "made").mkdir()\n\n\n'
    "def test_swallows_the_refusal():\n"
    "    try:\n"
    '        (OUTSIDE / "swallowed.txt").write_text("x", encoding="utf-8")\n'
    "    except Exception:\n"
    "        pass\n\n\n"
    "def test_reads_outside():\n"
    '    assert (OUTSIDE / "present.txt").read_text(encoding="utf-8") == "here"\n'
    '    present = (OUTSIDE / "present.db").as_uri() + "?mode=ro"\n'
    "    sqlite3.connect(present, uri=True).close()\n\n\n"
    "def test_writes_under_tmp_path(tmp_path):\n"
    '    (tmp_path / "written.txt").write_text("x", encoding="utf-8")\n'
    '    sqlite3.connect(tmp_path / "made.db").close()\n\n\n'
    "def test_writes_under_the_temp_directory():\n"
    "    with tempfile.TemporaryDirectory() as made:\n"
    '        (Path(made) / "written.txt").write_text("x", encoding="utf-8")\n'
)


def _config(**values: object) -> RepositoryConfigDocument:
    """The config as an adapter receives it: the serialized document."""
    return values


def _tree(*, root: Path) -> None:
    """A package whose tests write in each tier, inside and outside the temporary directory."""
    tests = root / "pkg" / "__tests__"
    for directory in (tests, tests / "__unit__", tests / "__integration__"):
        directory.mkdir(parents=True)
        (directory / "__init__.py").write_text("", encoding="utf-8")
    (root / "pkg" / "__init__.py").write_text("", encoding="utf-8")
    for tier in ("__unit__", "__integration__"):
        (tests / tier / "test_writes.py").write_text(_TESTS, encoding="utf-8")


def _run(
    *, root: Path, temp: Path, outside: Path, directory_isolated_tiers: list[str]
) -> str:
    """Run the adapter's test command over the tree, and return what it printed."""
    # The directory is declared where the command is built, so it is `temp`
    # there as it is in the run's own environment.
    with patch.object(tempfile, "tempdir", str(temp)):
        command = tool.test(
            configuration=configuration,
            paths=[root],
            tiers=run_tiers(
                process_isolated=["unit"], directory_isolated=directory_isolated_tiers
            ),
        )
    assert command is not None
    arguments = [arg for arg in command.args if arg not in ("-n", "auto")]
    environment = {
        **os.environ,
        "TMP": str(temp),
        "TEMP": str(temp),
        "TMPDIR": str(temp),
        _OUTSIDE: str(outside),
    }
    done = subprocess.run(
        [
            command.executable,
            *arguments,
            "-rA",
            "-p",
            "no:cacheprovider",
            "--color=no",
            f"--basetemp={temp / 'pytest'}",
        ],
        cwd=root,
        env=environment,
        capture_output=True,
        text=True,
        check=False,
    )
    return done.stdout + done.stderr


def _outcomes(*, printed: str) -> dict[str, str]:
    """Each test's outcome, by the path it sits at below the test directory."""
    outcomes: dict[str, str] = {}
    for line in printed.splitlines():
        verdict, _, rest = line.partition(" ")
        if verdict in ("PASSED", "FAILED", "ERROR") and "__tests__" in rest:
            name = rest.split(" ")[0].replace("\\", "/").split("__tests__/")[1]
            # A refusal reported at a test's end is an error beside its own
            # outcome; the worse of the two is what the test came to.
            if outcomes.get(name) != "FAILED":
                outcomes[name] = verdict
    return outcomes


def _setup(*, tmp_path: Path) -> tuple[Path, Path, Path]:
    """The tree, the run's temporary directory, and a directory outside it."""
    root, temp, outside = tmp_path / "tree", tmp_path / "temp", tmp_path / "outside"
    for directory in (root, temp, outside):
        directory.mkdir()
    (outside / "present.txt").write_text("here", encoding="utf-8")
    sqlite3.connect(outside / "present.db").close()
    _tree(root=root)
    return root, temp, outside


def test_a_test_writing_outside_the_temporary_directory_fails_in_a_directory_isolated_tier(
    tmp_path: Path,
) -> None:
    root, temp, outside = _setup(tmp_path=tmp_path)

    printed = _run(
        root=root,
        temp=temp,
        outside=outside,
        directory_isolated_tiers=["unit", "integration"],
    )

    outcomes = _outcomes(printed=printed)
    for tier in ("__unit__", "__integration__"):
        prefix = f"{tier}/test_writes.py::"
        assert outcomes[prefix + "test_writes_a_file_outside"] == "FAILED", printed
        assert outcomes[prefix + "test_opens_a_database_outside"] == "FAILED"
        assert outcomes[prefix + "test_makes_a_directory_outside"] == "FAILED"
        # Code that catches what it cannot handle does not hide the write: it
        # is reported again when the test ends.
        assert outcomes[prefix + "test_swallows_the_refusal"] == "ERROR"
        assert outcomes[prefix + "test_reads_outside"] == "PASSED"
        assert outcomes[prefix + "test_writes_under_tmp_path"] == "PASSED"
        assert outcomes[prefix + "test_writes_under_the_temp_directory"] == "PASSED"
    # The refusal is raised where the write would have happened, so nothing
    # was left behind.
    assert sorted(path.name for path in outside.iterdir()) == [
        "present.db",
        "present.txt",
    ]
    # The refusal names the directory the tool declared.
    assert f"wrote outside {os.path.normcase(os.path.realpath(temp))}" in printed
    assert "tmp_path" in printed


def test_only_the_tiers_the_run_names_are_directory_isolated(tmp_path: Path) -> None:
    root, temp, outside = _setup(tmp_path=tmp_path)

    outcomes = _outcomes(
        printed=_run(
            root=root, temp=temp, outside=outside, directory_isolated_tiers=["unit"]
        )
    )

    test = "test_writes.py::test_writes_a_file_outside"
    assert outcomes["__unit__/" + test] == "FAILED"
    assert outcomes["__integration__/" + test] == "PASSED"
