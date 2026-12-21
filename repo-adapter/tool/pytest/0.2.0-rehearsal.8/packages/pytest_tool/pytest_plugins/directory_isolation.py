"""Hold a directory-isolated tier's tests to writing nothing outside its directory.

A test that writes where it was not given a place to write leaves what it
wrote behind, on the disk of whoever ran it: a fake root a test names as
`/repo` is a real directory at the root of the drive the suite runs from once
the code under test opens a file beneath it, and a test reaching the real
log of the tree it runs in appends to it. Nothing reports either, so the
directories pile up, and the one fixed test does not stop the next. This is
what stops it: while a test runs -- its fixtures' setup and teardown
included -- a write outside the temporary directory is refused, and the test
fails saying what it wrote and where it may write instead.

It is a pytest plugin, loaded by the command the adapter builds for a test
run that holds any tier to it, and it knows a test's tier the way the
process rule does: by the directory the test sits in inside `__tests__`.
Which tiers are directory-isolated is the repository's declaration, handed to the run
as `--directory-isolated-tier`; a unit test and an integration test alike are given
`tmp_path`, so both of a repository's default tiers are. What an integration
test's own child process writes is that process's, and is not seen here.

The directory a test may write in is the one the test tool declares
(`writable_directory`), handed to the run as `--writable-directory` --
`tool:pytest` declares the system's, `tempfile.gettempdir()`, where pytest
keeps every test's `tmp_path` and where `tempfile` puts what a test makes
for itself -- and the run's `--basetemp` where one is named. A run loading
the plugin without naming one is held to the system's. A
`__pycache__` directory is never counted: the interpreter writes the
bytecode of what a test imports, and that write is the import's rather than
the test's.

What is watched is what Python's audit hooks report of a write: opening a
file to write, append or create, `sqlite3.connect` on a database that is not
read-only and not in memory, making a directory that is not there yet,
renaming, moving, copying, linking and removing. A write made by code that
is not Python's -- a C library's own file handling -- is not seen.

A refusal is raised where the write would have happened, so nothing is left
on the disk, and reported again when the test ends, because code that
catches what it cannot handle would otherwise turn the refusal into some
unrelated failure, or into none.
"""

from __future__ import annotations

import os
import sys
import tempfile
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import unquote, urlsplit

import pytest

try:
    from .process_isolation import tier_of
except ImportError:
    # Loaded by name from the plugin directory, as a run loads it, this file
    # is a top-level module and its sibling is too.
    from process_isolation import tier_of  # type: ignore[no-redef]

#: The audit events that write a path: which of their arguments is it, and
#: which names the directory a relative one is read from, where they carry
#: one. `shutil.rmtree` removes by name inside a directory it holds open
#: wherever the platform allows it, so a removal under `tmp_path` arrives
#: as a bare file name and that directory.
_WRITE_TARGET: dict[str, tuple[int, int | None]] = {
    "os.mkdir": (0, 2),
    "os.remove": (0, 1),
    "os.rmdir": (0, 1),
    "os.rename": (1, 3),
    "os.link": (1, 3),
    "os.symlink": (1, 2),
    "shutil.copyfile": (1, None),
    "shutil.copytree": (1, None),
    "shutil.move": (1, None),
    "shutil.rmtree": (0, 1),
}

#: The flags that make an `open` a write.
_WRITE_FLAGS = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_APPEND | os.O_TRUNC

#: The characters that make a mode string a write.
_WRITE_MODES = frozenset("wax+")

#: The directory the interpreter keeps bytecode in, whose writes are never
#: counted.
_BYTECODE_DIRECTORY = "__pycache__"


class WroteOutsideDirectory(AssertionError):
    """A test wrote outside the temporary directory."""


@dataclass
class _Watch:
    """The test being run, the directories it may write in, and what it wrote elsewhere."""

    roots: tuple[str, ...]
    written: list[str] = field(default_factory=list)
    #: Whether the hook is already handling an event, so a call it makes
    #: itself is not judged.
    busy: bool = False


#: The watch of the test being run, or None between tests.
_CURRENT: list[_Watch] = []


def _normalized(*, path: str) -> str:
    """The path as compared: absolute, resolved, in the platform's case."""
    return os.path.normcase(os.path.realpath(os.path.abspath(path)))


def database_path(*, database: str) -> str | None:
    """The file a `sqlite3.connect` argument writes, or None where it writes none.

    A `file:` uri names its file in its path, and a `mode` of `ro` or
    `memory` writes nothing; so does `:memory:` and the empty name, which
    are a database in memory and a temporary one.
    """
    if database in ("", ":memory:"):
        return None
    if not database.startswith("file:"):
        return database
    parts = urlsplit(database)
    query = dict(pair.split("=", 1) for pair in parts.query.split("&") if "=" in pair)
    if query.get("mode") in ("ro", "memory"):
        return None
    path = unquote(parts.path)
    if parts.netloc and parts.netloc != "localhost":
        path = f"//{parts.netloc}{path}"
    if len(path) > 2 and path[0] == "/" and path[2] == ":":
        path = path[1:]
    return path or None


def written_path(*, event: str, args: tuple[object, ...]) -> object | None:
    """The path an audit event writes, or None where it writes none."""
    if event == "open":
        path, mode, flags = args[0], args[1], args[2]
        writes = (isinstance(flags, int) and bool(flags & _WRITE_FLAGS)) or (
            isinstance(mode, str) and not _WRITE_MODES.isdisjoint(mode)
        )
        return path if writes else None
    if event == "sqlite3.connect":
        database = args[0]
        if isinstance(database, bytes):
            database = os.fsdecode(database)
        if not isinstance(database, (str, os.PathLike)):
            return None
        return database_path(database=os.fspath(database))  # type: ignore[arg-type]
    target = _WRITE_TARGET.get(event)
    if target is None or len(args) <= target[0]:
        return None
    index, at = target
    path = args[index]
    if isinstance(path, (str, bytes, os.PathLike)):
        directory = args[at] if at is not None and len(args) > at else None
        path = _beneath(path=path, directory=directory)
        if path is None:
            return None
    if event == "os.mkdir" and isinstance(path, (str, bytes, os.PathLike)):
        if os.path.lexists(path):
            return None
    return path


def _beneath(
    *, path: str | bytes | os.PathLike[str] | os.PathLike[bytes], directory: object
) -> str | bytes | os.PathLike[str] | os.PathLike[bytes] | None:
    """The path a write names, read from the open directory it is relative to.

    A relative path with a directory descriptor beside it is that
    directory's, not the working directory's. Where the descriptor's
    directory cannot be read back, the write is not judged: a guess would
    fail a test for a write it did not make.
    """
    if not isinstance(directory, int) or directory < 0:
        return path
    if os.path.isabs(os.fsdecode(os.fspath(path))):
        return path
    where = directory_of(descriptor=directory)
    if where is None:
        return None
    return os.path.join(where, os.fsdecode(os.fspath(path)))


def directory_of(*, descriptor: int) -> str | None:
    """The directory an open descriptor names, or None where it cannot be read."""
    for link in (f"/proc/self/fd/{descriptor}", f"/dev/fd/{descriptor}"):
        try:
            return os.readlink(link)
        except OSError:
            continue
    return None


def outside_roots(*, path: object, roots: tuple[str, ...]) -> str | None:
    """The written path where it is outside every root, else None."""
    if isinstance(path, int) or path is None:
        return None
    if isinstance(path, bytes):
        path = os.fsdecode(path)
    if not isinstance(path, (str, os.PathLike)):
        return None
    text = os.fspath(path)
    if not text:
        return None
    full = _normalized(path=str(text))
    if _BYTECODE_DIRECTORY in full.split(os.sep):
        return None
    for root in roots:
        if full == root or full.startswith(root.rstrip(os.sep) + os.sep):
            return None
    return full


def _audit(event: str, args: tuple[object, ...]) -> None:
    """Refuse a write outside the temporary directory by the test being run."""
    if not _CURRENT:
        return
    watch = _CURRENT[0]
    if watch.busy or not (
        event in ("open", "sqlite3.connect") or event in _WRITE_TARGET
    ):
        return
    watch.busy = True
    try:
        where = outside_roots(
            path=written_path(event=event, args=args), roots=watch.roots
        )
    finally:
        watch.busy = False
    if where is None:
        return
    watch.written.append(where)
    raise WroteOutsideDirectory(_message(written=[where], roots=watch.roots))


def _message(*, written: list[str], roots: tuple[str, ...]) -> str:
    """What a refusal says."""
    return (
        "this test wrote outside "
        + " and ".join(roots)
        + ", to "
        + "; ".join(dict.fromkeys(written))
        + ". Write under the test's `tmp_path`, or stand the write in."
    )


def _roots(*, config: pytest.Config) -> tuple[str, ...]:
    """The directories a test may write in."""
    roots = [config.getoption("writable_directory") or tempfile.gettempdir()]
    basetemp = config.getoption("basetemp", default=None)
    if basetemp:
        roots.append(str(basetemp))
    return tuple(dict.fromkeys(_normalized(path=root) for root in roots))


def pytest_addoption(parser: pytest.Parser) -> None:
    """Take the tiers the repository declares directory-isolated."""
    group = parser.getgroup("directory isolation")
    group.addoption(
        "--directory-isolated-tier",
        action="append",
        default=[],
        help=(
            "A tier whose tests may write nothing outside the temporary "
            "directory; repeat for several."
        ),
    )
    group.addoption(
        "--writable-directory",
        default=None,
        help=(
            "The directory a directory-isolated tier's tests may write in, as the test "
            "tool declares it; the system's temporary directory where none is "
            "named."
        ),
    )


def _directory_isolated(*, item: pytest.Item) -> bool:
    """Whether the test being run is in a tier isolated by directory."""
    tier = tier_of(path=Path(str(item.path)))
    if not tier:
        return False
    return tier in list(item.config.getoption("directory_isolated_tier") or [])


def pytest_configure(config: pytest.Config) -> None:
    """Install the audit hook, once for the process: one cannot be removed."""
    del config
    sys.addaudithook(_audit)


@pytest.hookimpl(hookwrapper=True, tryfirst=True)
def pytest_runtest_protocol(item: pytest.Item, nextitem: object) -> Iterator[None]:
    """Watch the test from its first fixture's setup to its last one's teardown."""
    del nextitem
    if _directory_isolated(item=item):
        _CURRENT[:] = [_Watch(roots=_roots(config=item.config))]
    try:
        yield
    finally:
        _CURRENT.clear()


@pytest.fixture(autouse=True)
def _writes_only_in_its_directory() -> Iterator[None]:
    """Fail a test that wrote outside the temporary directory, whatever caught the refusal."""
    yield
    if _CURRENT and _CURRENT[0].written:
        written = list(_CURRENT[0].written)
        _CURRENT[0].written.clear()
        pytest.fail(_message(written=written, roots=_CURRENT[0].roots), pytrace=False)
