"""Name each test that failed, in a file the caller reads back.

What a caller does with a failed run depends on which tests failed: a release
lets through the ones its owner approved and refuses any other. pytest says
which in its text, which is for a person and changes with its options. With
`--failure-report=<file>` this plugin writes the node id of each test that
failed to the file instead, one per line, once the run has ended -- the id
pytest names the test by, so whoever reads it can name the test back -- and a
file pytest could not collect by its own node id, which is its path.

A test failing in more than one phase -- its call and then its teardown -- is
named once, in the order the failures were reported. The file is appended to
rather than replaced, since a caller may run more than one command into it.

Under pytest-xdist each worker loads this plugin too, and reports every
result to the controlling process, where this hook sees it again. So only the
controller writes, and every test is named once whichever worker ran it.
"""

from __future__ import annotations

from pathlib import Path

import pytest


def pytest_addoption(parser: pytest.Parser) -> None:
    """Take the file the failed tests are named in."""
    group = parser.getgroup("failure report")
    group.addoption(
        "--failure-report",
        default=None,
        help="Append the node id of each test that failed to this file, one per line.",
    )


class FailureReport:
    """The failed nodes of one run, written to ``path`` once it has ended."""

    def __init__(self, *, path: Path) -> None:
        self.path = path
        #: Each failed node's id, in the order it was reported, named once.
        self.failed: dict[str, None] = {}

    def _record(self, *, report: pytest.CollectReport | pytest.TestReport) -> None:
        if report.failed:
            self.failed.setdefault(report.nodeid, None)

    @pytest.hookimpl(trylast=True)
    def pytest_runtest_logreport(self, report: pytest.TestReport) -> None:
        """A test that failed in any phase."""
        self._record(report=report)

    @pytest.hookimpl(trylast=True)
    def pytest_collectreport(self, report: pytest.CollectReport) -> None:
        """A file or package that could not be collected."""
        self._record(report=report)

    def pytest_sessionfinish(self) -> None:
        """Append every failed node's id to the report, once the run has ended."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as written:
            written.writelines(nodeid + "\n" for nodeid in self.failed)


def pytest_configure(config: pytest.Config) -> None:
    """Report this run's failures where asked, from the controlling process alone."""
    path = config.getoption("failure_report")
    if path and not hasattr(config, "workerinput"):
        config.pluginmanager.register(FailureReport(path=Path(path)), "failure-report")
