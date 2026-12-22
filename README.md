# Rules That Hold

Your CLAUDE.md says "never commit a key". Claude reads it, and a long session later it commits one anyway.
This plugin turns those sentences into checks that run at the moment it matters: `git commit`, `git push`, `publish`, `deploy`. A broken rule blocks the command, and Claude is told which rule and which file, so it fixes the cause.

## Install

    /plugin marketplace add EdgeF-4/rules-that-hold
    /plugin install rules-that-hold@rules-that-hold
    /rules-that-hold:setup

`setup` reads your CLAUDE.md and writes `.claude/gate-rules.json`.

## What makes it different
- **Every rule proves itself.** Rules carry bad and good examples. A rule that misses its own bad example blocks the ship instead of passing silently.
- **No write-then-ship trick.** A command that edits files and commits in one go is refused, because it would be checked too early.
- **History, not just the last diff.** A secret added in one commit and removed in the next still blocks the push.
- **Claude cannot quietly loosen it.** Edits to the rule file from the agent are refused.
- **Your commands, your approval.** Rules that run tests need one `trust` from you, in your own terminal, so a cloned repo cannot run commands on your machine by itself.

## Rule types
| type | blocks when |
|---|---|
| `forbid` | an added line matches a pattern (`in` / `except` limit the paths) |
| `protect` | a listed path changed (`allow_new` lets new files through) |
| `require` | your command (tests, lint) exits non-zero |
| `block` | the shell command itself matches (forced push) |

## Three examples to ask for
1. "Set up rules so you can never commit a Stripe key or a .env file."
2. "Do not let yourself push unless `npm test` passes."
3. "Migrations that already exist must never be edited. New ones are fine."

## Commands
`python3 scripts/gate.py selftest | check | trust | install-git-hooks`

## Limits
It is a guardrail, not a sandbox. The plugin sees commands Claude runs; for scripts, aliases and your own commits run `gate.py install-git-hooks`. `git commit --no-verify` still skips git hooks. It cannot judge taste. Needs Python 3.9+ and git, on macOS, Linux or WSL. No network, no AI call, no data leaves your machine.

## Rules beyond code
For work that is not a git repo (video, content, reports), the paid [Rules That Hold kit](https://edgef4.gumroad.com/l/rules-that-hold) has a rule ledger, per-step packets and a release stamp.
