"""What the adapter reads of the environment variables a module's source reads.

A read is a lookup of `os.environ` or `os.getenv`, or of any mapping keyed by
a constant named as a variable's name is (`*_VARIABLE`, `*_ENV_VAR`); the name
is read off the key, following a constant through the module's own files.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

from repo_adapter.__tests__.python_adapter import adapter


def _write(*, path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def _module() -> Any:
    return SimpleNamespace(name="consumer", rootDir=Path("consumer"), entryPoint="")


def _reads(*, root: Path, files: dict[str, str]) -> Any:
    for name, content in files.items():
        _write(path=root / "consumer" / name, content=content)
    return adapter.read_environment(module=_module(), repo_root=root)


def test_a_read_of_os_environ_names_the_variable_it_states(tmp_path: Path) -> None:
    answer = _reads(
        root=tmp_path,
        files={
            "use.py": (
                "import os\n"
                "from os import environ, getenv\n"
                "a = os.environ.get('ALPHA')\n"
                "b = os.environ['BETA']\n"
                "c = os.getenv('GAMMA')\n"
                "d = 'DELTA' in environ\n"
                "e = getenv('EPSILON', '')\n"
            )
        },
    )

    assert [(read.name, read.line) for read in answer.reads] == [
        ("ALPHA", 3),
        ("BETA", 4),
        ("GAMMA", 5),
        ("DELTA", 6),
        ("EPSILON", 7),
    ]


def test_a_variable_set_or_handed_on_whole_is_no_read(tmp_path: Path) -> None:
    answer = _reads(
        root=tmp_path,
        files={
            "use.py": (
                "import os\n"
                "os.environ['SET_HERE'] = '1'\n"
                "child = dict(os.environ)\n"
                "copied = os.environ.copy()\n"
            )
        },
    )

    assert answer.reads == []


def test_a_constant_is_followed_through_the_module_s_own_imports(
    tmp_path: Path,
) -> None:
    answer = _reads(
        root=tmp_path,
        files={
            "__init__.py": "",
            "constants.py": "TOKEN_VARIABLE = 'ACME_TOKEN'\n",
            "use.py": (
                "from collections.abc import Mapping\n"
                "from .constants import TOKEN_VARIABLE\n"
                "def token(environment: Mapping[str, str]) -> str:\n"
                "    return environment.get(TOKEN_VARIABLE, '')\n"
            ),
        },
    )

    assert [(read.name, read.constant) for read in answer.reads] == [
        ("ACME_TOKEN", None)
    ]
    assert {(c.name, c.value) for c in answer.constants} == {
        ("TOKEN_VARIABLE", "ACME_TOKEN")
    }


def test_a_constant_taken_from_outside_the_module_is_answered_as_itself(
    tmp_path: Path,
) -> None:
    answer = _reads(
        root=tmp_path,
        files={
            "use.py": (
                "import os\n"
                "from store import ROOT_VARIABLE as ROOT\n"
                "where = os.environ.get(ROOT)\n"
            )
        },
    )

    assert [(read.name, read.constant) for read in answer.reads] == [
        (None, "ROOT_VARIABLE")
    ]


def test_a_name_worked_out_at_run_time_is_a_read_of_no_name(tmp_path: Path) -> None:
    answer = _reads(
        root=tmp_path,
        files={
            "use.py": (
                "import os\n"
                "def stated(name: str) -> str | None:\n"
                "    return os.environ.get(name)\n"
            )
        },
    )

    assert [(read.name, read.constant, read.line) for read in answer.reads] == [
        (None, None, 3)
    ]


def test_a_mapping_keyed_by_text_is_not_the_environment(tmp_path: Path) -> None:
    answer = _reads(
        root=tmp_path,
        files={"use.py": "settings = {}\nvalue = settings.get('ALPHA')\n"},
    )

    assert answer.reads == []


def test_the_module_s_tests_are_left_out(tmp_path: Path) -> None:
    answer = _reads(
        root=tmp_path,
        files={
            "__tests__/__unit__/test_use.py": "import os\nos.environ.get('ONLY_A_TEST')\n",
        },
    )

    assert answer.reads == []
