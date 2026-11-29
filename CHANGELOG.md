# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/).

## [1.0.0] - 2026-11-28

### Added

- `skills/pr-triage/SKILL.md`: classify a PR wake-up (noise, ci-fail, rebase,
  finding, green, done) with a fixed priority order, then act.
- Harness notes: how a wake looks outside T3 Code (a background
  `gh pr checks --watch` exiting, or the user re-invoking) and how to classify
  from `gh pr view --json`.
- Inline rules for declining a review finding and for keeping one waiter per PR,
  so the skill works without other skills installed.
- `scripts/classify.py`: optional stdlib classifier over `gh pr view` JSON with
  handled-state tracking, plus fixture-based tests.
- `skill.json`, trigger evals, CI and the vendored validator.
