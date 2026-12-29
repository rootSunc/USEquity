# Contributing

Thank you for your interest in USEquity.

## Issues and bug reports

Open an issue to report a bug, a data discrepancy, or a feature idea. For bugs,
include the command you ran, the error message, and the output of `useq doctor`
with local paths and credentials redacted.

Report security vulnerabilities privately through [SECURITY.md](SECURITY.md)
rather than a public issue.

## Local setup and checks

The workspace lock uses a published `equitylake-core` release from PyPI.
To test a candidate wheel separately, run
`sh scripts/check_core_wheel.sh /path/to/equitylake_core-*.whl`.
This replaces the engine in the development environment only. Run
`uv sync --locked` to restore the published version.

See [Project layout and checks](docs/en/development.md) for the package map and
test organization. No vendor API keys are needed to run the test suite; vendor
parsers are tested against synthetic fixtures in `tests/fixtures/`.

Run the offline checks before opening a pull request:

```sh
sh scripts/check.sh
uv run --no-sync python scripts/check_release.py
uv run --no-project --python 3.12 --with-requirements docs/requirements.txt python scripts/check_docs.py
```

On a fresh machine, run the [quickstart](docs/en/getting-started/quickstart.md)
once to cache the DuckDB extensions used by offline checks.

## Changelog

Record each user-visible change in [CHANGELOG.md](CHANGELOG.md) under
`## [Unreleased]` in the same pull request. Write an English bullet starting
with `- `. Describe what users will see and any action they need to take.
Update an existing bullet when refining the same change. Link only to public
material.

Run `uv run --no-sync python scripts/check_changelog.py --base HEAD` for local
edits. Use the PR base commit to check a branch. CI compares the actual
bullets for changes to the main or plugin source, versioned contracts,
migrations, runtime dependencies, Python requirements and entry points.
Rewrapping text and editing past releases do not count. Changes confined
to tests, documentation or development tooling need no entry.

When preparing a release, leave `## [Unreleased]` empty and move its entries
under `## [X.Y.Z] — YYYY-MM-DD · One English sentence summarizing the release`.
Use the package version and the release date. Keep older sections intact.
The tagged build checks the heading and uses its summary in the GitHub
release title and at the start of the notes.

## Contracts, packaging and documentation

- Dataset contracts live in `contracts/` and are validated by
  `tests/arch/test_contracts.py`. Any change to columns, keys, or read
  semantics must update the schema version and migration notes.
- When adding a tracked documentation page, fixture, or packaged asset, list it
  in `.gitignore` (if Markdown or text) and in `pyproject.toml` under
  `[tool.hatch.build.targets.sdist]`.
- Keep English documentation in `docs/en/`, dataset notes in
  `docs/methodology.md`, and field descriptions in `docs/fields.txt`. Keep the
  root `README.md` and its `README.<locale>.md` translations in sync when
  changing commands or coverage summaries.

## Credentials and data hygiene

Never commit API keys, `.env` files, credential files, local lake files, raw
vendor downloads, personal email addresses, or local home paths. Use synthetic
values and placeholder addresses such as `you@example.com` in fixtures and
examples.
