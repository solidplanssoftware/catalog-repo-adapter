"""What the adapter reads of the commands a module calls through a generated API.

A generated API spells a command one way -- `api.<group>.<command>(...)`, and
`<Group><Command>Inputs`/`Output` for its models -- so a call is read off the
attribute chain and a model off its name, and anything that cannot be
narrowed is the whole package.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

from repo_adapter.__tests__.python_adapter import adapter

_API = "tool:tool-api"

_COMMANDS = [("gate",), ("module", "list"), ("module", "select"), ("schema", "gen")]

_PACKAGES = {"consumer": "consumer", "tool_api": _API}


def _write(*, path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def _module() -> Any:
    return SimpleNamespace(name="consumer", rootDir=Path("consumer"), entryPoint="")


def _calls(*, root: Path, source: str) -> dict[bool, Any]:
    _write(path=root / "consumer" / "use.py", content=source)
    answer = adapter.read_api_calls(
        module=_module(),
        repo_root=root,
        module_by_package=_PACKAGES,
        apis={_API: _COMMANDS},
    )
    return {entry.test: entry for entry in answer}


def test_a_call_names_the_command_it_runs(tmp_path: Path) -> None:
    calls = _calls(
        root=tmp_path,
        source=(
            "import tool_api\n"
            "tool_api.module.select(tool_api.ModuleSelectInputs())\n"
            "tool_api.gate(tool_api.GateInputs())\n"
        ),
    )

    assert set(calls) == {False}
    assert calls[False].package == _API
    assert {tuple(called) for called in calls[False].commands} == {
        ("module", "select"),
        ("gate",),
    }
    assert not calls[False].whole


def test_a_model_alone_is_its_command(tmp_path: Path) -> None:
    calls = _calls(
        root=tmp_path,
        source="from tool_api import SchemaGenOutput\nvalue: SchemaGenOutput\n",
    )

    assert {tuple(called) for called in calls[False].commands} == {("schema", "gen")}


def test_a_group_handed_on_is_every_command_in_it(tmp_path: Path) -> None:
    calls = _calls(root=tmp_path, source="import tool_api\nrun(tool_api.module)\n")

    assert {tuple(called) for called in calls[False].commands} == {
        ("module", "list"),
        ("module", "select"),
    }
    assert not calls[False].whole


def test_a_name_given_as_text_is_read_as_the_attribute(tmp_path: Path) -> None:
    calls = _calls(
        root=tmp_path,
        source=(
            "import tool_api\n"
            "getattr(tool_api, 'gate')\n"
            "monkeypatch.setattr(tool_api.module, 'list', fake)\n"
        ),
    )

    assert {tuple(called) for called in calls[False].commands} == {
        ("gate",),
        ("module", "list"),
    }


def test_what_cannot_be_narrowed_is_the_whole_package(tmp_path: Path) -> None:
    """The package as a value, a computed name, its broker: any command at all."""
    for source in (
        "import tool_api\ndef api():\n    return tool_api\n",
        "import tool_api\ngetattr(tool_api, name + 'Inputs')\n",
        "import tool_api\ntool_api.broker.execute(command_path=path)\n",
        "from tool_api import *\n",
    ):
        calls = _calls(root=tmp_path, source=source)

        assert calls[False].whole, source


def test_a_test_file_answers_apart_from_the_source(tmp_path: Path) -> None:
    _write(
        path=tmp_path / "consumer" / "__tests__" / "__unit__" / "test_use.py",
        content="import tool_api as api\napi.schema.gen()\n",
    )
    calls = _calls(root=tmp_path, source="import tool_api\ntool_api.gate()\n")

    assert {tuple(called) for called in calls[False].commands} == {("gate",)}
    assert {tuple(called) for called in calls[True].commands} == {("schema", "gen")}


def test_a_module_importing_no_api_answers_nothing(tmp_path: Path) -> None:
    assert _calls(root=tmp_path, source="import os\nos.getcwd()\n") == {}
