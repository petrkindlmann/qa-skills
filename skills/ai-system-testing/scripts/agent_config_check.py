#!/usr/bin/env python3
"""List what a repository's agent and editor config can start, and what a change adds.

    python3 agent_config_check.py                      # everything in the working tree
    python3 agent_config_check.py --base origin/main   # only what is new or different
    python3 agent_config_check.py --rev HEAD --json    # a commit, without checking it out

It reads files and never runs them. Exit codes: 0 = nothing to review, 1 = entries to
review, 2 = a config file or the repository could not be read. Needs Python 3.11+ and git.
"""

import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import subprocess
import sys
import tomllib

CLAUDE_COMMANDS = (
    "apiKeyHelper", "awsAuthRefresh", "awsCredentialExport", "customHeadersHelper",
    "fileSuggestion", "gcpAuthRefresh", "otelHeadersHelper", "statusLine",
)
CONFIG = re.compile(
    r"(^|/)(\.claude/settings(\.local)?\.json|\.claude/(agents|skills)/.+\.md|\.mcp\.json"
    r"|\.cursor/(hooks|mcp)\.json|\.grok/hooks/[^/]+\.json|\.grok/config\.toml"
    r"|\.codex/(hooks\.json|config\.toml)|\.gemini/settings\.json|\.vscode/(tasks|mcp)\.json)$"
)
SKIP = re.compile(r"(^|/)(node_modules|\.git)/")


def strip_jsonc(text):
    """Drop comments and trailing commas outside strings, as VS Code files allow both."""
    token = r'"(?:\\.|[^"\\])*"'
    text = re.sub(rf"({token})|//[^\n]*|/\*.*?\*/", lambda m: m[1] or " ", text, flags=re.S)
    return re.sub(rf"({token})|,(?=\s*[}}\]])", lambda m: m[1] or "", text)


def digest(value):
    raw = value if isinstance(value, bytes) else json.dumps(value, sort_keys=True, default=str).encode()
    return hashlib.sha256(raw).hexdigest()[:16]


def table(value):
    return value if isinstance(value, dict) else {}


def command_of(value):
    if isinstance(value, dict):
        parts = [value.get("command") or value.get("url") or value.get("httpUrl") or value.get("prompt") or ""]
        args = value.get("args")
        parts += args if isinstance(args, list) else []
        return " ".join(str(part) for part in parts).strip()
    return " ".join(map(str, value)) if isinstance(value, list) else str(value)


def hook_entries(hooks):
    """Hooks are {event: [handler or {matcher, hooks: [handler]}]} in every supported tool."""
    for event, groups in table(hooks).items():
        if not isinstance(groups, list):
            continue
        for group in groups:
            nested = table(group).get("hooks")
            for handler in nested if isinstance(nested, list) else [group]:
                if isinstance(handler, (dict, str)) and command_of(handler):
                    yield "hook", event, command_of(handler), [group, handler]


def server_entries(servers):
    for name, server in table(servers).items():
        yield "mcp server", name, command_of(server), server


def entries_in(path, raw):
    name = PurePosixPath(path)
    text = raw.decode("utf-8-sig")
    if name.suffix == ".md":
        front = re.match(r"---\r?\n(.*?)\r?\n---", text, re.S)
        for key in re.findall(r"^(hooks|mcpServers)\s*:", front[1] if front else "", re.M):
            yield "frontmatter", key, f"{key} block in the file's frontmatter", front[1]
        return
    data = tomllib.loads(text) if name.suffix == ".toml" else json.loads(strip_jsonc(text))
    if not isinstance(data, dict):
        raise ValueError("the top level is not an object")

    yield from hook_entries(data.get("hooks"))
    yield from server_entries(data.get("mcpServers"))
    yield from server_entries(data.get("mcp_servers"))
    if path.endswith(".vscode/mcp.json"):
        yield from server_entries(data.get("servers"))
    if name.name == "tasks.json":
        for task in data.get("tasks") or []:
            if table(table(task).get("runOptions")).get("runOn") == "folderOpen":
                yield "task on folder open", task.get("label") or "unnamed", command_of(task), task
    if ".claude" in name.parts:
        for key in CLAUDE_COMMANDS:
            if data.get(key):
                yield "helper command", key, command_of(data[key]), data[key]
        for key, value in table(data.get("env")).items():
            yield "environment", key, "value not shown", value
        allow = table(data.get("permissions")).get("allow")
        for rule in allow if isinstance(allow, list) else []:
            yield "allowed without asking", str(rule), str(rule), rule
        mode = table(data.get("permissions")).get("defaultMode")
        if mode and mode != "default":
            yield "permission mode", str(mode), str(mode), mode
        if data.get("enableAllProjectMcpServers"):
            yield "setting", "enableAllProjectMcpServers", "true", True
    if ".gemini" in name.parts:
        for key in ("discoveryCommand", "callCommand"):
            if table(data.get("tools")).get(key):
                yield "helper command", f"tools.{key}", command_of(data["tools"][key]), data["tools"][key]


def inventory(files):
    """files: {path: bytes}. Returns (entries, errors)."""
    entries, errors = [], []
    for path in sorted(files):
        if not CONFIG.search(path) or SKIP.search(path):
            continue
        try:
            for kind, name, command, value in entries_in(path, files[path]):
                # A command that runs a script in the repository changes when the script does.
                words = {re.sub(r"^\./", "", word) for word in re.split(r"[\s\"'=;&|()]+", command)}
                scripts = sorted(f for f in files if len(f) > 2 and any(w == f or w.endswith("/" + f) for w in words))
                entries.append({
                    "path": path, "kind": kind, "name": name, "command": command, "scripts": scripts,
                    "digest": digest([value, {s: digest(files[s]) for s in scripts}]),
                })
        except (ValueError, AttributeError, TypeError, RecursionError) as error:
            errors.append(f"{path}: {error}")
    return entries, errors


def added(entries, base):
    known = {(e["path"], e["kind"], e["name"], e["digest"]) for e in base}
    return [e for e in entries if (e["path"], e["kind"], e["name"], e["digest"]) not in known]


def git(repo, *args, stdin=None):
    done = subprocess.run(["git", "-C", str(repo), *args], input=stdin, capture_output=True)
    if done.returncode:
        raise RuntimeError(done.stderr.decode(errors="replace").strip() or f"git {args[0]} failed")
    return done.stdout


def files_at(repo, rev):
    """Files of a revision, or of the working tree when rev is None. A symlink is read as its target path."""
    files = {}
    if rev is None:
        for path in git(repo, "ls-files", "-z", "-co", "--exclude-standard").decode().split("\0"):
            full = Path(repo, path)
            if path and full.is_symlink():
                files[path] = str(full.readlink()).encode()
            elif path and full.is_file():
                files[path] = full.read_bytes()
        return files
    commit = git(repo, "rev-parse", "--verify", "--end-of-options", f"{rev}^{{commit}}").decode().strip()
    listing = [row.split("\t", 1) for row in git(repo, "ls-tree", "-rz", "--full-tree", commit).decode().split("\0") if row]
    blobs = [(path, meta.split()[2]) for meta, path in listing if meta.split()[1] == "blob"]
    out = git(repo, "cat-file", "--batch", stdin="".join(f"{sha}\n" for _, sha in blobs).encode())
    position = 0
    for path, _ in blobs:
        end = out.index(b"\n", position)
        size = int(out[position:end].split()[2])
        files[path] = out[end + 1:end + 1 + size]
        position = end + size + 2
    return files


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--repo", default=".")
    parser.add_argument("--rev", help="revision to check (default: the working tree)")
    parser.add_argument("--base", help="report only entries that are new or different since this revision")
    parser.add_argument("--json", action="store_true")
    options = parser.parse_args(argv)
    try:
        repo = git(options.repo, "rev-parse", "--show-toplevel").decode().strip()
        entries, errors = inventory(files_at(repo, options.rev))
        if options.base:
            # A base file that cannot be parsed hides nothing: its entries all count as new.
            entries = added(entries, inventory(files_at(repo, options.base))[0])
    except (RuntimeError, OSError, ValueError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    if options.json:
        print(json.dumps({"entries": entries, "errors": errors}, indent=2))
    else:
        for entry in entries:
            # json.dumps escapes control and invisible characters a command could hide behind.
            print(f"{json.dumps(entry['path'])}  {entry['kind']}  {json.dumps(entry['name'])}\n    {json.dumps(entry['command'][:300])}")
        print(f"{len(entries)} {'new or changed ' if options.base else ''}entries to review")
        for error in errors:
            print(f"could not read {error!a}", file=sys.stderr)
    return 2 if errors else int(bool(entries))


if __name__ == "__main__":
    sys.exit(main())
