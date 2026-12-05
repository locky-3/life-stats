# Agent providers

Detected on 2026-12-05 with `which claude codex opencode cursor-agent gemini`.

| CLI | Found | Version | Default model | Non-interactive OK |
|-----|-------|---------|---------------|--------------------|
| `claude` | yes (`~/.local/bin/claude`) | 2.1.337 (Claude Code) | account default (Opus) | ✅ |
| `codex` | yes (`~/.local/bin/codex`) | codex-cli 0.173.0 | `gpt-6.2-sol`, reasoning `xhigh` (from `~/.codex/config.toml`) | ✅ |
| `opencode` | no | — | — | — |
| `cursor-agent` | no | — | — | — |
| `gemini` | no | — | — | — |

**2 providers available**, which meets the minimum. Because there are only two, each branch gets
**1 reviewer from the other provider, plus the orchestrator's own review** (see PLAN.md).

## Invocations

### Claude Code
```bash
cd <worktree> && claude -p "<prompt>" \
  --permission-mode bypassPermissions \
  --output-format stream-json --verbose \
  > .agents/logs/<ws>.log 2>&1
```
- `-p/--print`: non-interactive, exits when done.
- `--permission-mode bypassPermissions`: file edits and shell commands without prompts.
- `--output-format stream-json --verbose`: streams every tool call into the log so we can see progress (plain `text` only prints at the end).
- Note: the user's global rules make Claude branch before committing on a default branch. Builders run on `feat/<ws>` branches, so this has no effect on them.

### Codex
```bash
codex exec --dangerously-bypass-approvals-and-sandbox -C <worktree> "<prompt>" \
  > .agents/logs/<ws>.log 2>&1
```
- `exec`: non-interactive, exits when done.
- `--dangerously-bypass-approvals-and-sandbox`: needed because (a) agents must `pip/uv/npm install` (network), and
  (b) a git worktree's metadata lives in the main repo's `.git/worktrees/`, outside the `workspace-write`
  sandbox, so `git commit` would fail inside the sandbox.
- `-C <dir>`: working root.
- Optional: `-o <file>` writes the final message to a file.

## Smoke test (both passed)
Each CLI ran in a fresh scratch git repo with the prompt: create `hello.txt` containing `OK`,
run `python3 -c "print(6*7)" > out.txt`, then `git add -A && git commit`.

| CLI | hello.txt | out.txt | commit | wall time |
|-----|-----------|---------|--------|-----------|
| claude | `OK` | `42` | ✅ (on auto-created branch `chore/smoke`, see note above) | 14 s |
| codex | `OK` | `42` | ✅ | 16 s |

## Safety note
Both modes skip all permission prompts. Agents run only inside their own git worktree
under `/Users/locky/coding/statquest-<ws>`, briefs forbid touching anything outside it,
and no secrets exist on this machine for this project (demo mode only).

## Update 2026-12-05: launch via T3 Code `delegate_task`
At the user's request, agents are no longer launched through the headless CLIs above. They run as T3 Code
child threads (`delegate_task`, `isolation: "worktree"`). `orchestrator_capabilities` reports these
child-capable providers: **codex** (`gpt-6.2-sol`, …) and **claudeAgent** (`claude-opus-5-5`, …). Cursor, OpenCode,
Grok, Antigravity, Kiro, Pi, Muse and fx are present in T3 but disabled. Still 2 providers.
