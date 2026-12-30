# Contributing

Bug reports and small fixes are welcome. For larger changes, please open an issue first to agree on the approach.
Security problems are not reported in issues: see [SECURITY.md](SECURITY.md).

## Development

Requires [uv](https://docs.astral.sh/uv/) and Docker or Podman.

```sh
uv sync
uv run pytest
uv run ruff check && uv run ruff format --check
```

The end-to-end tests run the real image, on their own port and in a temporary folder. They download real APKs:

```sh
tests/e2e.sh manual    # APKs added by hand
tests/e2e.sh github    # apps from GitHub releases
tests/e2e.sh signer    # APKs signed with another key
tests/e2e.sh restore   # restoring the signing key
```

`DOCKER=podman` uses Podman, and `IMAGE` tests an image that is already built.

fdroidserver is run as a command and never imported, because of its license (AGPL).

## Commits and pull requests

1. Create a branch from `main` and keep each pull request to one change.
2. Run the tests and the linter before opening it.
3. Describe what changes and how it was checked.

Commit messages follow [Conventional Commits](https://www.conventionalcommits.org/): one line, in English, in the
imperative. release-please reads them to decide the next version and to write the changelog.

## License

Contributions are licensed under the [MIT License](LICENSE).
