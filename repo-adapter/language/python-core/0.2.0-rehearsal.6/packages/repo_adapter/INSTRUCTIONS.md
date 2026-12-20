# Python discipline

How a Python repository satisfies the framework's discipline. The rules themselves are in `philosophy-hyperfoundry.md` and `discipline-hyperfoundry.md`, which the repository's `CLAUDE.md` names, stated so that any adapter's author can act on them, and the obligations every adapter meets are in the adapter contract's README, [`repo-adapter-api`](@@DOCS_ROOT@@/developers/libraries/repo-adapter-api/). What is here is the Python spelling of both — the half that would simply be false for a repository this adapter does not adapt.

The adapter it speaks of is two layers: the Python core, which is code and holds what is true of every Python repository, and the adapter document that configures it for a layout (`adapter.yml`). Where a spelling below is a layout's -- `__tests__`, the `__unit__` and `__integration__` tier directories, the directories that hold no Python -- it is the document's, and a repository adapted by another document reads its own.

It is versioned with the core because it describes what this core's version does: each version carries its own copy, and two copies are allowed to differ where the behaviour differs.

A repository reaches this document from its own main context file, and the reference follows from declarations it has already made rather than from a path somebody wired by hand: its manifest says `repoAdapter: language:python` and declares the adapter catalog that turns that coordinate into a package, whose document names the core, `language:python-core`. This file is part of the core's package, at its root beside `__init__.py`, so `dev vendor` places it with the core, at `repo-adapter/language/python-core/<version>/packages/repo_adapter/INSTRUCTIONS.md`.

## The public boundary

An owned module is imported through its package root, or through a submodule the module itself declares public in `__public_submodules__` in its root `__init__.py` — `schema` declares `compatibility`, `generator`, `parser` and `resolver`, and a module that declares nothing has exactly one door. Internal paths (`schema.src.*`, `manifest.__types__.*`) are the module's own business and are refused even where the import would resolve.

When a consumer needs a symbol the boundary does not expose, export it at the boundary. Deepening the import moves the coupling rather than declaring it, and the next consumer copies the deeper path.

Lint rule ROI001 reads each module's declaration with `ast` rather than by importing the package, and applies it to every consumer — so widening the tuple widens the surface identically everywhere at once, which is the reason to treat an addition to it as a design change rather than an unblocking edit.

The export surface this adapter reads is `external_api.py` beside the module root: `read_boundary` with `exports` answers what it imports and exports, `None` where it does not exist, and `module export list` refuses an export passed straight through from a module the module does not own — a module's public boundary is for what the module answers for, not a corridor to somebody else's.

## The submodule facade

A submodule reaches a module of its own repository that lies outside its top-level module only through that top-level module's `submodule_api.py`, which re-exports the subset that genuinely crosses the module boundary. Packages define, the facade exposes, and nothing is defined in the facade itself; siblings import a module's own constants submodule directly rather than through it.

Another repository's package is different: the submodule that calls it declares its coordinate in the manifest and writes the import itself — a package that runs dev-tool's commands imports `dev_tool_api` itself, with `dev-tool:dev-tool-api` among that submodule's own `dependencies`. `read_boundary` with `facade` is why it matters where the import is written. Whatever `submodule_api.py` imports is read as handed to every module nested under it, so a change in a package the facade imports selects the whole nest; a package imported where it is called is an edge `discover_dependency_groups` attributes to the caller, and a change in it selects the caller and what depends on it. So the facade holds what the generated types bind and what the application as a whole is built on, and not a package one or two submodules use.

Generated types inside a submodule bind `TypeBase` through that facade rather than through the runtime package: `resolve_type_runtime_binding` turns the owning ancestor's repository-relative root into a dotted package path and answers `<package>.submodule_api`, so `impl_tool` becomes `impl_tool.submodule_api`. Where the ancestor is the repository being generated, the package name comes from the packaging declaration — `package-dir` in `pyproject.toml` — rather than from the directory's name, because the two differ wherever a distribution carries a hyphen.

## What a Python tree looks like

`conventions-hyperfoundry.md` says that where a repository keeps its implementation in `src/`, everything in it is either a declared unit or machinery, and `philosophy-hyperfoundry.md` that a module is reached through its package root. Python's spelling of all three:

- **The machinery directories are `__tests__/`, `__types__/` and `__pycache__/`.** A directory under `src/` that is not one of them is a package and is declared in the manifest; the three are exempt because they are a module's tests, its generated types, and the interpreter's own cache rather than units anybody answers for.
- **A unit that is one file is a `.py` file**, declared with `rootDir` and `entryPoint` both naming it. A shared constants module is `src/constants.py` — one file, declared, and a leaf every consumer visibly depends on.
- **The public surface at the package root is the root `__init__.py`**, the facade modules it names in `__public_submodules__`, the generated `__types__/`, and the package's schema. Nothing else belongs beside them.
- **One entrypoint spelling**, so the invocation is `python -m <module>.src.app` for every application in the tree and a caller never has to look one up.

## How a repository is packaged

`conventions-hyperfoundry.md` says the build discovers a repository's packages rather than being handed a second list of them. Python's answer is a wrapper directory: the package sits at `<repo>/packages/<name>`, `[tool.setuptools.packages.find]` declares `where = ["packages"]`, and the list follows from the tree.

The wrapper is not decoration, and the measurement that settled it is worth keeping. A package that *is* its repository root installs editable through a `.pth` file that imports a finder, which pyright cannot read; a package under a directory that holds packages and nothing else installs as a plain path entry naming that directory, which pyright follows from any execution root. So the layout that lets a type checker resolve the repository is the same layout that lets the build discover it, and a clone no longer has to be checked out under the package's own name for either to work.

Two consequences a caller meets. A path is not a package name — the name is counted from the `where` directory, so `cli/packages/cli` is `cli` and never `cli.packages.cli`. And a distribution's name is not always its package's: `impl-tool` is checked out at `impl-tool` and imported as `impl_tool`, which is why a generated binding reads the `package-dir` declaration rather than the directory name.

## Tests

A module's tests are co-located in a `__tests__` package beside the code they exercise, and every `__tests__` directory carries an `__init__.py`. The file is not decoration: under pytest's `importlib` import mode a directory that is not a package contributes no package prefix to the modules inside it, so two test modules of the same name in two subsystems collide, and a helper imported relative to a directory that is not a package has no parent to resolve against.

Beside the code means beside the *module*: a test of a module nested in another sits in the nested module's `__tests__`, not in its holder's. `test_directories` is how a run narrowed to what a change reaches finds a module's tests, by the directories under its root, so a test kept in the holder runs whenever anything beneath the holder changes. Lint rule TST001 reads what a test is about off its imports, attributed to modules the way `discover_dependency_groups` attributes them, and refuses a test whose imports converge on a module nested in the one holding it. A module that is one `.py` file has no directory to keep a test in, so its tests are its holder's. Fixtures every test package needs go in a `conftest.py` at the package root, which reaches each of them; one inside a `__tests__` reaches that directory alone.

A test's tier is a package inside `__tests__` named for it between double underscores: `__tests__/__unit__/` and `__tests__/__integration__/`, each with its own `__init__.py`, for the reason `__tests__` has one. A test that builds a real repository, starts a real process or runs git for real goes in `__integration__`; everything else goes in `__unit__`, and none is kept anywhere else: `dev test` refuses a test in no declared tier's package, and lint rule TST002 one kept directly in `__tests__`. The unit tier is held to starting no process: a test in `__unit__` that reaches `subprocess.Popen` -- which `subprocess.run`, `check_call`, `check_output` and `os.popen` all go through -- or `os.system` fails with `ProcessStartedInProcessIsolatedTier`, naming what it tried to start. Replace the function that crosses the boundary (`monkeypatch.setattr(subprocess, "run", ...)`, or the module's own wrapper) and the test never reaches it. A file whose tests are of both kinds becomes two files of one name, one in each tier's package, the integration one importing the helpers they share from `..__unit__.<module>`; a fixture is not imported, since pytest finds a fixture by the module it is defined in, so it is stated in each or kept in a `conftest.py` both reach. A relative import from a tier's package is counted from that package, so `from ..helpers import x` reaches `__tests__/helpers.py` and the module under test is one level further up than it was. TST001 reads a tiered test as a test of the module whose `__tests__` holds it, and sends a misplaced one to the same tier where it belongs.

An import made from a test file is a `testDependencies` edge and never a runtime one. Which files those are is this adapter's answer, `test_directories` with `test_file_patterns`, and every reader asks it rather than spelling a directory: a `__tests__` package, which is this discipline's layout, and equally a `tests` directory, a `conftest.py`, and the file names pytest collects — `python_files` where the repository states one, `test_*.py` and `*_test.py` where it does not — so a Python repository laid out another way has its test imports filed the same. Detection reads the location rather than the import, which is why a helper that both test and production code need belongs outside `__tests__` — a test-library module, declared as one.

## Generated files

Three kinds of generated file live in a Python repository, and none of them is edited by hand:

| Generated | Source of truth | Regenerate with |
| --- | --- | --- |
| `__types__/` model modules | `schema.yml` / `*.schema.yml` | `schema gen` |
| a command's `__types__/inputs.py` | `<command>.config.yml` | `command gen` |
| an app's `<app>_api` package, its client | registries + command configs | `api gen` |

Only the first is this adapter's: `generate_types` renders it, and what a generated type module is called is a fact about Python. The other two are host-language artifacts and are Python in every repository whatever language that repository is otherwise written in, because commands are loaded in process.

A repository excludes them from the checks that apply to hand-written source rather than exempting them one at a time — the `lint` command's `exclude` naming `**/__types__` is the pattern, and `dev lint` reads past each app's `<app>_api` package itself, naming it from the app definition rather than from a pattern that would also match a hand-written package ending in `_api` — and the `--validate` form of each generator is what holds the no-hand-edits rule: it renders afresh and compares, so a hand edit reports as drift on the next run whether or not anyone remembered to look.

If a generated file must change to unblock a bootstrap — the CLI cannot boot on stale generated code — hand-patch it minimally, then regenerate and confirm `--validate` parity.

## Deriving a value rather than mutating one

Generated models are frozen pydantic models. Assignment after construction raises; the change is `model.copy(field=value)`, and the value it returns has to be reinserted into whatever holds the original.

That last clause is the one that costs something. A helper handed a model and asked to report through it cannot be fixed by copying inside itself — the copy is local and is discarded when the helper returns, leaving the caller holding the value it passed in. A helper that has something to say returns it.

## Annotation-only dependencies

An import needed only to resolve an annotation goes inside `if TYPE_CHECKING:` and is a `devDependencies` edge: real, and of a different kind from a runtime one. `discover_dependency_groups` reports it in `detectedDev`, and an import seen both guarded and unguarded counts as runtime, so the two sets never overlap.

This is what lets a repository name a type it never imports at run time without declaring a runtime dependency on the package that defines it — and, where the annotation is the *only* reason for the edge, what makes vendoring the contract the right answer instead.

## Directories that hold no Python

The adapter document's `nonSourcePatterns` names them, and `non_source_patterns` answers them: `__pycache__`, `.venv`, `node_modules`, `*.egg-info`, and the caches mypy, ruff and pytest leave behind. A walk skips them and a digest keying a build ignores them, so a build key does not move every time a tool rewrites one of its own files.

A vendored `lib/` and an ignored output directory are the repository's own answer rather than this adapter's, and both are declared where the repository declares such things — an output directory is ignored as `/build/` rather than `build`, because an unanchored pattern matches a directory of that name at any depth and Python repositories keep source in directories called that.
