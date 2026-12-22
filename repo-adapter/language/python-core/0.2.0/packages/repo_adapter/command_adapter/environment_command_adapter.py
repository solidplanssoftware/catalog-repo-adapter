"""Read which environment variables a module's Python source reads.

A read is a lookup of the process's environment -- `os.environ[...]`,
`os.environ.get(...)`, `.pop(...)`, `.setdefault(...)`, `... in os.environ`,
`os.getenv(...)`, with `environ` and `getenv` also taken from `os` by name --
or the same lookup of any mapping keyed by a constant named as this
language's code names a variable's name (`*_VARIABLE`, `*_ENV_VAR`), which is
how a function handed the environment as a mapping reads it. Writing to the
environment, and handing it on whole, reads no variable.

The name a read looks up is read off the key: text, or a constant. A constant
is followed through the file that reads it -- defined there, assigned from
another constant, or imported, relatively or by the module's own package name
-- to the text some file of the module defines it as. One taken from outside
the module is answered as the constant, for whoever holds the module that
defines it to resolve; one bound to nothing at the top of a file -- a
parameter, a loop variable, a name put together at run time -- is answered as
a read of an unknown name.
"""

from __future__ import annotations

import ast
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

from repo_adapter_api import (
    EnvironmentConstant,
    EnvironmentRead,
    EnvironmentReads,
    is_test_file,
)

from .dependency_command_adapter import (
    _declared_files,
    _is_skipped,
    _resolve_relative_module_name,
)

if TYPE_CHECKING:
    from repo_adapter_api import ManifestModule

#: How this language's code names a constant holding a variable's name. A
#: lookup keyed by one is a read of the environment whatever mapping it is
#: made of, since that mapping was handed the environment.
_VARIABLE_CONSTANT = re.compile(r"_(?:VARIABLE|ENV_VAR)$")

#: A top-level name spelled as a constant, which is answered for other
#: modules to resolve their reads against.
_CONSTANT_NAME = re.compile(r"^_?[A-Z][A-Z0-9_]*$")

#: The methods of a mapping that look a key up.
_LOOKUPS = frozenset({"get", "pop", "setdefault"})

#: How far a constant is followed from file to file before it is given up on.
_DEPTH = 8


@dataclass
class _File:
    """What one file says at its top level: its constants and its imports."""

    path: Path
    #: Each name assigned text, or another name, at the top level.
    assigned: dict[str, ast.expr] = field(default_factory=dict)
    #: Each name an import binds: the module imported from, and the name
    #: imported (empty where the module itself is bound).
    imported: dict[str, tuple[str, str]] = field(default_factory=dict)
    #: The names `os`'s environment and `getenv` are bound to in this file.
    environ: set[str] = field(default_factory=set)
    getenv: set[str] = field(default_factory=set)
    os_names: set[str] = field(default_factory=set)


def _dotted(*, path: Path, repo_root: Path) -> str:
    """The module a file is, as its path below the repository root spells it."""
    parts = list(path.relative_to(repo_root).with_suffix("").parts)
    if parts and parts[-1] == "__init__":
        parts.pop()
    return ".".join(parts)


def _record(*, parsed: ast.Module, path: Path, repo_root: Path) -> _File:
    """What ``parsed``'s top level binds."""
    held = _File(path=path)
    for node in parsed.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1:
            target = node.targets[0]
            if isinstance(target, ast.Name):
                held.assigned[target.id] = node.value
        elif (
            isinstance(node, ast.AnnAssign)
            and isinstance(node.target, ast.Name)
            and node.value is not None
        ):
            held.assigned[node.target.id] = node.value
    for node in ast.walk(parsed):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == "os":
                    held.os_names.add(alias.asname or "os")
                bound = alias.asname or alias.name.partition(".")[0]
                held.imported.setdefault(
                    bound, (alias.name if alias.asname else bound, "")
                )
        elif isinstance(node, ast.ImportFrom):
            source = (
                _resolve_relative_module_name(
                    py_file=path,
                    repo_root=repo_root,
                    level=node.level,
                    module=node.module,
                )
                if node.level
                else node.module
            )
            for alias in node.names:
                bound = alias.asname or alias.name
                if source == "os" and alias.name == "environ":
                    held.environ.add(bound)
                elif source == "os" and alias.name == "getenv":
                    held.getenv.add(bound)
                if source and alias.name != "*":
                    held.imported.setdefault(bound, (source, alias.name))
    return held


class _Resolver:
    """The text a constant read in one of the module's files is defined as."""

    def __init__(self, *, files: dict[str, _File]) -> None:
        self.files = files

    def _module(self, *, dotted: str) -> _File | None:
        """The module's file a dotted name means, by its whole path or the end of it.

        A relative import is resolved from the repository root and names a
        file's whole path; an absolute one names the package as it is
        imported, which is the end of that path.
        """
        found = self.files.get(dotted)
        if found is not None:
            return found
        suffix = f".{dotted}"
        matches = [held for name, held in self.files.items() if name.endswith(suffix)]
        return matches[0] if len(matches) == 1 else None

    def name(
        self, *, held: _File, name: str, depth: int = 0
    ) -> tuple[str | None, str | None]:
        """``name`` as ``held`` binds it: its text, or the constant it is
        taken from outside the module as; (None, None) where it is bound to
        no constant."""
        if depth > _DEPTH:
            return None, None
        if name in held.assigned:
            return self.value(held=held, node=held.assigned[name], depth=depth + 1)
        if name in held.imported:
            source, imported = held.imported[name]
            if not imported:
                return None, None
            target = self._module(dotted=f"{source}.{imported}") or None
            if target is not None:
                # The name is a module of this one: no constant.
                return None, None
            target = self._module(dotted=source)
            if target is None:
                return None, imported
            return self.name(held=target, name=imported, depth=depth + 1)
        return None, None

    def value(
        self, *, held: _File, node: ast.expr, depth: int = 0
    ) -> tuple[str | None, str | None]:
        """The text ``node`` is, read in ``held``, or the constant it is taken as."""
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return node.value, None
        if isinstance(node, ast.Name):
            return self.name(held=held, name=node.id, depth=depth)
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
            base = node.value.id
            if base in held.imported:
                source, imported = held.imported[base]
                dotted = f"{source}.{imported}" if imported else source
                target = self._module(dotted=dotted)
                if target is None:
                    return None, node.attr
                return self.name(held=target, name=node.attr, depth=depth + 1)
        return None, None


def _terminal(*, node: ast.expr) -> str | None:
    """The name a key is spelled with: a name, or an attribute's last part."""
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    return None


def _is_environ(*, node: ast.expr, held: _File) -> bool:
    """Whether ``node`` is the process's environment: `os.environ` or `environ`."""
    if isinstance(node, ast.Name):
        return node.id in held.environ
    return (
        isinstance(node, ast.Attribute)
        and node.attr == "environ"
        and isinstance(node.value, ast.Name)
        and node.value.id in held.os_names
    )


def _is_getenv(*, node: ast.expr, held: _File) -> bool:
    """Whether ``node`` is `os.getenv`, or `getenv` taken from `os`."""
    if isinstance(node, ast.Name):
        return node.id in held.getenv
    return (
        isinstance(node, ast.Attribute)
        and node.attr == "getenv"
        and isinstance(node.value, ast.Name)
        and node.value.id in held.os_names
    )


def _keys(*, parsed: ast.Module, held: _File) -> list[ast.expr]:
    """Every key ``parsed`` looks the environment up by."""
    keys: list[ast.expr] = []

    def read(*, mapping: ast.expr, key: ast.expr) -> None:
        """Count a lookup of ``mapping`` by ``key`` where it reads the environment."""
        if _is_environ(node=mapping, held=held):
            keys.append(key)
            return
        spelled = _terminal(node=key)
        if spelled is not None and _VARIABLE_CONSTANT.search(spelled):
            keys.append(key)

    for node in ast.walk(parsed):
        if isinstance(node, ast.Call) and node.args:
            func = node.func
            if _is_getenv(node=func, held=held):
                keys.append(node.args[0])
            elif isinstance(func, ast.Attribute) and func.attr in _LOOKUPS:
                read(mapping=func.value, key=node.args[0])
        elif isinstance(node, ast.Subscript) and isinstance(node.ctx, ast.Load):
            read(mapping=node.value, key=node.slice)
        elif isinstance(node, ast.Compare):
            for operator, right in zip(node.ops, node.comparators, strict=True):
                if isinstance(operator, (ast.In, ast.NotIn)):
                    read(mapping=right, key=node.left)
    return keys


def read_environment(
    *,
    module: ManifestModule,
    repo_root: Path,
    non_source_patterns: Sequence[str],
    test_patterns: Sequence[str],
) -> EnvironmentReads:
    """Return what the module's source, its tests left out, reads of its environment.

    The files walked are the ones `dep_groups` scans for the module, and a
    file is the module's tests or its source by the same test.
    """
    module_root = (repo_root / module.rootDir).resolve()
    module_name = str(module.name)
    repo_root_resolved = repo_root.resolve()
    if module_root.is_file():
        module_files = [module_root]
        scan_root = module_root.parent
    else:
        module_files = sorted(module_root.rglob("*.py"))
        scan_root = module_root
    declared = _declared_files(
        module={
            "rootDir": module.rootDir.as_posix(),
            "name": module_name,
            "entryPoint": str(getattr(module, "entryPoint", "") or ""),
        },
        module_root=module_root,
    )
    parsed_files: list[tuple[_File, ast.Module]] = []
    for py_file in module_files:
        if _is_skipped(
            py_file=py_file.relative_to(scan_root),
            non_source_patterns=non_source_patterns,
        ):
            continue
        resolved_file = py_file.resolve()
        if resolved_file not in declared and is_test_file(
            relative_path=resolved_file.relative_to(repo_root_resolved),
            patterns=test_patterns,
        ):
            continue
        try:
            parsed = ast.parse(
                py_file.read_text(encoding="utf-8"), filename=str(py_file)
            )
        except (SyntaxError, UnicodeDecodeError) as exc:
            raise RuntimeError(
                f"Failed to parse Python source for module '{module_name}': {py_file}"
            ) from exc
        parsed_files.append(
            (
                _record(
                    parsed=parsed, path=resolved_file, repo_root=repo_root_resolved
                ),
                parsed,
            )
        )
    resolver = _Resolver(
        files={
            _dotted(path=held.path, repo_root=repo_root_resolved): held
            for held, _ in parsed_files
        }
    )
    reads: list[EnvironmentRead] = []
    constants: dict[str, str] = {}
    for held, parsed in parsed_files:
        relative = held.path.relative_to(repo_root_resolved)
        for name, node in held.assigned.items():
            if (
                _CONSTANT_NAME.match(name)
                and isinstance(node, ast.Constant)
                and isinstance(node.value, str)
            ):
                constants.setdefault(name, node.value)
        for key in _keys(parsed=parsed, held=held):
            name, constant = resolver.value(held=held, node=key)
            if name is None and constant is None:
                spelled = _terminal(node=key)
                if spelled is not None and _CONSTANT_NAME.match(spelled):
                    constant = spelled
            reads.append(
                EnvironmentRead(
                    name=name,
                    constant=None if name is not None else constant,
                    path=relative,
                    line=key.lineno,
                )
            )
    return EnvironmentReads(
        reads=sorted(reads, key=lambda read: (read.path.as_posix(), read.line)),
        constants=[
            EnvironmentConstant(name=name, value=value)
            for name, value in sorted(constants.items())
        ],
    )
