"""The Claude Code mod, checked by the installed Claude Code itself."""
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
MINIMUM = (2, 1, 287)


def claude_version():
    if not shutil.which("claude"):
        return None
    found = re.match(r"(\d+)\.(\d+)\.(\d+)", subprocess.run(
        ["claude", "--version"], text=True, capture_output=True).stdout)
    return tuple(map(int, found.groups())) if found else None


@unittest.skipUnless((claude_version() or (0,)) >= MINIMUM, "needs Claude Code 2.1.287 or later on PATH")
class ClaudeModTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.mod = Path(temporary.name) / "mod"
        shutil.copytree(REPO_ROOT / "adapters/claude-code/mod", self.mod)
        shutil.copy(REPO_ROOT / "tests/fixtures/claude_mod_test.ts.txt", self.mod / "register.test.ts")

    def claude(self, command):
        result = subprocess.run(["claude", "plugin", command, str(self.mod)], text=True, capture_output=True,
                                timeout=300)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_validates(self):
        self.claude("validate")

    def test_behaviour(self):
        self.claude("test")


if __name__ == "__main__":
    unittest.main()
