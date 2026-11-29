# skill-pr-triage

[![skills.sh](https://skills.sh/b/dxbh0517/skill-pr-triage)](https://skills.sh/dxbh0517/skill-pr-triage)

An agent skill that decides, in one step, what a pull-request wake-up needs:
nothing, a CI fix, a rebase, a review-finding fix, or the merge. Most wake-ups
are noise (a Vercel preview comment, a duplicate event, a review on an old
commit); this skill makes the agent end those turns silently instead of
re-reading the diff and posting "still waiting".

Part of [dxbh-skills](https://github.com/dxbh0517/dxbh-skills). Browse all skills at
[skills.dxbh.dev](https://skills.dxbh.dev).

## What it does

- Classifies each wake as **noise**, **ci-fail**, **rebase**, **finding**,
  **green** or **done**, with a fixed priority: done > rebase > ci-fail > finding > green > noise.
- Treats deploy-preview and summary-bot comments as noise, except a deploy bot
  reporting a **failed deployment**, which is a CI failure.
- Acts on the class: reads only the failing job log, reruns one infra flake,
  rebases with `--force-with-lease`, verifies findings before fixing or declining
  them, and runs a merge gate only when merging was authorized.
- Keeps one waiter per PR and never polls.
- Ships `scripts/classify.py`, an optional stdlib classifier over
  `gh pr view --json` output that remembers what it already handled.

## Install

```sh
# 1. skills CLI
npx skills add dxbh0517/skill-pr-triage

# 2. hub installer
git clone https://github.com/dxbh0517/dxbh-skills && ./dxbh-skills/install.sh pr-triage

# 3./4. manual clone + symlink into your harness's skills folder
git clone https://github.com/dxbh0517/skill-pr-triage
ln -s "$PWD/skill-pr-triage/skills/pr-triage" ~/.claude/skills/pr-triage   # Claude Code
# or ~/.agents/skills, ~/.cursor/skills, ~/.codex/skills
```

## Triggers

- A PR watcher message: "Update on pull request #N…", "checks failed",
  "conflicts with its base branch", "new comment".
- A background `gh pr checks <n> --watch` exiting.
- "What does this PR need now?", "Vercel commented on the PR".
- Inside `ship` or `signalbox` PR loops (both optional).

Not for opening a PR, writing a code review, or reviewing someone else's PR.

## Classifier script

```sh
gh pr view 42 --json state,headRefOid,mergeStateStatus,mergeable,statusCheckRollup,reviews,comments \
  | python3 skills/pr-triage/scripts/classify.py \
      --last-handled "${TMPDIR:-/tmp}/pr-triage/myrepo-42.json" \
      --save "${TMPDIR:-/tmp}/pr-triage/myrepo-42.json"
# finding: review bot coderabbitai changes_requested (review PRR_kw...)
```

Flags: `--file` instead of stdin, `--optional <check>` for non-required checks
(repeatable), `--json` for every event. Bot login lists live at the top of the script.

## Requirements

- `git` and the GitHub CLI (`gh`), authenticated for the repo.
- Python 3.8+ for the optional classifier (stdlib only).
- Works in Claude Code, Codex, Cursor and T3 Code. In T3 Code it uses
  `watch_pull_request`, `ci_logs` and `ci_rerun`; elsewhere the `gh` equivalents.

## Privacy

The classifier reads PR JSON you pipe to it and writes a small state file
(head SHA, comment/review ids, body hashes, failed check names) to the path you
pass with `--save`. It makes no network calls. Replies to declined findings are
scanned for secrets before posting.

## Development

```sh
python3 tools/check_skill.py
python3 -m unittest discover -s tests
```

## License

MIT
