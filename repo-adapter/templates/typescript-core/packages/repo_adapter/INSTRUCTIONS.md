# TypeScript discipline

How a TypeScript repository satisfies the framework's discipline. The rules themselves are in `context`'s `instructions/philosophy-hyperfoundry.md` and `instructions/discipline-hyperfoundry.md`, and the obligations every adapter meets are in `repo-adapter-api`'s README. What is here is the TypeScript spelling of both: the half that would be false for a repository this core does not read.

The adapter is two layers: this core, which is code and holds what is true of every TypeScript repository, and the adapter document that configures it for a layout (`adapter.yml`). Where a spelling below belongs to a layout (the test file patterns, the directories that hold no source, the commands each verb runs), it is the document's, and a repository adapted by another document reads its own.

This file is versioned with the core because it describes what this version of the core does.

## The toolchain is the package's own

A TypeScript repository states its tools in `package.json` and pins them in its lock file. The gate runs them through npm scripts, and the adapter document names those scripts for each verb, or a tool through `npx`, which runs the copy the lock file installed. Either way the version the lock file pins is the version that runs:

| Verb        | Runs                   | What the script holds                                                                                          |
| ----------- | ---------------------- | -------------------------------------------------------------------------------------------------------------- |
| `sync`      | `npm ci`               | the whole lock, the packages and the tools below alike                                                         |
| `format`    | `npm run format:check` | `prettier --check .`                                                                                           |
| `lint`      | `npm run lint`         | `eslint .`                                                                                                     |
| `typecheck` | `npm run check`        | `tsc --noEmit`, or the framework's own checker where one compiles components `tsc` cannot read (`astro check`) |
| `test`      | `npm test`             | the test runner the package depends on                                                                         |

A package nested in the repository with its own `package.json` and lock file is a separate npm project. Its document runs its scripts with `npm --prefix <dir>` and its tools with `npx <tool> <dir>`. The root's scripts do not reach it.

Node is the one tool the lock file cannot pin. The document states it under `requirements`, at the major version the repository's own CI sets up, and the package says the lowest it runs on in `engines.node`.

## Formatting

Prettier formats the whole repository: `prettier --write .`, checked in CI as `prettier --check .`. Its settings are `.prettierrc.json`, and it adds nothing to Prettier's defaults but the plugins a file type needs (`prettier-plugin-astro` for `.astro`). What a repository checks out or generates and does not write goes in `.prettierignore`.

Prettier also formats the YAML, JSON and Markdown the framework's tools write. A file a tool rewrites (`dev gitignore gen`, a store migration) is formatted again before it is committed. Otherwise the gate's `format` refuses it for quoting or list indentation the tool does not share.

## Linting

ESLint, from a flat `eslint.config.js` built from the recommended rule sets: `@eslint/js`'s `recommended`, `typescript-eslint`'s `recommended`, and the framework's own where it has components (`eslint-plugin-astro`'s `recommended`). Paths that are checked out or generated are ignored in the config with `globalIgnores`. `eslint --fix .` is the local form, and `eslint .` is the gate's.

## Type checking

Strict mode, from the framework's strict base (`astro/tsconfigs/strict`) or `"strict": true`. The check emits nothing: `tsc --noEmit`, or `astro check`, which type checks `.astro`, `.ts` and `.tsx` together.

Where TypeScript is run by Node directly (`node scripts/x.ts`, by Node's type stripping, which is why `engines.node` is at least `22.18.0`), the tsconfig holds the code to what stripping can run: `erasableSyntaxOnly`, `verbatimModuleSyntax`, and `allowImportingTsExtensions` with `noEmit`. A script directory with its own tsconfig is checked as a second project (`tsc --noEmit -p scripts`).

`language_version` is the lowest TypeScript the root `package.json`'s `typescript` entry admits (`devDependencies`, then `dependencies`, then `peerDependencies`): `^6.0.0` is `6.0.0`. This core is written for TypeScript `6.0`.

## Tests

A test is a file named `*.test.ts` or `*.test.tsx`, beside the code it exercises or in a test directory the document names. The document's `testFilePatterns` and `testDirectories` are what every reader asks, so a test is found by its name and its place, and never by its content.

It runs under the runner the package already depends on, through `npm test`: Node's own (`node --test "src/**/*.test.ts"`), or Vitest (`vitest run`) where the code needs a runtime Node does not provide, such as a Worker under `@cloudflare/vitest-plugin`. A script that runs both runs them in sequence (`vitest run && node --test ...`). A test imports what it tests and the runner's own module. A test of pure logic imports nothing of the framework's at run time, so it runs without a build.

An import made from a test file is a `testDependencies` edge and never a runtime one.

## Modules and imports

`discover_dependency_groups` reads each source file's imports without a TypeScript parser. These conventions are what keep its answer right:

- **Relative specifiers are resolved as TypeScript resolves them:** the path as written, then with each of `.ts`, `.tsx`, `.mts`, `.cts`, `.js`, `.jsx`, `.mjs`, `.cjs` and `.astro`, then as a directory's `index.*`. A specifier written `./x.js` that names `./x.ts` reaches the `.ts` file. The file found is attributed to the module whose root is the deepest directory holding it.
- **A bare specifier names another module by the `name` in the `package.json` at that module's root**, or by the key `dev`'s module map gives it, which is the module root's dotted path. Anything else is a third-party package and no edge.
- **No tsconfig `paths` aliases.** The core does not read them, so an import through an alias is no edge, and a dependency written that way goes undeclared. Cross a module boundary with a relative specifier, or with the package name of a module that has its own `package.json`.
- **A type-only import is spelled as a whole statement:** `import type { X } from "..."` or `export type { X } from "..."`. The compiler erases it, and the core files it as a `devDependencies` edge (`detectedDev`). The inline form `import { type X, y }` is read as a runtime import, because the statement survives compilation. An import seen both ways counts as runtime.
- **Dynamic imports take a literal string.** `import("./x")` and `require("./x")` are read only where the specifier is a literal, so an import built from a variable is invisible to the graph.

Imports are matched in source whose comments and literal interiors are blanked, so text inside a string, a template or a regular expression is never read as an import. In an `.astro` file, only the frontmatter and the `<script>` blocks are read for imports.

## Comments

`extract_comments` reads `//` and `/* */` comments in every `.ts`, `.tsx`, `.mts`, `.cts`, `.js`, `.jsx`, `.mjs` and `.cjs` file and in an `.astro` file's frontmatter and `<script>` blocks, and `<!-- -->` comments in Astro markup. Each line of a block comment is its own line, with a leading `*` stripped, so a marker that `dev todo` reads sits at the start of a comment line.

`dev todo list` scans only the common source and document types unless it is told otherwise, and those leave TypeScript out. Pass `--include '*.ts' '*.tsx' '*.astro' '*.mjs'`, or state the patterns under the repository's `argDefaults` so a plain `dev todo list` reads them.

The scanner knows strings, template literals with their `${}` holes, and regular expression literals. A string or a regular expression ends at the end of its line, so text it misreads (an apostrophe in JSX text) costs that line alone.

## What a TypeScript module does not have

- **No boundary file.** `read_boundary` answers `None`. A TypeScript module's public surface is whatever its entry point exports, and the framework reads no `external_api` or facade file for it.
- **No API calls.** `read_api_calls` answers nothing. A TypeScript module calls no application's generated API package.
- **No packaging or generated types.** The core does not take the `packaging` or `types` features. npm builds and installs the packages, and the framework neither renders a requirements file nor generates TypeScript types.
- **No environment reads.** The core does not take the `environment` feature, so `dev environment list` refuses it by name. It is asked only of a module an application runs, and a TypeScript repository this core reads declares no application.

## Directories that hold no source

The document's `nonSourcePatterns` names them: `node_modules`, and the caches a framework or a tool keeps (`.astro`, `.wrangler`). A walk skips them. The dependency walk also skips any path with a part whose name starts with `.`. What the language's tools leave behind is ignored through the document's `gitignoreRules`, with each rule's reason.
