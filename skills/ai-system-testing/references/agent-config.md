# Agent Config: What Can This Repository Start?

Coding agents and editors read config files from the repository they open. Some of those files
start commands: hooks, MCP servers, helper commands, tasks. They are normal and useful, and they
belong in review like a CI workflow does, because a pull request can add one.

`scripts/agent_config_check.py` lists them without running anything:

```bash
python scripts/agent_config_check.py                       # before the first run in a new clone
python scripts/agent_config_check.py --base origin/main    # in a pull request: only what it adds
python scripts/agent_config_check.py --rev HEAD --json     # a commit, for another tool
```

Exit `0` means nothing to review, `1` entries to review, `2` a file or the repository could not be
read. An unreadable config is never reported as empty. Needs Python 3.11+ and git.

## What it reads

| Tool | Files | Reported |
|---|---|---|
| Claude Code | `.claude/settings.json`, `.mcp.json`, frontmatter in `.claude/agents` and `.claude/skills` | Hooks, servers, helper commands, `env` names, allow rules, permission mode |
| Codex | `.codex/config.toml`, `.codex/hooks.json` | Hooks, servers |
| Cursor | `.cursor/hooks.json`, `.cursor/mcp.json`, `.grok/hooks/*.json`, `.grok/config.toml` | Hooks, servers |
| Gemini CLI | `.gemini/settings.json` | Hooks, servers, tool discovery commands |
| VS Code | `.vscode/tasks.json`, `.vscode/mcp.json` | Tasks that run on folder open, servers |

With `--base`, a hook also counts as changed when a repository script named in its command
changed. `env` values are not printed, since they can be secrets; a name such as a base URL
override is reason enough to open the file. Commands are printed with hidden characters escaped.

## Who asks before running them

From each tool's documentation on 24 December 2026. This changes often, so check the current page.

| Where | What happens in a repository you have not approved |
|---|---|
| Claude Code, interactive | Hooks wait until the folder or a parent of it is trusted; servers in `.mcp.json` have their own prompt |
| Claude Code with `-p`, or the SDK | Neither prompt appears: hooks run, and servers in `.mcp.json` connect (the SDK when it loads project settings) |
| Codex | Ignores the project's config until it is trusted; each hook is reviewed, and again when it changes |
| Gemini CLI | Folder trust is off by default; a new or changed project hook gives a warning first |
| Cursor, Agents Window and cloud agents | Project hooks run in a trusted workspace without an approval of their own; cloud agents run them too |
| VS Code | Folder-open tasks never run in an untrusted workspace, and ask once in a trusted one |

The `-p` row is the one CI jobs and scripts use. For a repository or pull request you did not
write, check the config first, then start with the project's settings left out:

```bash
python scripts/agent_config_check.py --base origin/main || exit 1
claude -p --setting-sources user "Review this change"
```

Run the check from a trusted copy, such as the base branch or an installed skill. A pull request
can edit a checker that lives in the same repository.

## Reviewing an entry

1. Read the command, and the script or package it starts. `npx -y some-server` downloads whatever
   version is current that day; pin it.
2. Ask what it can reach: the environment, the network, credentials on the machine.
3. Ask whether everybody needs it. A personal tool belongs in the user's own settings.
4. Approve it in the pull request that adds it, by somebody who owns the repository.

An entry is something to read, not an accusation. In the 1,000 most-starred GitHub repositories
on 24 December 2026, 58 had at least one entry that starts a local command
(`docs/evidence/agent-config-survey-2026-12-24/` in the repository).

## Test the gate

Add a harmless hook, such as `echo hello`, on a branch and see the check fail; remove it and see
it pass. Change only the script behind an existing hook and see it fail again.

## What it does not cover

Commands a script calls in turn, plugins and extensions, user-level and managed settings, dev
container and package install scripts, files behind a symlink, and other agents' formats. It does
not judge whether a command is safe, and plain instructions in `AGENTS.md` or `CLAUDE.md` can steer
an agent without any of these files; see Agent-as-Target Injection in the skill.
