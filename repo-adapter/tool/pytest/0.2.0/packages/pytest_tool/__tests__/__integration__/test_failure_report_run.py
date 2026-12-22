"""A run handed a failures file names each test that failed there, by a real run.

The plugin does its work inside pytest, so what is asserted here is a pytest
run over a small repository under a temporary root: one test that passes, one
that fails, one that fails in its call and again in its teardown, and a file
that cannot be collected. The run is made in one process and distributed
across workers, since under pytest-xdist every worker loads the plugin too and
only the controlling process may write.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from pytest_tool import tool
from pytest_tool.__tests__.document import configuration

_TESTS = """import pytest


@pytest.fixture
def broken_teardown():
    yield
    raise RuntimeError("teardown")


def test_passes():
    pass


def test_fails():
    assert False


def test_fails_twice(broken_teardown):
    assert False
"""

_UNCOLLECTABLE = "import a_package_nobody_installed\n"


def _repository(*, root: Path, uncollectable: bool = False) -> None:
    """A repository whose tests pass and fail, and one that cannot be collected where asked."""
    # The runner's own root, so it reads no configuration above this one.
    (root / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")
    (root / "tests").mkdir()
    (root / "tests" / "test_mixed.py").write_text(_TESTS, encoding="utf-8")
    if uncollectable:
        (root / "tests" / "test_broken.py").write_text(_UNCOLLECTABLE, encoding="utf-8")


def _run(
    *, root: Path, failures: Path | None, distributed: bool
) -> subprocess.CompletedProcess[str]:
    """Run the adapter's test command at the root."""
    command = tool.test(
        configuration=configuration, paths=[root / "tests"], failures=failures
    )
    assert command is not None
    arguments = (
        list(command.args)
        if distributed
        else [arg for arg in command.args if arg not in ("-n", "auto")]
    )
    return subprocess.run(
        [command.executable, *arguments, "-p", "no:cacheprovider"],
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.mark.parametrize("distributed", [False, True])
def test_each_failed_test_is_named_once(tmp_path: Path, distributed: bool) -> None:
    _repository(root=tmp_path)
    failures = tmp_path / "out" / "failures.txt"

    done = _run(root=tmp_path, failures=failures, distributed=distributed)

    assert done.returncode != 0
    named = failures.read_text(encoding="utf-8").splitlines()
    assert sorted(named) == [
        "tests/test_mixed.py::test_fails",
        "tests/test_mixed.py::test_fails_twice",
    ], done.stdout + done.stderr


@pytest.mark.parametrize("distributed", [False, True])
def test_a_file_that_cannot_be_collected_is_named_by_its_path(
    tmp_path: Path, distributed: bool
) -> None:
    """In one process pytest stops at the error; distributed, it runs the rest too."""
    _repository(root=tmp_path, uncollectable=True)
    failures = tmp_path / "failures.txt"

    done = _run(root=tmp_path, failures=failures, distributed=distributed)

    assert done.returncode != 0
    named = failures.read_text(encoding="utf-8").splitlines()
    assert "tests/test_broken.py" in named, done.stdout + done.stderr
    assert len(named) == len(set(named))


def test_a_run_that_passes_names_nothing_and_the_file_is_appended_to(
    tmp_path: Path,
) -> None:
    (tmp_path / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_ok.py").write_text(
        "def test_passes():\n    pass\n", encoding="utf-8"
    )
    failures = tmp_path / "failures.txt"
    failures.write_text("earlier::test\n", encoding="utf-8")

    done = _run(root=tmp_path, failures=failures, distributed=False)

    assert done.returncode == 0, done.stdout + done.stderr
    assert failures.read_text(encoding="utf-8") == "earlier::test\n"


def test_a_run_handed_no_file_loads_no_report(tmp_path: Path) -> None:
    command = tool.test(configuration=configuration, paths=[tmp_path])
    assert command is not None
    assert not any(
        "failure_report" in arg or "--failure-report" in arg for arg in command.args
    )
