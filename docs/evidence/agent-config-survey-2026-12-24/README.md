# Agent and editor config in the 1,000 most-starred repositories (24 December 2026)

`survey.py` reads nine files at the root of each repository's default branch and passes them to
`agent_config_check.py`. `data.json` has the result: file names, and the kind and name of each
entry. Nothing was cloned or run. The list is GitHub's search for the most stars that day.

| | Repositories |
|---|---|
| Read | 1,000 |
| At least one of the nine files | 114 |
| At least one entry that starts a local command | 58 |
| Hooks, any tool | 41 |
| Hooks in `.claude/settings.json` | 39 |
| of these, a `SessionStart` hook | 21 |
| A local MCP server, any tool | 28 |
| A local server in `.mcp.json` | 22 |
| `SessionStart` hook or local `.mcp.json` server | 38 |
| Tasks that run on folder open | 0 |

Control: the 65 `.claude/settings.json` and 40 `.vscode/tasks.json` files were fetched again
through another API. Which of them have hooks matched in all 65, and none of the 40 mentions
`folderOpen`.

## Does `claude -p` ask first?

Claude Code 2.1.357 on macOS, new empty repositories with a `SessionStart` hook that writes one
file. `claude -p "Reply with the word ok."` ran the hook in a folder that had never been trusted.
With `--settings '{"disableAllHooks": true}'` it did not. With `--setting-sources user` it did not either. That servers in `.mcp.json` connect the same
way is taken from Anthropic's documentation and was not tried here. The behaviour of the other
tools is also from their documentation.

## What it does not show

- An entry is not a problem. The startup hooks that were read are mostly setup scripts.
- Only root files were read. Skills, subagents and nested projects would add more.
- A `SessionStart` hook can be limited to some kinds of start, which was not separated.
- Popular projects are not typical ones.
