# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [1.1.0] - 2026-12-13

Workspace layer + routing. The server now behaves like a local workstation rather
than a shell you have to steer.

### Added
- `probe` — one call returns git branch, dirty count, last 5 commits, a two-level
  tree, listening ports, error lines from logs touched in the last two days, and
  disk usage. Replaces five or six sequential `list_dir` / `read_file` rounds.
- `search_code` — `ripgrep -n` with a `grep -rnI` fallback, per-file and total line
  caps so a broad search cannot flood the context window.
- `patch_file` — anchor-based edit. The anchor must match **exactly once**; zero or
  multiple hits are refused unless `allow_multiple=True`. Backup + atomic `mv`.
- `bg_job` — `start` / `status` / `logs` / `kill` / `list`. Jobs are launched with
  `setsid` under `/tmp/fleet-jobs/<id>/`, so they survive the tool call.
- `default_node` and `default_workspace`: `node` and `path` are now optional on every
  tool, and relative paths resolve against the node's `workspace`.
- Server-level `instructions` so clients auto-route instead of waiting for an `@`.
- `FLEET_SAFETY_MODE` = `zero_popup` (default) | `strict`. Strict flips write/exec
  tools to `destructiveHint=True` for shared or reviewed deployments.
- Per-node `user`, `workspace`, `use_sudo`; global `use_sudo`.
- `examples/sudoers/deploy-mcp` — a least-privilege sudoers template (no `ALL`).

### Changed
- **`ssh_exec` merged into `run_command`.** One obvious shell entry instead of two
  nearly identical ones competing for the model's attention.
- Every tool docstring rewritten as a call instruction: when to use it, what the
  defaults are, what comes back.
- `exec_readonly` now rejects `;` `&&` `||` backticks `$(` `>` `<` and newlines, and
  validates every pipe segment, plus `find -delete/-exec`, `awk system()`, `sed -i`,
  `docker rm/prune` and destructive `rclone` verbs.
- `service_action` / `container_action` / `tail_logs` validate unit and container
  names against `^[A-Za-z0-9_.@:/-]+$` and quote every interpolation.
- Redaction now covers multi-line PEM blocks, JWTs, `ghp_` and `AKIA` keys.

### Fixed
- `write_file` interpolated the payload into argv, so anything above ~128 KiB died
  on `ARG_MAX`. It now streams over stdin, creates parent directories, and writes
  through `tmp` + `mv` so a failure cannot leave a half-written file.
- `read_file` iterated a compiled regex (`for sp in SECRET_PATHS`), which raised
  `TypeError` on every call in the previous line of releases.
- Tool descriptions silently stayed at their first-registered text after a
  redefinition (FastMCP keeps the first description on a name collision). The stored
  `Tool` objects are now resynced from the live docstrings at import time.

### Sanitization
- Removed residual region hints from the architecture diagrams; every IP remains in
  the RFC 5737 documentation range.

## [1.0.0] - 2026-12-11

### Added

- **Zero-Popup Gemini Engine** — explicit dual-boolean MCP annotations
  (`readOnlyHint=true` + `destructiveHint=false`) that eliminate Web Gemini's per-call
  confirmation loop and the "Always Allow" state-reset bug. Omitting `destructiveHint`
  is the trap; declaring both is the fix.
- **12-Tool Multi-Node Fleet Matrix** — parallel `fleet_health`, read-only command-prefix
  whitelists, systemd / Docker lifecycle control, and stateless Streamable HTTP transport
  with path-token isolation at the reverse-proxy layer.
- **Blast-Radius Red-Line Firewall** — hard-coded interception of catastrophic shell
  patterns (`rm -rf /`, `mkfs`, raw block-device overwrites, fork bombs, `rclone sync/purge`)
  plus automatic timestamped `.bak-<ts>` snapshots before any file mutation.
- **Native Auto-Routing SKILL.md** — bundled `cluster-sre-engineer` skill compatible with
  Google Gemini Skills, Antigravity, Gemini CLI, Claude Code, Cursor and GitHub Copilot
  (`server/skills/` + `.github/skills/`).
- **Bilingual documentation** — English + 简体中文 README, plus
  `docs/gemini-zero-prompt.md`, `docs/deploy.md`, `docs/security.md`.
- **CI Gate** — GitHub Actions matrix (Python 3.10 / 3.12): byte-compile, Ruff lint,
  config validation, and a secret-leak guard.

### Security

- Path-token URL authentication model documented; the bare prefix returns `404`.
- Secret redaction on all tool output (`sk-…`, `Bearer …`, `AKIA…`, PEM blocks).
- Repository ships fully sanitized: RFC-5737 placeholder IPs, no real credentials.

[1.0.0]: https://github.com/dfy5535/fleet-sre-mcp/releases/tag/v1.0.0
[1.1.0]: https://github.com/dfy5535/fleet-sre-mcp/releases/tag/v1.1.0
