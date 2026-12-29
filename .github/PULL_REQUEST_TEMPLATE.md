## Summary

<!-- Describe what this pull request changes and why. -->

## Checklist

- [ ] Each user-visible change has an English bullet under `## [Unreleased]` in `CHANGELOG.md`
- [ ] `sh scripts/check.sh` passes
- [ ] `uv run --no-sync python scripts/check_release.py` passes
- [ ] `uv run --no-project --python 3.12 --with-requirements docs/requirements.txt python scripts/check_docs.py` passes (if docs or READMEs changed)
- [ ] No credentials, local paths, or real market exports are included
