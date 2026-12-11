# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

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
