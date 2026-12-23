#!/usr/bin/env python3
"""Which agent and editor config files do the most-starred GitHub repositories carry?

    python3 -I survey.py path/to/agent_config_check.py > data.json

Reads nine files at the root of each repository's default branch through an authenticated
gh, and passes them to the checker's inventory(). Nothing is cloned and no command is run.
"""
from concurrent.futures import ThreadPoolExecutor
import importlib.util
import json
import subprocess
import sys
import time

FILES = [".claude/settings.json", ".mcp.json", ".cursor/hooks.json", ".cursor/mcp.json", ".codex/config.toml",
         ".codex/hooks.json", ".gemini/settings.json", ".vscode/tasks.json", ".vscode/mcp.json"]
spec = importlib.util.spec_from_file_location("agent_config_check", sys.argv[1])
check = importlib.util.module_from_spec(spec)
spec.loader.exec_module(check)


def graphql(query):
    done = subprocess.run(["gh", "api", "graphql", "-f", f"query={query}"], capture_output=True, text=True)
    try:
        return json.loads(done.stdout).get("data") or {}
    except ValueError:
        return {}


def page(number):
    out = subprocess.run(["gh", "api", f"search/repositories?q=stars:>1000&sort=stars&order=desc&per_page=100&page={number}",
                          "--jq", ".items[].full_name"], capture_output=True, text=True, check=True)
    return out.stdout.split()


def read(names):
    blobs = " ".join(f'f{i}: object(expression: {json.dumps("HEAD:" + path)}) {{ ... on Blob {{ text isTruncated }} }}'
                     for i, path in enumerate(FILES))
    query = "{" + " ".join(f"r{i}: repository(owner: {json.dumps(n.split('/')[0])}, name: {json.dumps(n.split('/')[1])}) {{ {blobs} }}"
                           for i, n in enumerate(names)) + "}"
    data, rows = graphql(query), []
    if not data and len(names) > 1:  # One slow repository fails the whole request, so ask in halves.
        middle = len(names) // 2
        return read(names[:middle]) + read(names[middle:])
    for i, name in enumerate(names):
        repo = data.get(f"r{i}")
        if repo is None:
            rows.append({"repo": name, "read": False})
            continue
        found = {path: repo[f"f{j}"] for j, path in enumerate(FILES) if (repo.get(f"f{j}") or {}).get("text") is not None}
        entries, errors = check.inventory({path: blob["text"].encode() for path, blob in found.items()})
        rows.append({
            "repo": name, "read": True, "files": sorted(found), "unreadable": [e.split(":")[0] for e in errors],
            # Remote servers get a connection, not a local process, so they are kept apart.
            "entries": [{"path": e["path"], "kind": "remote mcp server" if e["kind"] == "mcp server"
                         and e["command"].startswith(("http:", "https:")) else e["kind"], "name": e["name"]} for e in entries],
        })
    return rows


with ThreadPoolExecutor(6) as pool:
    names = list(dict.fromkeys(name for names in pool.map(page, range(1, 11)) for name in names))
    rows = [row for rows in pool.map(read, [names[i:i + 25] for i in range(0, len(names), 25)]) for row in rows]
print(json.dumps({"fetched": time.strftime("%Y-%m-%dT%H:%MZ", time.gmtime()), "files": FILES, "repositories": rows}, indent=1))
