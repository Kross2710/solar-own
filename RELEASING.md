# Releasing

This project follows [Semantic Versioning](https://semver.org/spec/v2.0.0.html) and
automates releases with [release-please](https://github.com/googleapis/release-please).

## Version source of truth

`version.json` (repo root) holds the current version. release-please mirrors it to
`frontend/solar-next/package.json` on every release; the backend serves it via
`GET /api/system`. Never edit these by hand — the release PR does. The backend reads
`version.json` once at import (`_SEMVER`, like `_RELEASE`/`_STARTED_AT`), so a runtime
edit needs an API restart — deploys restart anyway.

## Flow

1. Feature/fix PRs land on `dev` with conventional-commit titles (`feat:`, `fix:`, `feat!:`...).
2. `dev` is synced to `main` (PR). The bump comes from the commit titles since the last
   release: `fix:` → PATCH, `feat:` → MINOR, `feat!:`/`BREAKING CHANGE` → MAJOR.
3. On every push to `main`, the `release-please` workflow opens or updates a release PR.
4. Merging the release PR creates the tag `vX.Y.Z`, a GitHub Release and the version-bump
   commit (`version.json`, `package.json`, `CHANGELOG.md`, manifest). The auto-deploy timer
   then ships it.

Force a specific version with a `Release-As: X.Y.Z` footer in a commit body on `main` (release-please reads it from commits since the last release), or set `"release-as": "X.Y.Z"` in `.release-please-config.json` (remove it after the release).

## Changelog

`CHANGELOG.md` follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/). The
`[Unreleased]` section holds curated notes; release-please prepends the generated
`## vX.Y.Z` section on each release — drop the stale `[Unreleased]` content afterwards.

## First release

`0.2.0` — the versioning feature commit itself guarantees the MINOR bump.
