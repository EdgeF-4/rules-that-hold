---
description: Turn the rules in your CLAUDE.md into checks that block commit, push and publish
---
Set up enforced rules for this project.

1. Read CLAUDE.md, AGENTS.md, CONTRIBUTING.md and README.md if present. If `.claude/gate-rules.json` already exists, do not edit it: propose changes in chat.
2. Collect every "never", "always", "do not" and "must" rule. $ARGUMENTS may add rules in the user's own words.
3. Write `.claude/gate-rules.json` (Claude Code asks the owner to approve writes under .claude/; if the write is refused, show the JSON and ask the owner to save it): {"rules": [...]}. Each rule has "id", "words" (the owner's own sentence), "type" and:
   - "forbid": "pattern" (Python regex) matched against ADDED lines; optional "in" / "except" path globs
   - "protect": "paths" (globs that must not change). Add "allow_new": true when new files are fine and only edits to existing ones are not (migrations).
   - "require": "command" that must exit 0 (tests, lint, type check). Use only commands this repo already defines.
   - "block": "pattern" matched against a shell command (for example a forced push)
   Every forbid, protect and block rule needs "bad" (at least 2 examples it must catch) and "good" (at least 2 look-alikes it must let through). Write the examples before the pattern.
4. Run `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/gate.py" selftest` only if the file is new, and fix broken rules by asking the owner to apply the edit.
5. Show a table: rule, how it is enforced. Then list honestly every rule that cannot be checked by code (taste, judgment). Do not fake a check for those.
6. If there is a "require" rule, tell the owner to run the `trust` command in their own terminal.
7. Offer to run `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/gate.py" install-git-hooks`: the same checks then run inside git, which also covers scripts, aliases and the owner's own commits.
