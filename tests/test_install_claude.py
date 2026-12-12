"""Claude Code standalone install into a scratch project."""
import json
import os
import shlex
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]


class InstallClaudeTest(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.target = Path(self.tempdir.name).resolve() / "my project"
        self.claude = self.target / ".claude"
        self.claude.mkdir(parents=True)

    def tearDown(self):
        self.tempdir.cleanup()

    def install(self, *args):
        return subprocess.run(["bash", str(REPO_ROOT / "scripts/install-local.sh"), "--harness", "claudecode",
                               str(self.target), *args], text=True, capture_output=True)

    def settings(self):
        return json.loads((self.claude / "settings.local.json").read_text())

    def run_hook(self, event, **fields):
        command = self.settings()["hooks"][event][-1]["hooks"][0]["command"]
        stdin = json.dumps({"hook_event_name": event, "session_id": "s1", "cwd": str(self.target), **fields})
        return subprocess.run(shlex.split(command), input=stdin, text=True, capture_output=True)

    def test_installed_hooks_run(self):
        result = self.install()
        self.assertEqual(result.returncode, 0, result.stderr)
        start = self.run_hook("SessionStart")
        self.assertEqual(start.returncode, 0, start.stderr)
        self.assertIn("additionalContext", start.stdout)
        write = self.run_hook("PreToolUse", tool_name="Write",
                              tool_input={"file_path": str(self.target / "a.txt"), "content": "x"})
        self.assertEqual(write.returncode, 0, write.stdout)

    def test_skills_are_rendered_for_claude(self):
        self.assertEqual(self.install().returncode, 0)
        skill = (self.claude / "skills/session-chronicle/SKILL.md").read_text()
        self.assertIn("name: session-chronicle\n", skill)
        self.assertIn("disable-model-invocation: true\n", skill)
        self.assertNotIn("{{path:", skill)
        self.assertTrue((self.claude / "skills/session-chronicle/scripts/slugify.py").is_file())

    def test_mod_is_installed_and_named_in_the_skill(self):
        self.assertEqual(self.install().returncode, 0)
        mod = self.claude / "skills/session-chronicle-tools"
        self.assertEqual(json.loads((mod / ".claude-plugin/plugin.json").read_text())["name"], mod.name)
        self.assertEqual(json.loads((mod / "hooks/hooks.json").read_text()), {"modules": ["./register.ts"]})
        # The mod reaches the core through this relative path.
        self.assertTrue((mod / "../../hooks/session-chronicle/core/chronicle.py").resolve().is_file())
        skill = (self.claude / "skills/session-chronicle/SKILL.md").read_text()
        self.assertIn("mcp__session-chronicle-tools__memory_session_context", skill)

    def test_keeps_existing_settings_and_registers_once(self):
        other = {"hooks": [{"type": "command", "command": "echo mine"}]}
        (self.claude / "settings.local.json").write_text(json.dumps({"model": "x", "hooks": {"Stop": [other]}}))
        self.assertEqual(self.install().returncode, 0)
        first = self.settings()
        self.assertEqual(self.install().returncode, 0)
        self.assertEqual(self.settings(), first)
        self.assertEqual(first["model"], "x")
        self.assertEqual(first["hooks"]["Stop"][0], other)
        self.assertEqual(len(first["hooks"]["Stop"]), 2)

    def test_local_edits_need_force(self):
        self.assertEqual(self.install().returncode, 0)
        skill = self.claude / "skills/session-chronicle/SKILL.md"
        skill.write_text("mine\n")
        self.assertIn("local modification", self.install().stderr)
        self.assertEqual(skill.read_text(), "mine\n")
        self.assertEqual(self.install("--force").returncode, 0)

    def test_uat_owned_and_malformed_files_block(self):
        (self.claude / "settings.local.json").write_text("not json")
        self.assertNotEqual(self.install().returncode, 0)
        self.assertFalse((self.claude / "hooks").exists())
        (self.claude / "settings.local.json").unlink()
        state = self.target / ".agents-toolkit/state.json"
        state.parent.mkdir()
        state.write_text(json.dumps({"files": {".claude/skills/session-chronicle/SKILL.md": "0"}}))
        self.assertIn("UAT owns", self.install("--force").stderr)
        self.assertFalse((self.claude / "hooks").exists())


if __name__ == "__main__":
    unittest.main()
