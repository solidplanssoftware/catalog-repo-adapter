"""Read which commands of an application's generated API a module calls.

`api gen` writes one Python package per application, and its spelling of a
command is fixed: `api.<group>.<command>(...)` runs the command, and
`<Group><Command>Inputs` and `<Group><Command>Output` are its input and output
models. So a call is read off the attribute chain hanging from the name an
import bound the package to, and a model off its name.

What cannot be narrowed is read as the whole package, because a narrowing
that guesses is one that misses a consumer: the package handed on as a value,
a group handed on without the command, a name worked out at run time, a
star import. One spelling of a name given as text is read as an attribute --
`getattr(api, "gate")`, `monkeypatch.setattr(api.module, "select", ...)` --
since the text says which one it is.
"""

from __future__ import annotations

import ast
import re
from collections.abc import Collection, Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING

from repo_adapter_api import ApiCalls, is_test_file

from .dependency_command_adapter import (
    _declared_files,
    _is_skipped,
    _owning_module,
    _resolve_relative_module_name,
)

if TYPE_CHECKING:
    from repo_adapter_api import ManifestModule, ModuleByPackage

#: A command of an application as it is invoked: its groups, then its name.
Invocation = tuple[str, ...]

#: The suffixes a generated API names a command's two models with.
_MODEL_SUFFIXES = ("Inputs", "Output")


def _attribute(*, part: str) -> str:
    """A command's or group's name as the generated package spells an attribute."""
    return part.replace("-", "_")


def _model_stem(*, invocation: Invocation) -> str:
    """The name a command's models start with: each word of each part capitalised."""
    return "".join(
        word.capitalize() for part in invocation for word in re.split(r"[-_]", part)
    )


class _Resolver:
    """Which commands of one API a chain of attributes names."""

    def __init__(self, *, invocations: Collection[Invocation]) -> None:
        self.spelled = {
            tuple(_attribute(part=part) for part in invocation): tuple(invocation)
            for invocation in invocations
        }
        self.models = {
            f"{_model_stem(invocation=invocation)}{suffix}": tuple(invocation)
            for invocation in invocations
            for suffix in _MODEL_SUFFIXES
        }

    def resolve(self, *, chain: Sequence[str]) -> frozenset[Invocation] | None:
        """The commands ``chain`` names, or None where it could be any of them.

        A chain naming a command, or anything beneath one, is that command; a
        chain stopping at a group is every command in it; a model's name is
        its command. Any other lower-case name is something of the package's
        own that can run anything -- its broker, its client -- and any other
        capitalised one is a type of the framework's, which runs nothing.
        """
        if not chain:
            return None
        if chain[0] in self.models:
            return frozenset({self.models[chain[0]]})
        held = [
            spelled
            for spelled in self.spelled
            if tuple(chain[: len(spelled)]) == spelled
        ]
        if held:
            return frozenset({self.spelled[max(held, key=len)]})
        under = [
            invocation
            for spelled, invocation in self.spelled.items()
            if spelled[: len(chain)] == tuple(chain)
        ]
        if under:
            return frozenset(under)
        if chain[0][:1].isupper():
            return frozenset()
        return None


def _bindings(
    *,
    parsed: ast.Module,
    py_file: Path,
    repo_root: Path,
    packages: Mapping[str, str],
) -> tuple[dict[str, tuple[str, tuple[str, ...]]], set[str]]:
    """The names this file binds to an API, and the APIs it star-imports.

    Each name maps to the API's package and the chain it stands for: empty
    for the package itself, one part for a name imported from it.
    """
    bound: dict[str, tuple[str, tuple[str, ...]]] = {}
    starred: set[str] = set()
    for node in ast.walk(parsed):
        if isinstance(node, ast.Import):
            for alias in node.names:
                parts = alias.name.split(".")
                package = packages.get(parts[0])
                if package is None:
                    continue
                if alias.asname:
                    bound[alias.asname] = (package, tuple(parts[1:]))
                else:
                    bound[parts[0]] = (package, ())
        elif isinstance(node, ast.ImportFrom):
            resolved = (
                _resolve_relative_module_name(
                    py_file=py_file,
                    repo_root=repo_root,
                    level=node.level,
                    module=node.module,
                )
                if node.level
                else node.module
            )
            if not resolved:
                continue
            parts = resolved.split(".")
            package = packages.get(parts[0])
            if package is None:
                continue
            for alias in node.names:
                if alias.name == "*":
                    starred.add(package)
                    continue
                bound[alias.asname or alias.name] = (
                    package,
                    (*parts[1:], alias.name),
                )
    return bound, starred


def _uses(
    *,
    parsed: ast.Module,
    bound: Mapping[str, tuple[str, tuple[str, ...]]],
) -> list[tuple[str, tuple[str, ...]]]:
    """Each use of a bound name: its API's package and the full chain it reads."""
    parents: dict[ast.AST, ast.AST] = {}
    for node in ast.walk(parsed):
        for child in ast.iter_child_nodes(node):
            parents[child] = node
    uses: list[tuple[str, tuple[str, ...]]] = []
    for node in ast.walk(parsed):
        if not isinstance(node, ast.Name) or node.id not in bound:
            continue
        if not isinstance(node.ctx, ast.Load):
            continue
        package, prefix = bound[node.id]
        chain = list(prefix)
        top: ast.AST = node
        while (
            isinstance(parent := parents.get(top), ast.Attribute)
            and parent.value is top
        ):
            chain.append(parent.attr)
            top = parent
        call = parents.get(top)
        if (
            isinstance(call, ast.Call)
            and len(call.args) >= 2
            and call.args[0] is top
            and isinstance(call.args[1], ast.Constant)
            and isinstance(call.args[1].value, str)
        ):
            chain.append(call.args[1].value)
        uses.append((package, tuple(chain)))
    return uses


def read_api_calls(
    *,
    module: ManifestModule,
    repo_root: Path,
    module_by_package: ModuleByPackage,
    apis: Mapping[str, Collection[Invocation]],
    non_source_patterns: Sequence[str],
    test_patterns: Sequence[str],
) -> list[ApiCalls]:
    """Return which commands of each API in ``apis`` the module's files call.

    The files walked are the ones `dep_groups` scans for the module, and a
    file is the module's tests or its source by the same test.
    """
    packages = {
        name: coordinate
        for name, coordinate in module_by_package.items()
        if coordinate in apis and "." not in name
    }
    if not packages:
        return []
    resolvers = {
        coordinate: _Resolver(invocations=invocations)
        for coordinate, invocations in apis.items()
    }
    root_dir = module.rootDir
    module_root = (repo_root / root_dir).resolve()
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
    commands: dict[tuple[str, bool], set[Invocation]] = {}
    whole: set[tuple[str, bool]] = set()
    for py_file in module_files:
        if _is_skipped(
            py_file=py_file.relative_to(scan_root),
            non_source_patterns=non_source_patterns,
        ):
            continue
        resolved_file = py_file.resolve()
        owner = _owning_module(
            py_file=resolved_file,
            repo_root=repo_root_resolved,
            module_by_package=module_by_package,
        )
        if owner is not None and owner != module_name:
            continue
        is_test = resolved_file not in declared and is_test_file(
            relative_path=resolved_file.relative_to(repo_root_resolved),
            patterns=test_patterns,
        )
        try:
            parsed = ast.parse(
                py_file.read_text(encoding="utf-8"), filename=str(py_file)
            )
        except (SyntaxError, UnicodeDecodeError) as exc:
            raise RuntimeError(
                f"Failed to parse Python source for module '{module_name}': {py_file}"
            ) from exc
        bound, starred = _bindings(
            parsed=parsed,
            py_file=resolved_file,
            repo_root=repo_root_resolved,
            packages=packages,
        )
        for package in starred:
            whole.add((package, is_test))
        for package, chain in _uses(parsed=parsed, bound=bound):
            called = resolvers[package].resolve(chain=chain)
            if called is None:
                whole.add((package, is_test))
            else:
                commands.setdefault((package, is_test), set()).update(called)
    return [
        ApiCalls(
            package=package,
            commands=[
                list(called) for called in sorted(commands.get((package, test), set()))
            ],
            whole=(package, test) in whole,
            test=test,
        )
        for package, test in sorted({*commands, *whole})
        if commands.get((package, test)) or (package, test) in whole
    ]
