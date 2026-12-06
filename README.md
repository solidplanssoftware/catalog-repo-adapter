# The shared adapter catalog

Released versions of the repository adapters every project's tree resolves,
and nothing else. It is shared between projects, and a client keeps a fork of
it beside their fork of the adapters. A release is a version and the commit it
was cut from, and each entry states both.

## What is here

`repo-adapter/` holds each release as its source: `<category>/<name>/<version>/packages/<package>/`,
the tracked files of the adapter's module at the released commit, which the
resolver puts on the import path as they are. A release's pull request shows
the adapter's source as it will run.

The catalog states `indexLayout: per-package` in its `catalog.manifest.yml`:
its index is one `.pkgman/pkgs/<namespace>/<name>.yml` per adapter, `latest`
worked out from the versions present, so two releases of different adapters
touch no common file. One version released twice with different source still
meets as an add/add conflict, which is write-once governance at the merge.

## How a release arrives

`ops release project populate` and `submit` in an adapter's own repository
submit it here: a branch named `release/<project>@<version>`, one commit naming the
release, the released commit (`Source:`) and the repository holding it
(`Repository:`), and a pull request against `master`, where `ops release
project notes record` records its notes. Nothing lands on `master` except by
that pull request, and merging it is what releases the version: `ops release
project tag` then tags the adapter's repository at
the released commit.

## The merge check

`.github/workflows/verify.yml` runs `ops release catalog verify` on every pull
request. It refuses a release whose commit is not on its repository's default
branch -- a release branch not yet merged, or rewritten after it was
published -- so the catalog never releases a commit nobody can obtain from
where releases are obtained.

Nothing here names the tree the check runs from: the configuration names
the repository variable `CATALOG_TREE_REPOSITORY` in its place, and the job
runs only in a repository stating it, as `<owner>/<name>`, beside the CI
app's `CI_APP_ID` variable and `CI_APP_PRIVATE_KEY` secret. A fork inherits
the workflow doing nothing until its owner states a tree of their own.

## The workflows are generated

Every workflow under `.github/workflows/` is written by `ops release catalog gen` from
`catalogWorkflows` in `.hyperfoundry/ops/config.yml` -- the tree they check
out and run the tools from, and what else each is told -- and none is edited by
hand. Change the configuration, run `ops release catalog gen` from a checkout of the
tree with `--repo-root` naming this clone, and commit what it writes: every
pull request runs it with `--validate`, which refuses a workflow the
configuration has moved on from.

## Obtaining it

From a project's tree, run `ops release catalog clone --adapter --url <this
repository> --path <an absolute path>`. It clones here
and records the clone in the tree's `repo-adapter` catalog as its pull-only
`published` store, brought up to date from `master` before every read and write.
