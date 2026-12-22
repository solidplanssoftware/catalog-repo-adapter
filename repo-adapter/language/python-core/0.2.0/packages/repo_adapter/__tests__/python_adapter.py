"""The python adapter these tests are run against.

An adapter is a language core and a configuration document, so what a test
here asserts about the adapter is asserted about the two this repository
publishes, put together the way a resolver puts them together: the core this
package is, configured by `adapter/packages/repo_adapter/adapter.yml`, with the
two tools that document names for `test` and `build`.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from repo_adapter_api import Tier, TierIsolation
from repo_adapter_api.host import configure_adapter, load_adapter_configuration

from pytest_tool import tool as pytest_tool
from python_executable_tool import tool as python_executable_tool
from repo_adapter import core

#: The document this repository publishes as `language:python`.
ADAPTER_DOCUMENT = (
    Path(__file__).resolve().parents[3]
    / "adapter"
    / "packages"
    / "repo_adapter"
    / "adapter.yml"
)

configuration = load_adapter_configuration(path=ADAPTER_DOCUMENT)
adapter = configure_adapter(
    core=core,
    configuration=configuration,
    tools={"test": pytest_tool, "build": python_executable_tool},
)


def run_tiers(
    *,
    skipped: Sequence[str] = (),
    process_isolated: Sequence[str] = (),
    directory_isolated: Sequence[str] = (),
) -> list[Tier]:
    """The tiers a run is handed: each one named, as the run is to treat it."""
    return [
        Tier(
            name=name,
            skipped=name in skipped,
            isolated=TierIsolation(
                process=name in process_isolated,
                directory=name in directory_isolated,
            ),
        )
        for name in dict.fromkeys((*skipped, *process_isolated, *directory_isolated))
    ]
