#!/usr/bin/env python3
"""Experimental Claude Code install: hook bundle, skills and hook registrations.

Hooks are registered in .claude/settings.local.json (--global: ~/.claude/settings.json),
never in a file that a UAT deployment owns. Existing settings entries are preserved.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import shlex
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]
BUNDLE = "hooks/session-chronicle"
HOOK = BUNDLE + "/adapters/claude-code/hook.py"
MARKER = BUNDLE + "/.session-chronicle-install.json"
# A folder in skills/ with a plugin manifest is loaded by Claude Code as a plugin.
MOD = "skills/session-chronicle-tools"
MOD_FILES = (".claude-plugin/plugin.json", "hooks/hooks.json", "hooks/register.ts")
TOOL_MAPPING = """
## Claude Code tool mapping

`memory_session_context` is `mcp__session-chronicle-tools__memory_session_context`. It exists on
Claude Code 2.1.287 or later, in the primary session. The other `memory_*` operations are unavailable.
"""
UAT_STATE = ".agents-toolkit/state.json"


def package_builder():
    spec = importlib.util.spec_from_file_location("build_package", ROOT / "scripts/build-package.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def claude_skill(text: str, skills_path: str) -> str:
    """Neutral SKILL.md → Claude Code frontmatter, with resource paths filled in."""
    match = re.match(r"\A---\n(.*?\n)---\n", text, re.S)
    if not match:
        raise ValueError("skill has no frontmatter")
    header = match.group(1)
    name = re.search(r"^id: *(\S+)$", header, re.M)
    description = re.search(r"^description:.*\n(?:[ \t]+.*\n)*", header, re.M)
    if not name or not description:
        raise ValueError("skill frontmatter needs id and description")
    explicit = "disable-model-invocation: true\n" if re.search(r"^invocation: *explicit$", header, re.M) else ""
    front = f"---\nname: {name.group(1)}\n{description.group(0)}{explicit}---\n"
    return front + text[match.end():].replace("{{path:skills}}", skills_path)


def payload(skills_path: str) -> dict[str, bytes]:
    """Path below the .claude directory → content."""
    builder = package_builder()
    files = {}

    def add(target: str, source: Path) -> None:
        files[target] = builder.physical_file(ROOT, source.relative_to(ROOT)).read_bytes()

    for path in sorted((ROOT / builder.CORE_SOURCE).glob("*")):
        if path.suffix in {".py", ".sh"} and builder.runtime_name(path):
            add(f"{BUNDLE}/core/{path.name}", path)
            add(f"skills/session-chronicle/scripts/{path.name}", path)
    add(HOOK, ROOT / "adapters/claude-code/hook.py")
    for name in MOD_FILES:
        add(f"{MOD}/{name}", ROOT / "adapters/claude-code/mod" / name)
    for skill in builder.SKILLS:
        base = ROOT / "skills" / skill
        add(f"skills/{skill}/SKILL.md", base / "SKILL.md")
        text = files[f"skills/{skill}/SKILL.md"].decode()
        mapping = TOOL_MAPPING if skill == builder.PACKAGE_ID else ""
        files[f"skills/{skill}/SKILL.md"] = (claude_skill(text, skills_path) + mapping).encode()
        for path in sorted((base / "references").glob("*")):
            if path.suffix in {".md", ".json", ".txt"} and builder.runtime_name(path):
                add(f"skills/{skill}/references/{path.name}", path)
    add(builder.BOOTSTRAP_SCANNER.as_posix(), ROOT / builder.BOOTSTRAP_SCANNER)
    return files


def merged_settings(current: bytes | None, hook: Path) -> bytes:
    """Replace this installer's registrations and keep everything else."""
    settings = json.loads(current) if current and current.strip() else {}
    if not isinstance(settings, dict) or not isinstance(settings.get("hooks", {}), dict):
        raise ValueError("settings must be a JSON object with an object under hooks")
    hooks = settings.setdefault("hooks", {})
    for event, groups in list(hooks.items()):
        if not isinstance(groups, list):
            raise ValueError(f"settings hooks.{event} must be a list")
        kept = []
        for group in groups:
            entries = group.get("hooks", [])
            others = [entry for entry in entries if HOOK not in str(entry.get("command", ""))]
            if len(others) == len(entries):
                kept.append(group)
            elif others:
                kept.append({**group, "hooks": others})
        hooks[event] = kept
    fragment = json.loads((ROOT / "adapters/claude-code/hooks.fragment.json").read_text())
    for event, groups in fragment["hooks"].items():
        for group in groups:
            for entry in group["hooks"]:
                entry["command"] = f"python3 {shlex.quote(str(hook))} --event {event}"
        hooks.setdefault(event, []).extend(groups)
    return (json.dumps(settings, indent=2, ensure_ascii=False) + "\n").encode()


def safe_read(base: Path, path: Path) -> bytes | None:
    for part in (path, *path.parents):
        if part.is_symlink():
            raise ValueError(f"refusing unsafe symlink path: {part}")
        if part == base:
            break
    return path.read_bytes() if path.exists() else None


def refuse_uat_owned(project: Path, targets: list[str]) -> None:
    state = project / UAT_STATE
    if not (state.exists() or state.is_symlink()):
        return
    try:
        owned = set(json.loads(state.read_text())["files"])
    except (OSError, ValueError, KeyError, TypeError):
        raise ValueError(f"refusing unreadable UAT deployment state: {state}") from None
    clash = sorted(owned.intersection(f".claude/{target}" for target in targets))
    if clash:
        raise ValueError(f"UAT owns {clash[0]} via {state}")


def digest(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def write(path: Path, content: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    mode = path.stat().st_mode & 0o777 if path.exists() else (0o755 if content.startswith(b"#!") else 0o644)
    descriptor, name = tempfile.mkstemp(prefix=".chronicle-", dir=path.parent)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(content)
        os.chmod(name, mode)
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


def install(project: Path | None, force: bool) -> Path:
    base = (project or Path.home()) / ".claude"
    settings_name = "settings.local.json" if project else "settings.json"
    files = payload(".claude/skills" if project else str(base / "skills"))
    marker = safe_read(base, base / MARKER)
    owned = json.loads(marker)["owned"] if marker else {}
    stale = [name for name in owned if name not in files and ".." not in Path(name).parts]
    if project:
        refuse_uat_owned(project, [*files, *stale, MARKER, settings_name])

    previous = {name: safe_read(base, base / name) for name in [*files, *stale, MARKER, settings_name]}
    for name in [*files, *stale]:
        old = previous[name]
        unchanged = old is None or old == files.get(name) or digest(old) == owned.get(name)
        if not unchanged and not force:
            raise ValueError(f"collision or local modification at {base / name}; review it and use --force")
    settings = merged_settings(previous[settings_name], base / HOOK)
    record = {"installer": "session-chronicle", "version": 2, "harness": "claudecode",
              "owned": {name: digest(content) for name, content in sorted(files.items())}}

    # Registrations go last, so hooks never point at a partial bundle.
    writes = {**files, MARKER: (json.dumps(record, indent=2) + "\n").encode(), settings_name: settings}
    try:
        for name, content in writes.items():
            write(base / name, content)
        for name in stale:
            (base / name).unlink(missing_ok=True)
    except BaseException:
        for name, old in previous.items():
            if old is None:
                (base / name).unlink(missing_ok=True)
            else:
                write(base / name, old)
        raise
    return base / settings_name


def main() -> None:
    parser = argparse.ArgumentParser(prog="install-local.sh --harness claudecode", description=__doc__)
    parser.add_argument("project", nargs="?", type=Path)
    parser.add_argument("--global", dest="everywhere", action="store_true")
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()
    if args.everywhere == (args.project is not None):
        parser.error("pass either <project-dir> or --global")
    if args.project is not None and not args.project.is_dir():
        parser.error("target project directory does not exist")
    try:
        settings = install(args.project.resolve() if args.project else None, args.force)
    except (ValueError, OSError, KeyError, TypeError, AttributeError) as error:
        sys.exit(f"error: {error}")
    print(f"==> done: Claude Code hooks and skills installed; hooks registered in {settings}")
    print("==> experimental: prompts are not captured; of the memory_* tools only memory_session_context "
          "is provided, on Claude Code 2.1.287 or later")
    print("==> restart Claude Code, then review the registrations with /hooks")


if __name__ == "__main__":
    main()
