"""The document this repository publishes as `language:python`, which names this tool.

A tool is handed the adapter document it serves; these tests hand it that one,
loaded as the resolver loads it, and drive the tool alone.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from repo_adapter_api import Tier, TierIsolation
from repo_adapter_api.host import load_adapter_configuration

#: The document this repository publishes as `language:python`.
ADAPTER_DOCUMENT = (
    Path(__file__).resolve().parents[3]
    / "adapter"
    / "packages"
    / "repo_adapter"
    / "adapter.yml"
)

configuration = load_adapter_configuration(path=ADAPTER_DOCUMENT)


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
