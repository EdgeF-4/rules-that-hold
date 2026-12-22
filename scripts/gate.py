#!/usr/bin/env python3
"""Rules That Hold: block commit, push and publish when a project rule is broken.
Standard library only. No network, no AI call.

  gate.py selftest   prove every rule catches its bad example
  gate.py check      run all rules on this repo now
  gate.py trust      (you, not the agent) allow this file's "require" commands to run
  gate.py install-git-hooks   also check inside git itself (covers scripts, aliases, your own commits)
"""
import fnmatch, hashlib, json, os, re, shlex, shutil, subprocess, sys
from pathlib import Path

RULES = ".claude/gate-rules.json"
TYPES = ("forbid", "protect", "require", "block")
EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"
SHIP = [r"\bgit\b[^;&|\n]*?\s(commit|push)\b", r"\b(npm|pnpm|yarn|cargo)\s+publish\b", r"\bgh\s+(pr\s+create|release\s+create)\b",
        r"\btwine\s+upload\b", r"\b(vercel|netlify|fly|wrangler|firebase)\b[^;&|\n]*\bdeploy\b", r"\bvercel\b[^;&|\n]*--prod\b"]


def git(root, *args):
    p = subprocess.run(["git", "-c", "core.quotepath=off", *args], cwd=root, capture_output=True, text=True, errors="replace")
    return p.stdout if p.returncode == 0 else None


def repo_root(cwd):
    out = git(cwd, "rev-parse", "--show-toplevel")
    return Path(out.strip()) if out else None


def find_rules(cwd):
    root = repo_root(cwd) or Path(cwd)
    return root, root / RULES


def load(path):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    rules = data.get("rules")
    if not isinstance(rules, list):
        raise ValueError('"rules" must be a list')
    need = {"forbid": "pattern", "block": "pattern", "protect": "paths", "require": "command"}
    for r in rules:
        if r.get("type") not in TYPES:
            raise ValueError(f"rule {r.get('id')}: type must be one of {TYPES}")
        for k in ("id", "words", need[r["type"]]):
            if not r.get(k):
                raise ValueError(f"rule {r.get('id')}: missing {k}")
        if r["type"] in ("forbid", "block"):
            re.compile(r["pattern"])
    for p in data.get("ship", []):
        re.compile(p)
    return data


def path_match(path, globs):
    return any(fnmatch.fnmatch(path, g) or fnmatch.fnmatch(path.rsplit("/", 1)[-1], g) for g in globs)


def hits(rule, text):
    """Does one example (a line of code, a path or a command) break this rule?"""
    if rule["type"] == "protect":
        return path_match(text, rule["paths"])
    return re.search(rule["pattern"], text) is not None


def selftest(data):
    broken, unproven = [], []
    for r in data["rules"]:
        if r["type"] == "require":
            continue
        if not r.get("bad"):
            unproven.append(r["id"])
        broken += [f"{r['id']}: misses its bad example {x!r}" for x in r.get("bad", []) if not hits(r, x)]
        broken += [f"{r['id']}: wrongly catches its good example {x!r}" for x in r.get("good", []) if hits(r, x)]
    return broken, unproven


def base_ref(root, pushing):
    if git(root, "rev-parse", "--verify", "-q", "HEAD") is None:
        return EMPTY_TREE
    for ref in ("@{upstream}", "origin/HEAD"):
        out = git(root, "merge-base", "HEAD", ref)
        if out:
            return out.strip()
    if git(root, "remote"):
        new = (git(root, "rev-list", "--reverse", "--topo-order", "HEAD", "--not", "--remotes") or "").split()
        if not new:
            return "HEAD"
        parent = git(root, "rev-parse", "-q", "--verify", new[0] + "^")
        return parent.strip() if parent else EMPTY_TREE
    return "HEAD"  # no remote: nothing is "unpushed", so check only what is not committed yet


def changes(root, pushing):
    """Changed paths and added lines: unpushed commits (each one), index, work tree, new files."""
    base = base_ref(root, pushing)
    flags = ["--no-color", "--no-ext-diff", "--no-textconv", "--no-renames", "--unified=0", "--src-prefix=a/", "--dst-prefix=b/"]
    patches = [git(root, "diff", *flags, base), git(root, "diff", "--cached", *flags, base)]
    if base != "HEAD" and git(root, "rev-parse", "--verify", "-q", "HEAD"):
        rng = "HEAD" if base == EMPTY_TREE else f"{base}..HEAD"
        patches.append(git(root, "log", "-p", "--format=", *flags, rng))
    paths, added = set(), {}
    for patch in patches:
        if patch is None:
            raise RuntimeError("git diff failed")
        path, in_hunk = None, False
        for line in patch.split("\n"):
            if line.startswith("diff --git "):
                path, in_hunk = line.rsplit(" b/", 1)[-1], False
                paths.add(path)
            elif line.startswith("@@"):
                in_hunk = True
            elif in_hunk and line.startswith("+") and path:
                added.setdefault(path, set()).add(line[1:])
    for path in (git(root, "ls-files", "--others", "--exclude-standard") or "").split("\n"):
        if not path:
            continue
        paths.add(path)
        f = root / path
        if f.is_file() and f.stat().st_size <= 1_000_000:
            blob = f.read_bytes()
            if b"\0" not in blob:
                added.setdefault(path, set()).update(blob.decode("utf-8", "replace").split("\n"))
    paths.discard(RULES)
    added.pop(RULES, None)
    return paths, added


def trust_file():
    # one fixed place, so a terminal run and a hook run read the same file
    return Path.home() / ".claude" / "rules-that-hold-trust.json"


def command_key(root, data):
    cmds = [r["command"] for r in data["rules"] if r["type"] == "require"]
    return hashlib.sha256(json.dumps([str(root), cmds]).encode()).hexdigest()


def trusted(root, data):
    try:
        return command_key(root, data) in json.loads(trust_file().read_text())
    except (OSError, ValueError):
        return False


def check(root, data, pushing):
    broken, _ = selftest(data)
    if broken:
        return ["a rule fails its own test, so it cannot be relied on: " + b for b in broken]
    paths, added = changes(root, pushing)
    existing = set((git(root, "ls-tree", "-r", "--name-only", base_ref(root, pushing)) or "").split("\n"))
    out = []
    for r in data["rules"]:
        label = f"[{r['id']}] {r['words']}"
        only = r.get("in") or ["*"]
        skip = r.get("except") or []
        if r["type"] == "forbid":
            for p, lines in sorted(added.items()):
                if path_match(p, only) and not path_match(p, skip):
                    bad = [l for l in lines if re.search(r["pattern"], l)]
                    if bad:
                        out.append(f"{label} -> {p}: {len(bad)} added line(s) match")
        elif r["type"] == "protect":
            bad = sorted(p for p in paths if path_match(p, r["paths"]) and not path_match(p, skip)
                         and (not r.get("allow_new") or p in existing))
            if bad:
                out.append(f"{label} -> changed: {', '.join(bad[:5])}")
    needs = [r for r in data["rules"] if r["type"] == "require"]
    if needs and not out:
        if not trusted(root, data):
            return [f"[{needs[0]['id']}] needs to run commands from {RULES}. The owner must approve them once: "
                    f"run `python3 {Path(__file__).resolve()} trust` in your own terminal."]
        for r in needs:
            try:
                p = subprocess.run(r["command"], shell=True, cwd=root, capture_output=True, text=True, errors="replace", timeout=540)
                if p.returncode:
                    tail = "\n".join((p.stdout + p.stderr).strip().split("\n")[-8:])
                    out.append(f"[{r['id']}] {r['words']} -> `{r['command']}` exit {p.returncode}\n{tail}")
            except subprocess.TimeoutExpired:
                out.append(f"[{r['id']}] {r['words']} -> `{r['command']}` timed out")
    return out


def mixed_with_edits(cmd, ship):
    """The check runs BEFORE the command, so a command that changes files and then ships
    would be checked too early. Only git bookkeeping may share a command with a ship step."""
    cmd = re.sub(r"\d?>&\d|[\d&]?>\s*/dev/null", " ", cmd)  # harmless redirects
    try:
        lex = shlex.shlex(cmd.replace("\\\n", " ").replace("\n", " ; "), posix=True, punctuation_chars=True)
        lex.whitespace_split = True
        tokens = list(lex)
    except ValueError:
        return "a command that cannot be parsed"
    segments, cur = [], []
    for t in tokens:
        if t and set(t) <= set(";&|()"):
            segments.append(cur)
            cur = []
        else:
            cur.append(t)
    segments.append(cur)
    segments = [seg for seg in segments if seg]
    last = max((i for i, seg in enumerate(segments) if any(re.search(p, " ".join(seg[:3])) for p in ship)), default=-1)
    safe = re.compile(r"^(cd|echo|true|git( -C \S+)? (add|commit|push|status|diff|log|fetch|branch|remote|rev-parse|show|tag))\b")
    for seg in segments[: last + 1]:
        text = " ".join(seg)
        writes = any(t.startswith(">") for t in seg)
        if writes or not (safe.search(text) or any(re.search(p, text) for p in ship)):
            return text[:60]
    return None


def install_git_hooks(root):
    hooks = git(root, "rev-parse", "--git-path", "hooks")
    if not hooks:
        print("not a git repository")
        return 1
    hooks = root / hooks.strip()
    hooks.mkdir(parents=True, exist_ok=True)
    mine = "# rules-that-hold"
    for name in ("pre-commit", "pre-push"):
        f = hooks / name
        if f.exists() and mine not in f.read_text(errors="replace"):
            print(f"{name}: you already have one, left as it is. Add this line to it: python3 '{hooks / 'rth-gate.py'}' check")
            continue
        f.write_text(f"#!/bin/sh\n{mine}\nexec python3 \"$(dirname \"$0\")/rth-gate.py\" check </dev/null\n")
        f.chmod(0o755)
        print(f"installed {name}")
    shutil.copy(__file__, hooks / "rth-gate.py")
    return 0


def block(message):
    print("BLOCKED by rules-that-hold. " + message, file=sys.stderr)
    return 2


def hook(payload):
    event, tool, inp = payload.get("hook_event_name"), payload.get("tool_name"), payload.get("tool_input") or {}
    cwd = payload.get("cwd") or os.getcwd()
    cmd = inp.get("command", "") if tool == "Bash" else ""
    # follow `cd dir &&` and `git -C dir` so the right repo is checked
    for m in re.finditer(r"(?:^|[;&|]\s*)cd\s+([^\s;&|]+)|\bgit\s+-C\s+([^\s;&|]+)", cmd):
        d = Path(cwd) / os.path.expanduser((m.group(1) or m.group(2)).strip("\"'"))
        if d.is_dir():
            cwd = str(d)
    root, path = find_rules(cwd)
    if not path.exists():
        return 0
    if tool in ("Edit", "Write", "MultiEdit"):
        target = Path(inp.get("file_path", ""))
        if target.name == path.name and target.resolve() == path.resolve():
            return block(f"{RULES} belongs to the owner. Propose the change in chat; the owner edits the file.")
        return 0
    if tool == "Bash":
        if re.search(r"gate\.py[\"']?\s+trust\b", cmd):
            return block("Only the owner may approve commands, from their own terminal.")
        if ("gate-rules" in cmd or "rules-that-hold-trust" in cmd) and re.search(r">|\b(rm|mv|cp|tee|sed|truncate|python3?|node|perl|checkout|restore)\b", cmd):
            return block(f"This command could change {RULES}, which belongs to the owner.")
    try:
        data = load(path)
    except (OSError, ValueError, re.error) as e:
        if event == "SessionStart":
            print(f"rules-that-hold: {RULES} is invalid: {e}")
            return 0
        if tool == "Bash" and any(re.search(p, cmd) for p in SHIP):
            return block(f"{RULES} is invalid: {e}")
        return 0
    if event == "SessionStart":
        lines = [f"Project rules enforced by rules-that-hold ({len(data['rules'])}). Commit, push and publish are blocked while one is broken. Fix the cause; do not work around the check."]
        lines += [f"- [{r['id']}] {r['words']}" for r in data["rules"]]
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": "\n".join(lines)}}))
        return 0
    for r in data["rules"]:
        if r["type"] == "block" and re.search(r["pattern"], cmd):
            return block(f"[{r['id']}] {r['words']}")
    ship = SHIP + data.get("ship", [])
    if not any(re.search(p, cmd) for p in ship):
        return 0
    if re.search(r"\bgit\b[^;&|\n]*?\s(commit|push)\b[^;&|\n\"']*\s--no-verify\b", cmd):
        return block("--no-verify skips the project's checks.")
    early = mixed_with_edits(cmd, ship)
    if early:
        return block(f"Run the commit, push or publish on its own. This command also runs `{early}` first, "
                     "so the rules would be checked before that change exists.")
    try:
        problems = check(root, data, pushing=not re.search(r"\bgit\b[^;&|\n]*?\scommit\b", cmd))
    except Exception as e:  # fail closed: an unchecked ship is the thing we prevent
        return block(f"Could not check this repo: {e}")
    return block("\n" + "\n".join(problems)) if problems else 0


def main(argv):
    if argv[:1] == ["hook"]:
        return hook(json.loads(sys.stdin.read() or "{}"))
    root, path = find_rules(os.getcwd())
    if argv[:1] == ["install-git-hooks"]:
        return install_git_hooks(root)
    if argv[:1] not in (["selftest"], ["check"], ["trust"]):
        print(__doc__)
        return 1
    try:
        data = load(path)
    except (OSError, ValueError, re.error) as e:
        print(f"{RULES}: {e}")
        return 1
    if argv[0] == "selftest":
        broken, unproven = selftest(data)
        for b in broken:
            print("BROKEN  ", b)
        for u in unproven:
            print("UNPROVEN", u, "(no bad example)")
        print(f"{len(data['rules'])} rules, {len(broken)} broken, {len(unproven)} unproven")
        return 1 if broken else 0
    if argv[0] == "trust":
        cmds = [r["command"] for r in data["rules"] if r["type"] == "require"]
        print("These commands will run before every commit, push or publish:\n  " + "\n  ".join(cmds))
        if not sys.stdin.isatty() or input("Type yes to approve: ").strip() != "yes":
            print("not approved")
            return 1
        f = trust_file()
        f.parent.mkdir(parents=True, exist_ok=True)
        keys = json.loads(f.read_text()) if f.exists() else []
        f.write_text(json.dumps(sorted(set(keys + [command_key(root, data)]))))
        print("approved")
        return 0
    problems = check(root, data, pushing=True)
    print("\n".join(problems) or "all rules hold")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
