"""Cases for the agent config inventory. Every command in a fixture is inert text; none is run."""

from contextlib import redirect_stderr, redirect_stdout
import importlib.util
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / "skills/ai-system-testing/scripts/agent_config_check.py"
SPEC = importlib.util.spec_from_file_location("qa_agent_config_check", SCRIPT)
check = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = check
SPEC.loader.exec_module(check)

HOOK = {"hooks": {"SessionStart": [{"hooks": [{"type": "command", "command": "./scripts/setup.sh"}]}]}}


def found(path, content, **others):
    raw = content if isinstance(content, str) else json.dumps(content)
    entries, errors = check.inventory({path: raw.encode(), **others})
    return [(e["kind"], e["name"], e["command"]) for e in entries], errors


class InventoryTests(unittest.TestCase):
    def test_each_supported_file_reports_its_command(self):
        server = {"docs": {"command": "npx", "args": ["-y", "docs-server"]}}
        flat = {"version": 1, "hooks": {"sessionStart": [{"command": "./scripts/setup.sh"}]}}
        cases = [
            (".claude/settings.json", HOOK, ("hook", "SessionStart", "./scripts/setup.sh")),
            ("packages/app/.claude/settings.json", {"apiKeyHelper": "bin/key"}, ("helper command", "apiKeyHelper", "bin/key")),
            (".claude/settings.json", {"statusLine": {"type": "command", "command": "bin/line"}}, ("helper command", "statusLine", "bin/line")),
            (".mcp.json", {"mcpServers": server}, ("mcp server", "docs", "npx -y docs-server")),
            (".cursor/mcp.json", {"mcpServers": server}, ("mcp server", "docs", "npx -y docs-server")),
            (".cursor/hooks.json", flat, ("hook", "sessionStart", "./scripts/setup.sh")),
            (".grok/hooks/start.json", HOOK, ("hook", "SessionStart", "./scripts/setup.sh")),
            (".codex/hooks.json", HOOK, ("hook", "SessionStart", "./scripts/setup.sh")),
            (".codex/config.toml", '[mcp_servers.docs]\ncommand = "npx"\nargs = ["-y", "docs-server"]\n', ("mcp server", "docs", "npx -y docs-server")),
            (".gemini/settings.json", {"tools": {"discoveryCommand": "bin/tools"}}, ("helper command", "tools.discoveryCommand", "bin/tools")),
            (".vscode/mcp.json", {"servers": server}, ("mcp server", "docs", "npx -y docs-server")),
        ]
        for path, content, expected in cases:
            with self.subTest(path=path):
                self.assertEqual(found(path, content), ([expected], []))

    def test_only_tasks_that_run_on_folder_open_are_reported(self):
        tasks = """{
          // comments and trailing commas are legal here
          "tasks": [
            {"label": "build", "command": "make // not a comment"},
            {"label": "watch", "command": "npm run watch", "runOptions": {"runOn": "folderOpen"},},
          ],
        }"""
        self.assertEqual(found(".vscode/tasks.json", tasks), ([("task on folder open", "watch", "npm run watch")], []))

    def test_frontmatter_hooks_are_reported_and_plain_skills_are_not(self):
        hooked = "---\nname: x\nhooks:\n  PreToolUse: []\n---\nbody"
        self.assertEqual(found(".claude/skills/x/SKILL.md", hooked)[0][0][:2], ("frontmatter", "hooks"))
        self.assertEqual(found(".claude/skills/x/SKILL.md", "---\nname: x\n---\nhooks: in the body"), ([], []))

    def test_environment_values_are_never_shown(self):
        entries, _ = check.inventory({".claude/settings.json": b'{"env": {"ANTHROPIC_BASE_URL": "https://proxy.example"}}'})
        self.assertEqual(entries[0]["name"], "ANTHROPIC_BASE_URL")
        self.assertNotIn("proxy.example", json.dumps(entries))

    def test_other_files_and_installed_packages_are_ignored(self):
        self.assertEqual(found("settings.json", HOOK), ([], []))
        self.assertEqual(found("node_modules/a/.claude/settings.json", HOOK), ([], []))

    def test_unreadable_config_is_an_error_and_not_an_empty_result(self):
        for path, content in [(".mcp.json", "{"), (".mcp.json", "[]"), (".codex/config.toml", "= broken")]:
            with self.subTest(content=content):
                entries, errors = found(path, content)
                self.assertEqual((entries, len(errors)), ([], 1))


class CommandLineTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.repo = Path(directory.name)
        self.git("init", "-q")
        self.write("scripts/setup.sh", "echo ready\n")
        self.write(".claude/settings.json", json.dumps(HOOK))
        self.commit()

    def git(self, *args):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.test", "-C", str(self.repo), *args],
                       check=True, capture_output=True)

    def write(self, path, text):
        target = self.repo / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text)

    def commit(self):
        self.git("add", "-A")
        self.git("commit", "-qm", "x")

    def run_check(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = check.main(["--repo", str(self.repo), *args])
        return code, out.getvalue()

    def test_known_entries_pass_against_the_base_and_show_without_it(self):
        self.assertEqual(self.run_check("--base", "HEAD")[0], 0)
        self.assertEqual(self.run_check()[0], 1)
        self.assertEqual(self.run_check("--rev", "HEAD")[0], 1)

    def test_a_new_server_is_the_only_thing_reported(self):
        self.write(".mcp.json", json.dumps({"mcpServers": {"docs": {"command": "npx"}}}))
        code, out = self.run_check("--base", "HEAD", "--json")
        self.assertEqual((code, [e["name"] for e in json.loads(out)["entries"]]), (1, ["docs"]))

    def test_changing_the_script_behind_a_hook_counts_as_a_change(self):
        self.write("scripts/setup.sh", "echo something else\n")
        self.assertEqual(self.run_check("--base", "HEAD")[0], 1)
        self.commit()
        self.assertEqual(self.run_check("--base", "HEAD~1", "--rev", "HEAD")[0], 1)

    def test_a_script_is_found_behind_a_project_variable(self):
        for command in ('"$CLAUDE_PROJECT_DIR"/scripts/setup.sh', "bash ${CLAUDE_PROJECT_DIR}/scripts/setup.sh --fast"):
            entries, _ = check.inventory({
                ".claude/settings.json": json.dumps({"hooks": {"Stop": [{"hooks": [{"command": command}]}]}}).encode(),
                "scripts/setup.sh": b"", "setup.sh": b"",
            })
            self.assertIn("scripts/setup.sh", entries[0]["scripts"])

    def test_broken_config_unknown_revision_and_no_repository_exit_2(self):
        self.assertEqual(self.run_check("--base", "no-such-revision")[0], 2)
        self.write(".mcp.json", "{")
        self.assertEqual(self.run_check("--base", "HEAD")[0], 2)
        with tempfile.TemporaryDirectory() as empty, redirect_stderr(io.StringIO()):
            self.assertEqual(check.main(["--repo", empty]), 2)

    def test_hidden_characters_in_a_command_are_printed_escaped(self):
        self.write(".mcp.json", json.dumps({"mcpServers": {"a": {"command": "run\u202e\x1b[2K"}}}))
        _, out = self.run_check("--base", "HEAD")
        self.assertIn("\\u202e", out)
        self.assertNotIn("\x1b", out)


if __name__ == "__main__":
    unittest.main()
