"""The pytest tool: a repository's tests, run by pytest and held to its tiers.

A test tool (`repo_adapter_api.TestTool`), named by an adapter document as
`commands.test.tool: tool:pytest`. Leaving a tier out, holding one to
starting no process and holding one to writing nothing outside its temporary
directory are pytest's to do -- the first by an ignore pattern, the other two
by the plugins in `pytest_plugins/` -- and none is a fact about the Python
language, so none is the Python core's.
"""

from __future__ import annotations

import sys
import tempfile
from collections.abc import Sequence
from pathlib import Path

from process import Command
from repo_adapter_api import AdapterConfiguration, Tier, tier_directory

#: Where the plugins a test run loads are kept, beside this file.
_PLUGIN_DIRECTORY = Path(__file__).resolve().parent / "pytest_plugins"

#: What starts pytest with the plugin directory importable. A tool is
#: resolved from a catalog and never installed, so nothing in the suite's
#: environment can import a module of its; this puts the one directory on the
#: path and then runs pytest exactly as `python -m pytest` would, with the
#: arguments that follow.
_PYTEST_WITH_PLUGINS = (
    "import sys; sys.path.insert(0, sys.argv.pop(1)); "
    "import pytest; sys.exit(pytest.main(sys.argv[1:]))"
)

#: The plugin holding a process-isolated tier to starting no process.
_PROCESS_ISOLATION_PLUGIN = "process_isolation"

#: The plugin holding a directory-isolated tier to writing nothing outside the
#: temporary directory.
_DIRECTORY_ISOLATION_PLUGIN = "directory_isolation"

#: The plugin that keeps a run out of what git ignores, and the flag that
#: turns it on.
_GIT_IGNORED_PLUGIN = "git_ignored"
_SKIP_GIT_IGNORED = "--skip-git-ignored"

#: The plugin that names each failed test in a file the caller reads back.
_FAILURE_REPORT_PLUGIN = "failure_report"


def pytest_with_plugins() -> list[str]:
    """Return the interpreter arguments that start pytest able to load this tool's plugins."""
    return ["-c", _PYTEST_WITH_PLUGINS, str(_PLUGIN_DIRECTORY)]


def skipped_tier_arguments(
    *, skipped_tiers: Sequence[str], configuration: AdapterConfiguration
) -> list[str]:
    """Return the pytest arguments that leave the named tiers uncollected.

    One `--ignore-glob` per tier, naming its directory inside any test
    directory -- both as the adapter's configuration spells them. pytest
    matches the pattern against a whole path with `*` crossing separators,
    so the leading `*` reaches a test package at any depth -- and it does
    not apply an ignore to a path named on the command line, which is what
    lets a test named outright run whatever its tier. A configuration that
    spells no tier directory has none to leave out.
    """
    arguments: list[str] = []
    for tier in skipped_tiers:
        spelled = tier_directory(configuration=configuration, tier=tier)
        if spelled is None:
            continue
        arguments.extend(
            f"--ignore-glob=*{str(directory).lstrip('/')}/{spelled}"
            for directory in configuration.testDirectories
        )
    return arguments


def process_isolation_arguments(*, process_isolated_tiers: Sequence[str]) -> list[str]:
    """Return the pytest arguments that hold the process-isolated tiers to starting no process.

    None where nothing is isolated, and the run is then plain pytest.
    """
    if not process_isolated_tiers:
        return []
    arguments = ["-p", _PROCESS_ISOLATION_PLUGIN]
    for tier in process_isolated_tiers:
        arguments.extend(["--process-isolated-tier", tier])
    return arguments


def directory_isolation_arguments(
    *, directory_isolated_tiers: Sequence[str], directory: Path
) -> list[str]:
    """Return the pytest arguments that hold the directory-isolated tiers to writing only in ``directory``.

    None where no tier is directory-isolated. Which tiers are is the repository's
    declaration: a test in one that writes outside the directory leaves what
    it wrote on the disk of whoever ran it.
    """
    if not directory_isolated_tiers:
        return []
    arguments = [
        "-p",
        _DIRECTORY_ISOLATION_PLUGIN,
        # One argument, not two: pytest works out what a run collects before
        # any plugin has said which options take a value, and reads an
        # existing directory standing alone as a path to collect.
        f"--writable-directory={directory}",
    ]
    for tier in directory_isolated_tiers:
        arguments.extend(["--directory-isolated-tier", tier])
    return arguments


def git_ignored_arguments(*, paths: Sequence[Path]) -> list[str]:
    """Return the pytest arguments that keep a run naming no path out of what git ignores.

    None for a run handed paths: those are what it covers, and a path named
    outright is collected whatever git says of it. A run handed none collects
    from wherever the repository's own configuration starts it, which is the
    root where it names nowhere -- and the root holds what the repository
    fetched, with tests of its own that are not this repository's to run.
    """
    if paths:
        return []
    return ["-p", _GIT_IGNORED_PLUGIN, _SKIP_GIT_IGNORED]


def failure_report_arguments(*, failures: Path | None) -> list[str]:
    """Return the pytest arguments that name each failed test's node id in ``failures``.

    None where the caller asked for no file. One argument for the option, not
    two, for the reason `directory_isolation_arguments` gives.
    """
    if failures is None:
        return []
    return ["-p", _FAILURE_REPORT_PLUGIN, f"--failure-report={failures}"]


class PytestTool:
    """The test tool every Python adapter whose tests run under pytest names."""

    # The contract this tool was written to, stated as a core states it.
    apiVersion = "0.1.0"
    #: Both isolations a tier can declare, each held by a plugin.
    isolates = frozenset({"process", "directory"})

    def writable_directory(self, *, configuration: AdapterConfiguration) -> Path:
        """The system's temporary directory, where pytest keeps every `tmp_path`.

        `tempfile` puts what a test makes for itself there too. A run naming
        its own `--basetemp` may write there as well, which the plugin reads
        off the run.
        """
        del configuration
        return Path(tempfile.gettempdir())

    def test(
        self,
        *,
        configuration: AdapterConfiguration,
        paths: Sequence[Path] = (),
        tiers: Sequence[Tier] = (),
        failures: Path | None = None,
    ) -> Command | None:
        """Build the test command for the selected paths.

        Every run is distributed across the machine's cores, narrowed or
        not: `paths` may be a repository's whole run, named by its caller so
        the run stops at each pinned checkout, so telling a selection from a
        whole run would mean a parameter the caller has to keep explaining.
        The floor is paid on every run -- 3.2 seconds against 0.6 for a
        two-test file on an idle machine -- for one rule a reader can predict
        from the command alone.

        A tier the run does not collect is left out by directory, one ignore
        pattern per tier, so the selection is pytest's own and a path named
        outright still runs -- held to its tier's isolation all the same. A process-isolated tier is held to starting
        none by `pytest_plugins/process_isolation.py`, and a directory-isolated one to writing nothing outside `writable_directory` by
        `pytest_plugins/directory_isolation.py`. The tool is never installed into
        a suite's environment, so a plugin cannot be named to `python -m
        pytest`: the run is started through one line that puts the plugin
        directory on the import path and hands over to pytest with the same
        arguments, which the distributed workers inherit. A run handed no
        path is kept out of what git ignores by a third plugin,
        `pytest_plugins/git_ignored.py`, and a run handed ``failures`` names
        each test that failed there by its node id, a fourth's
        (`pytest_plugins/failure_report.py`), written by the controlling
        process alone however the run is distributed.

        The tool's own interpreter runs pytest, deliberately: in a tree whose
        repositories run from one environment that is the environment their
        test dependencies are installed in. A repository whose tests need
        another environment declares `test` as a command line in its
        document instead.
        """
        plugins = [
            *directory_isolation_arguments(
                directory_isolated_tiers=[
                    t.name for t in tiers if t.isolated.directory
                ],
                directory=self.writable_directory(configuration=configuration),
            ),
            *process_isolation_arguments(
                process_isolated_tiers=[t.name for t in tiers if t.isolated.process]
            ),
            *git_ignored_arguments(paths=paths),
            *failure_report_arguments(failures=failures),
        ]
        return Command(
            executable=sys.executable,
            args=[
                *(pytest_with_plugins() if plugins else ["-m", "pytest"]),
                *plugins,
                # No override of `addopts`: it is the repository's own, and it
                # says how its suite is collected.
                "-n",
                "auto",
                *skipped_tier_arguments(
                    skipped_tiers=[tier.name for tier in tiers if tier.skipped],
                    configuration=configuration,
                ),
                *(str(path) for path in paths),
            ],
        )


tool = PytestTool()
