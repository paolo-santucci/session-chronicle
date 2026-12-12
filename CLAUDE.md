# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

@AGENTS.md

## What this is

Session Chronicle: project memory (session journal plus topic notes, BM25 retrieval, write guards) for OpenCode, Claude Code, Codex CLI and Pi. `README.md` covers behaviour, storage layout and tunables; `docs/canon/spec/INDEX.md` indexes the product spec; `docs/verification.md` records test evidence.

## Commands

```bash
bun install
bun run typecheck
bun test                                   # TypeScript adapters
bun test index.test.ts -t "<test name>"

python3 -B -m unittest discover -s skill/session-chronicle/scripts -p 'test_*.py'   # shared core
python3 -B -m unittest discover -s tests -p 'test_*.py'                             # adapters, packaging, installers

# single file, class or method
python3 -B -m unittest discover -s skill/session-chronicle/scripts -p test_topic_graph.py
python3 -B -m unittest tests.test_portable_core
python3 -B -m unittest discover -s tests -p 'test_*.py' -k <pattern>

python3 -B scripts/lint-agents.py          # validates skill/ and command/; needs PyYAML
```

Use `-B` so no bytecode lands in the source or installed configuration trees. UAT integration tests skip unless a `universal-agentic-toolkit` checkout is a sibling directory or named by `UAT_ROOT`, and need its virtualenv interpreter.

## Architecture

**One core, thin adapters.** All memory logic is Python/Bash in `skill/session-chronicle/scripts/` (standard library only, Python 3.11+, POSIX `flock`). The entry point is `chronicle.py`: one versioned JSON envelope on stdin, one JSON response. `_portable.py` validates the trusted context and dispatches the operations (capture, checkpoint, retrieve, guard, recall, ...). Schemas are in `schemas/`.

**Adapters** in `adapters/<harness>/` only translate native events into envelopes. OpenCode (`index.ts` at the root re-exports it) and Pi are TypeScript extensions; OpenCode spawns the core through `adapters/shared/worker-client.ts`. Claude Code and Codex are command hooks (`hook.py`). Python and TypeScript hooks locate the core either as packaged `core/` or as the source path, so both layouts must keep working.

Rules adapters must keep: session identity and workspace come only from native runtime context, never from model arguments; delegated (child) sessions are not journaled but their writes are still guarded; a missing capability stays declared unsupported in `plugin.yaml` instead of being approximated.

**Data flow.** Capture appends to `<docs-root>/.drafts/`; a checkpoint seals drafts into pending batches and publishes immutable factual evidence plus one derived presentation per session, without an LLM. Semantic summaries and topic notes are written only by the explicit skills. Retrieval is read-only and has a single character budget enforced by the renderer. `_docsroot.py` is the only resolver of `docs-root` (`AGENTS.md` frontmatter first, then this file).

**Claude Code mod.** `adapters/claude-code/mod/` provides `memory_session_context` (Claude Code 2.1.287+). `bun` and `tsc` don't cover it: `tests/test_claude_mod.py` runs `claude plugin validate` and `claude plugin test`, with the test source in `tests/fixtures/claude_mod_test.ts.txt` (renamed to `.test.ts` only in a temporary copy, so `bun test` doesn't collect it). Only `install-claude.py` ships the mod, not the portable package.

## Two skill trees

- `skills/` is the harness-neutral source for the portable package: no host config paths, no `allowed-tools`, the only placeholder is `{{path:skills}}`.
- `skill/` plus `command/` is the standalone OpenCode surface, and also holds the core scripts.

Files under `references/` must stay byte-identical between the two trees; the `SKILL.md` files differ on purpose, so a workflow change usually needs both.

## Packaging and installing

- `scripts/build-package.py` stages an allowlisted package. `plugin.yaml` lists runtime files per harness, so adding, renaming or removing a core script or adapter file means updating it.
- The version is repeated in `package.json`, `plugin.yaml`, `scripts/build-package.py`, `chronicle-doctor.py` and several tests.
- `scripts/install-local.sh` installs for OpenCode, or with `--harness claudecode` through `install-claude.py`; `--container` goes through `podman-install.sh`. Running an installer changes a workspace's configuration: do it only when asked.

## This checkout

It has the plugin installed on itself. `.claude/hooks/session-chronicle/` is a deployed copy, not source, and `docs/sessions/` and `docs/.drafts/` are live memory. Edit the sources above, and never run tests or qualification against the live journal.
