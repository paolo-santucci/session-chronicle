"""Host-to-container installer coverage, with a local stand-in for podman."""
import base64
import hashlib
import importlib.util
import io
import os
import re
import shutil
import subprocess
import tarfile
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
FAKE_PODMAN = """#!/usr/bin/env bash
if [ "$1" = container ]; then
  [ "$2" = exists ] && { [ "$3" != missing ]; exit; }
  echo true; exit 0
fi
shift
while :; do case "$1" in --interactive|--tty) shift ;; --user|--env) shift 2 ;; *) break ;; esac; done
shift
HOME="$CONTAINER_HOME" PATH="$CONTAINER_PATH" TMPDIR="$CONTAINER_TMP" exec "$@"
"""
FAKE_BUN = "#!/usr/bin/env bash\n[ \"$1\" = install ]\n"


def script(path: Path, content: str) -> None:
    path.write_text(content)
    path.chmod(0o755)


class PodmanInstallTest(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.root = Path(self.tempdir.name)
        for name in ("host", "container", "home", "tmp", "target"):
            (self.root / name).mkdir()
        self.target = self.root / "target"
        script(self.root / "host/podman", FAKE_PODMAN)
        # Only the tools a minimal container has, so no real bun or npm leaks in.
        tools = ("bash", "sh", "tar", "python3", "dirname", "mktemp", "mkdir", "ln", "rm", "tail",
                 "cp", "mv", "find", "grep", "basename", "cat", "chmod", "env")
        for tool in tools:
            (self.root / "container" / tool).symlink_to(shutil.which(tool))
        self.env = {
            **os.environ,
            "PATH": f"{self.root / 'host'}:{os.environ['PATH']}",
            "CONTAINER_PATH": str(self.root / "container"),
            "CONTAINER_HOME": str(self.root / "home"),
            "CONTAINER_TMP": str(self.root / "tmp"),
        }

    def tearDown(self):
        self.tempdir.cleanup()

    def install(self, *args):
        return subprocess.run(["bash", str(REPO_ROOT / "scripts/install-local.sh"), *args],
                              env=self.env, text=True, capture_output=True)

    def login_path(self):
        """Keep login shells on the container's PATH despite the host's /etc/profile."""
        (self.root / "home/.profile").write_text(f"PATH='{self.root / 'container'}'\n")

    def assert_installed(self, result):
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((self.target / ".opencode/plugins/session-chronicle.ts").is_file())
        self.assertTrue((self.target / ".opencode/session-chronicle/index.ts").is_file())
        self.assertEqual(list((self.root / "tmp").glob("chronicle-run.*")), [])

    def test_installs_with_the_container_bun(self):
        self.login_path()
        script(self.root / "container/bun", FAKE_BUN)
        self.assert_installed(self.install("--container", "dev", str(self.target)))

    def test_downloads_bun_when_the_container_has_none(self):
        self.login_path()
        python = self.root / "container/python3"
        real = python.resolve()
        python.unlink()
        script(python, "#!/usr/bin/env bash\n"
               "case \"$2\" in */fetch-bun.py) printf '#!/usr/bin/env bash\\n[ \"$1\" = install ]\\n' > \"$3\"; "
               f"chmod +x \"$3\"; echo fetched >&2; exit 0;; esac\nexec {real} \"$@\"\n")
        result = self.install("--container=dev", str(self.target))
        self.assert_installed(result)
        self.assertIn("fetched", result.stderr)

    def test_claude_code_install_needs_no_bun(self):
        self.login_path()
        result = self.install("--container", "dev", "--harness", "claudecode", str(self.target))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("bun", result.stderr)
        self.assertTrue((self.target / ".claude/settings.local.json").is_file())
        self.assertFalse((self.target / ".opencode").exists())

    def test_takes_the_checkout_from_a_source_container(self):
        self.login_path()
        script(self.root / "container/bun", FAKE_BUN)
        self.assert_installed(self.install("--container", "dev", "--source", f"other:{REPO_ROOT}", str(self.target)))

    def test_failed_download_leaves_nothing_behind(self):
        self.login_path()
        self.env["CHRONICLE_NPM_REGISTRY"] = f"file://{self.root}/no-registry"
        result = self.install("--container", "dev", str(self.target))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("could not fetch bun", result.stderr)
        self.assertEqual(list((self.root / "tmp").glob("chronicle-run.*")), [])
        self.assertEqual(list(self.target.iterdir()), [])

    def test_download_is_extracted_only_when_its_hash_matches(self):
        spec = importlib.util.spec_from_file_location("fetch_bun", REPO_ROOT / "scripts/fetch-bun.py")
        fetch = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(fetch)
        buffer = io.BytesIO()
        with tarfile.open(fileobj=buffer, mode="w:gz") as package:
            entry = tarfile.TarInfo("package/bin/bun")
            entry.size = 3
            package.addfile(entry, io.BytesIO(b"bun"))
        archive = buffer.getvalue()
        destination = self.root / "bun"
        with self.assertRaises(ValueError):
            fetch.extract(archive, "wrong", destination)
        self.assertFalse(destination.exists())
        fetch.extract(archive, base64.b64encode(hashlib.sha512(archive).digest()).decode(), destination)
        self.assertEqual(destination.read_bytes(), b"bun")
        self.assertEqual(fetch.select("arm64", True)[0], "bun-linux-aarch64-musl")

    def test_completes_running_container_names(self):
        script(self.root / "host/podman", "#!/bin/sh\nprintf 'wordlegger-dev\\nansel-dev\\n'\n")

        def complete(*words):
            harness = ('source "$1"; shift; compopt() { :; }; COMP_WORDS=("$@"); COMP_CWORD=$(($# - 1)); '
                       '_session_chronicle_install; printf "%s " "${COMPREPLY[@]}"')
            return subprocess.run(["bash", "-c", harness, "bash", str(REPO_ROOT / "scripts/podman-completion.bash"), *words],
                                  env=self.env, text=True, capture_output=True, check=True).stdout.split()

        self.assertEqual(complete("scripts/install-local.sh", "--container", "wo"), ["wordlegger-dev"])
        self.assertEqual(complete("scripts/install-local.sh", "--container", "="), ["wordlegger-dev", "ansel-dev"])
        self.assertEqual(complete("scripts/podman-install.sh", "--force", "an"), ["ansel-dev"])
        self.assertEqual(complete("scripts/podman-install.sh", "--source", "an"), ["ansel-dev:"])
        self.assertEqual(complete("scripts/podman-install.sh", "ansel-dev", ""), [])
        self.assertEqual(complete("scripts/install-local.sh", "--gl"), ["--global"])

    def test_rejects_bad_requests(self):
        for args, message in (
            (("--container", "dev", "relative"), "absolute path"),
            (("--container", "missing", str(self.target)), "does not exist"),
            (("--user", "me", str(self.target)), "requires --container"),
        ):
            result = self.install(*args)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(message, result.stderr)

    def test_release_inputs_match_the_installer(self):
        wrapper = (REPO_ROOT / "scripts/podman-install.sh").read_text()
        installer = (REPO_ROOT / "scripts/install-local.sh").read_text()
        self.assertEqual(re.search(r"RELEASE_INPUTS=\((.*)\)", wrapper).group(1),
                         re.search(r"for item in (.*); do\n\s+source=", installer).group(1))


if __name__ == "__main__":
    unittest.main()
