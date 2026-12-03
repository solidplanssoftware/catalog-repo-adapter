"""The TypeScript language core: what is true of any TypeScript repository.

Written for the website repository's onboarding. It reads a repository's npm
packaging with the standard library alone, since a core runs inside the
compiled dev and has no TypeScript toolchain in reach.
"""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING

from repo_adapter_api import (
    DependencyGroups,
    all_non_source_patterns,
    is_non_source,
    is_test_file,
    test_patterns_of,
)

if TYPE_CHECKING:
    from repo_adapter_api import (
        AdapterConfiguration,
        ApiCalls,
        Boundary,
        BoundaryFile,
        ManifestModule,
        ModuleByPackage,
    )

#: A version as a range spells its bound: 6, 6.0 or 6.0.3, with x wildcards.
_VERSION = re.compile(r"\d+(?:\.(?:\d+|[xX*]))*")

#: The files read as TypeScript, JavaScript among them, since a TypeScript
#: repository holds both and they import one another.
_SCRIPT_SUFFIXES = frozenset(
    {".ts", ".tsx", ".mts", ".cts", ".js", ".jsx", ".mjs", ".cjs"}
)
#: An Astro component: TypeScript in its frontmatter and its <script> blocks,
#: markup around them.
_ASTRO_SUFFIX = ".astro"

#: What a `/` follows where it opens a regular expression rather than divides.
_REGEX_AFTER_PUNCTUATION = frozenset("(,=:[!&|?{};+-*%<>~^")
_REGEX_AFTER_WORDS = frozenset(
    {
        "return", "typeof", "case", "do", "else", "in", "of", "new", "delete",
        "void", "throw", "instanceof", "yield", "await",
    }
)
_WORD = re.compile(r"[\w$]+")


def _scan(*, source: str) -> tuple[str, list[tuple[int, str]]]:
    """The source with its comments blanked, and each comment line's text."""
    blanked, _, comments = _scan_masked(source=source)
    return blanked, comments


def _scan_masked(*, source: str) -> tuple[str, str, list[tuple[int, str]]]:
    """The source with its comments blanked, the same with every literal's
    inside masked too, and each comment line's text.

    The masked source is what imports are matched in, so that text inside a
    string, a template or a regular expression is never read as one; a match's
    span then reads the specifier from the blanked source, which keeps it.

    A hand-written scanner, since a core has no TypeScript parser in reach. It
    knows strings, template literals with their `${}` holes, regular
    expression literals and both comment forms. A string or a regular
    expression ends at the end of its line, as the language has it, so text
    this scanner misreads -- an apostrophe in JSX text -- costs that line
    alone. Blanking keeps every newline, so a line counted in the blanked
    source is the line in the file.
    """
    out: list[str] = []
    comments: list[tuple[int, str]] = []
    # The insides of the literals, as spans: blanking keeps every length, so a
    # span of the source is the same span of the blanked source.
    literals: list[tuple[int, int]] = []
    line = 1
    index = 0
    length = len(source)
    # Each open template literal's brace depth at its `${`, innermost last.
    templates: list[int] = []
    depth = 0
    previous = ""  # the last significant character or word outside a comment

    def take_comment(text: str, start_line: int) -> None:
        for offset, part in enumerate(text.split("\n")):
            cleaned = part.strip()
            if offset or text.startswith("*"):
                cleaned = cleaned.lstrip("*").strip()
            if cleaned:
                comments.append((start_line + offset, cleaned))

    while index < length:
        char = source[index]
        following = source[index + 1] if index + 1 < length else ""
        if char == "/" and following == "/":
            end = source.find("\n", index)
            end = length if end == -1 else end
            take_comment(source[index + 2 : end], line)
            out.append(" " * (end - index))
            index = end
            continue
        if char == "/" and following == "*":
            close = source.find("*/", index + 2)
            end = length if close == -1 else close + 2
            take_comment(source[index + 2 : length if close == -1 else close], line)
            blanked = re.sub(r"[^\n]", " ", source[index:end])
            out.append(blanked)
            line += blanked.count("\n")
            index = end
            continue
        if char in "'\"":
            end = index + 1
            while end < length and source[end] not in (char, "\n"):
                end += 2 if source[end] == "\\" else 1
            closed = end < length and source[end] == char
            literals.append((index + 1, end))
            end = end + 1 if closed else end
            out.append(source[index:end])
            index = end
            previous = "string"
            continue
        if char == "`" or (char == "}" and templates and depth == templates[-1]):
            if char == "}":
                templates.pop()
            end = index + 1
            while end < length:
                if source[end] == "\\":
                    end += 2
                    continue
                if source[end] == "`":
                    end += 1
                    break
                if source[end] == "$" and end + 1 < length and source[end + 1] == "{":
                    end += 2
                    templates.append(depth)
                    depth += 1
                    break
                end += 1
            chunk = source[index:end]
            out.append(chunk)
            literals.append((index + 1, end))
            line += chunk.count("\n")
            index = end
            previous = "string"
            continue
        if char == "/" and (
            previous == ""
            or (previous in _REGEX_AFTER_PUNCTUATION and source[index - 1 : index] != "<")
            or previous in _REGEX_AFTER_WORDS
        ):
            end = index + 1
            in_class = False
            while end < length and source[end] != "\n":
                if source[end] == "\\":
                    end += 2
                    continue
                if source[end] == "[":
                    in_class = True
                elif source[end] == "]":
                    in_class = False
                elif source[end] == "/" and not in_class:
                    end += 1
                    break
                end += 1
            out.append(source[index:end])
            literals.append((index, end))
            index = end
            previous = "regex"
            continue
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
        if char == "\n":
            line += 1
        if char.isalnum() or char in "_$":
            word = _WORD.match(source, index)
            end = word.end() if word else index + 1
            out.append(source[index:end])
            previous = source[index:end]
            index = end
            continue
        if not char.isspace():
            previous = char
        out.append(char)
        index += 1
    blanked = "".join(out)
    masked = list(blanked)
    for start, end in literals:
        for position in range(start, min(end, len(masked))):
            if masked[position] != "\n":
                masked[position] = "_"
    return blanked, "".join(masked), comments


#: Where an Astro component's frontmatter is, and its script blocks.
_ASTRO_FRONTMATTER = re.compile(r"\A(\s*---[^\n]*\n)(.*?)(\n---)", re.DOTALL)
_ASTRO_SCRIPT = re.compile(r"(<script\b[^>]*>)(.*?)(</script>)", re.DOTALL | re.IGNORECASE)
_HTML_COMMENT = re.compile(r"<!--(.*?)-->", re.DOTALL)


def _script_regions(*, source: str, suffix: str) -> list[tuple[int, str]]:
    """Each part of a file that is TypeScript, with the line it starts on."""
    if suffix in _SCRIPT_SUFFIXES:
        return [(1, source)]
    if suffix != _ASTRO_SUFFIX:
        return []
    regions: list[tuple[int, str]] = []
    frontmatter = _ASTRO_FRONTMATTER.match(source)
    if frontmatter:
        regions.append((frontmatter.group(1).count("\n") + 1, frontmatter.group(2)))
    for script in _ASTRO_SCRIPT.finditer(source):
        start = script.start(2)
        regions.append((source.count("\n", 0, start) + 1, script.group(2)))
    return regions


def _read(*, path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError) as exc:
        raise RuntimeError(f"Failed to read TypeScript source: {path}") from exc


#: The forms an import is read in, matched in the masked source, so each
#: specifier is a quoted literal whose inside is masked: `'___'`. The `type`
#: group marks an import made for the type checker alone.
_SPECIFIER = r"(?P<quote>['\"])(?P<specifier>_*)(?P=quote)"
_IMPORT_FORMS = (
    re.compile(
        r"\b(?:import|export)\s+(?P<type>type\s+)?"
        r"(?:[\w$*{}\s,]|\bas\b)*?\bfrom\s*" + _SPECIFIER
    ),
    re.compile(r"\bimport\s*" + _SPECIFIER),
    re.compile(r"\bimport\s*\(\s*" + _SPECIFIER + r"\s*[,)]"),
    re.compile(r"\brequire\s*\(\s*" + _SPECIFIER + r"\s*\)"),
)
#: What a relative specifier may name, tried in this order, as TypeScript's
#: resolution does: the path as written, with each suffix, then as a directory.
_RESOLVED_SUFFIXES = (".ts", ".tsx", ".mts", ".cts", ".js", ".jsx", ".mjs", ".cjs", ".astro")


def _imports(*, source: str, suffix: str) -> list[tuple[str, bool]]:
    """Each specifier the file imports, and whether only the type checker needs it."""
    found: list[tuple[str, bool]] = []
    for _, region in _script_regions(source=source, suffix=suffix):
        blanked, masked, _ = _scan_masked(source=region)
        for form in _IMPORT_FORMS:
            for match in form.finditer(masked):
                start, end = match.span("specifier")
                type_only = "type" in form.groupindex and bool(match.group("type"))
                found.append((blanked[start:end], type_only))
    return found


def _package_of(*, specifier: str) -> str:
    """The package a bare specifier names: `a` of `a/b`, `@s/a` of `@s/a/b`."""
    parts = specifier.split("/")
    return "/".join(parts[:2]) if specifier.startswith("@") else parts[0]


def _resolve_relative(*, specifier: str, importer: Path) -> Path:
    """The file a relative specifier names, or the path it names where none is."""
    target = (importer.parent / specifier).resolve()
    if target.is_file():
        return target
    # `./x.js` may name `./x.ts`, as TypeScript resolves it.
    stem = target.with_suffix("") if target.suffix in _RESOLVED_SUFFIXES else target
    for candidate in [stem.with_name(stem.name + s) for s in _RESOLVED_SUFFIXES] + [
        stem / f"index{s}" for s in _RESOLVED_SUFFIXES
    ]:
        if candidate.is_file():
            return candidate
    return target


def _package_json(*, directory: Path) -> dict[str, object] | None:
    """The directory's own package.json, or None where it holds none."""
    path = directory / "package.json"
    if not path.is_file():
        return None
    try:
        document = json.loads(path.read_text(encoding="utf-8-sig"))
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise RuntimeError(f"Failed to parse package.json: {path}") from exc
    return document if isinstance(document, dict) else None


def _lowest_admitted(*, spec: str) -> str | None:
    """The lowest version an npm range admits, as far as it is written."""
    lowest: tuple[tuple[int, ...], str] | None = None
    for alternative in spec.split("||"):
        alternative = alternative.strip()
        if not alternative or alternative.startswith("<"):
            continue
        found = _VERSION.search(alternative)
        if found is None:
            continue
        written = re.sub(r"\.[xX*].*$", "", found.group(0))
        key = tuple(int(part) for part in written.split("."))
        if lowest is None or key < lowest[0]:
            lowest = (key, written)
    return lowest[1] if lowest else None


class TypeScriptCore:
    """The TypeScript language core every TypeScript document configures."""

    apiVersion = "0.0.0"
    language = "typescript"
    # Run on the website repository, whose lock file pins typescript 6.0.3.
    languageVersions = "6.0"

    def language_version(self, *, repo_root: Path) -> str | None:
        """The lowest TypeScript the root package.json's typescript entry admits."""
        document = _package_json(directory=repo_root)
        if document is None:
            return None
        for group in ("devDependencies", "dependencies", "peerDependencies"):
            entries = document.get(group)
            if isinstance(entries, dict) and isinstance(entries.get("typescript"), str):
                return _lowest_admitted(spec=entries["typescript"])
        return None

    def resolve_package_name(self, *, directory: Path, repo_root: Path) -> str | None:
        """The name a directory's own package.json gives it, or None."""
        document = _package_json(directory=directory)
        name = document.get("name") if document else None
        return name if isinstance(name, str) and name else None

    # The dependencies feature.

    def _module_roots(
        self, *, module: ManifestModule, repo_root: Path, module_by_package: ModuleByPackage
    ) -> dict[Path, str]:
        """Each module's root directory, by the module it roots.

        dev keys `module_by_package` by a module's root as a dotted path
        (`distribution`), and gives a module rooted at the repository's root
        no key, so the module being walked adds its own root.
        """
        roots = {
            (repo_root / key.replace(".", "/")).resolve(): value
            for key, value in module_by_package.items()
        }
        roots[(repo_root / str(module.rootDir)).resolve()] = str(module.name)
        return roots

    @staticmethod
    def _owner(*, path: Path, roots: dict[Path, str]) -> str | None:
        """The module whose root is the deepest directory holding a path."""
        held = [root for root in roots if root == path or root in path.parents]
        return roots[max(held, key=lambda root: len(root.parts))] if held else None

    def discover_dependency_groups(
        self,
        *,
        module: ManifestModule,
        repo_root: Path,
        module_by_package: ModuleByPackage,
        configuration: AdapterConfiguration,
    ) -> DependencyGroups:
        """The modules a module's TypeScript imports, by kind of import."""
        root = repo_root.resolve()
        module_root = (root / str(module.rootDir)).resolve()
        name = str(module.name)
        non_source = all_non_source_patterns(
            patterns=tuple(str(glob) for glob in configuration.nonSourcePatterns)
        )
        tests = test_patterns_of(
            directories=tuple(str(glob) for glob in configuration.testDirectories),
            file_patterns=tuple(str(glob) for glob in configuration.testFilePatterns),
        )
        files = (
            [module_root]
            if module_root.is_file()
            else sorted(
                path
                for path in module_root.rglob("*")
                if path.is_file()
                and (path.suffix in _SCRIPT_SUFFIXES or path.suffix == _ASTRO_SUFFIX)
            )
        )
        scan_root = module_root.parent if module_root.is_file() else module_root
        roots = self._module_roots(
            module=module, repo_root=root, module_by_package=module_by_package
        )
        # A bare specifier names a module by the package.json name at its root.
        by_name = {
            package: owner
            for directory, owner in roots.items()
            if (package := self.resolve_package_name(directory=directory, repo_root=root))
        }
        detected: set[str] = set()
        detected_test: set[str] = set()
        detected_dev: set[str] = set()
        for path in files:
            relative = path.relative_to(scan_root)
            if is_non_source(relative_path=relative, patterns=non_source) or any(
                part.startswith(".") for part in relative.parts
            ):
                continue
            owner = self._owner(path=path, roots=roots)
            if owner is not None and owner != name:
                continue
            is_test = is_test_file(relative_path=relative, patterns=tests)
            for specifier, type_only in _imports(source=_read(path=path), suffix=path.suffix):
                if specifier.startswith((".", "/")):
                    dependency = self._owner(
                        path=_resolve_relative(specifier=specifier, importer=path),
                        roots=roots,
                    )
                else:
                    package = _package_of(specifier=specifier)
                    dependency = by_name.get(package) or module_by_package.get(package)
                if dependency is None or dependency == name:
                    continue
                if is_test:
                    detected_test.add(dependency)
                elif type_only:
                    detected_dev.add(dependency)
                else:
                    detected.add(dependency)
        return DependencyGroups(
            detected=detected,
            detectedTest=detected_test,
            detectedDev=detected_dev - detected,
        )

    def read_boundary(
        self,
        *,
        module: ManifestModule,
        repo_root: Path,
        module_by_package: ModuleByPackage,
        boundary: Boundary,
    ) -> BoundaryFile | None:
        """None: a TypeScript module keeps no boundary file the framework reads."""
        return None

    def read_api_calls(
        self,
        *,
        module: ManifestModule,
        repo_root: Path,
        module_by_package: ModuleByPackage,
        apis: object,
        configuration: AdapterConfiguration,
    ) -> Sequence[ApiCalls]:
        """Empty: a TypeScript module calls no application's API package."""
        return []

    # The comments feature.

    def extract_comments(self, *, path: Path) -> list[tuple[int, str]]:
        """Each comment's line and text: //, /* */ and, in Astro markup, <!-- -->."""
        suffix = path.suffix.lower()
        if suffix not in _SCRIPT_SUFFIXES and suffix != _ASTRO_SUFFIX:
            return []
        source = _read(path=path)
        found: list[tuple[int, str]] = []
        for start, region in _script_regions(source=source, suffix=suffix):
            _, comments = _scan(source=region)
            found.extend((start + number - 1, text) for number, text in comments)
        if suffix == _ASTRO_SUFFIX:
            scripted = [
                (match.start(2), match.end(2))
                for match in _ASTRO_SCRIPT.finditer(source)
            ]
            frontmatter = _ASTRO_FRONTMATTER.match(source)
            if frontmatter:
                scripted.append((frontmatter.start(2), frontmatter.end(2)))
            for comment in _HTML_COMMENT.finditer(source):
                if any(start <= comment.start() < end for start, end in scripted):
                    continue
                first = source.count("\n", 0, comment.start(1)) + 1
                for offset, part in enumerate(comment.group(1).split("\n")):
                    if part.strip():
                        found.append((first + offset, part.strip()))
        return sorted(found)


core = TypeScriptCore()
