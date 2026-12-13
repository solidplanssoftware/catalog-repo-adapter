"""The Python executable tool: one Python module made into an executable.

A build tool (`repo_adapter_api.BuildTool`), named by an adapter document as
`commands.build.tool: tool:python-executable`. What it drives is a packager,
which is no fact about the Python language: PyInstaller for a `bundled`
executable and Nuitka for a `compiled` one. What the artifact holds beyond
its imports is worked out by the framework and handed in as `contents`; this
renders it in each packager's own spelling and adds nothing to it.
"""

from __future__ import annotations

from pathlib import Path

from process import Command
from repo_adapter_api import AdapterConfiguration, ArtifactContents, ArtifactForm

from .build_command import build as build_command


class PythonExecutableTool:
    """The build tool every Python adapter that builds executables names."""

    # The contract this tool was written to, stated as a core states it.
    apiVersion = "0.1.0"

    def build(
        self,
        *,
        configuration: AdapterConfiguration,
        entrypoint: Path,
        artifact_name: str,
        dist_path: Path,
        scratch_path: Path,
        form: ArtifactForm,
        contents: ArtifactContents,
        sign_command: Command | None = None,
        unpacked_under: str | None = None,
    ) -> Command | None:
        """Return the command packaging the module that starts at ``entrypoint``."""
        return build_command(
            entrypoint=entrypoint,
            artifact_name=artifact_name,
            dist_path=dist_path,
            scratch_path=scratch_path,
            form=form,
            contents=contents,
            test_directories=tuple(str(glob) for glob in configuration.testDirectories),
            sign_command=sign_command,
            unpacked_under=unpacked_under,
        )


tool = PythonExecutableTool()
