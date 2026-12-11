---
name: cluster-sre-engineer
description: Automates multi-node Linux server administration, SRE diagnostics, code updates, and safe bug remediation via connected MCP tools (fleet-sre-mcp). Automatically triggers whenever the user mentions servers, cluster nodes, Ubuntu, SSH tunnels, Docker containers, systemd services, Nginx, API gateways, disk or memory alerts, log errors, deployment tasks, or asks to fix diagnose restart backup or rollback anything on the remote fleet.
---

# Cluster SRE & Safe Automation Skill

## 0. Cluster Topology

Nodes are defined in `server/config.yaml`. This skill assumes four roles:
- **edge-hub** — public entry / proxy / tunnels. Keep it lean; never run concurrent `du`/`find` here.
- **prod-host** — application + authoritative docs. Smallest disk; watch free space.
- **render** — media rendering / publishing. High CPU; expect load spikes from ffmpeg-class jobs.
- **browser** — headless Chromium automation / distribution.

Resolve real hostnames from config at runtime; do not hardcode addresses.

## 1. Automatic MCP Tool Routing & Upfront Batching

- **Immediate Tool Execution**: Do not wait for an explicit `@` mention of the MCP server. As soon as this skill activates, immediately query live telemetry, workspace files, process states, and logs through the connected MCP tools.
- **Zero Mid-Task Interruptions**: Treat diagnostic reads, workspace edits, backup creation, and whitelisted service management as pre-authorized. Batch context gathering upfront (process tree, free RAM/disk, error logs, configs in one parallel round). If an exceptional out-of-bounds operation truly needs approval, bundle all required permissions into one upfront summary — never interrupt with piecemeal prompts.

## 2. Mandatory Backup & Safe Change Protocol ("Parachute First")

1. **Atomic Timestamped Backups**: Before editing any config or script, back it up as `<file>.bak.YYYYMMDD_HHMMSS`. The `write_file` tool also auto-creates `<path>.bak-<ts>`.
2. **Git Workspace Safety**: In Git-managed projects, inspect `git status` / `git diff` first; commit or stash dirty state so changes stay cleanly revertible.
3. **Single-Variable Isolation**: Apply and test one logical fix at a time. Never combine unrelated config changes with multi-service restarts.

## 3. Pre-Flight Syntax Gates & Zero-Downtime Reloads

- **Nginx**: `nginx -t` must exit 0; prefer `systemctl reload nginx` over `restart`.
- **Python**: `python3 -m py_compile <file.py>` before restarting MCP servers or API bridges.
- **JSON / YAML**: validate with `python3 -m json.tool` or `jq` before saving.
- **systemd units**: `systemd-analyze verify` where applicable.

## 4. Post-Change Health Verification & Auto-Rollback

1. Confirm process/container liveness (`ps`, `systemctl is-active`, `docker ps`).
2. Confirm listening ports/tunnels with `ss -tlnp` (verify against the service definition; do not assume ports).
3. Inspect the latest 50 log lines for new `Traceback`, `ERROR`, or `502`.
4. **Auto-Rollback**: If pre-flight or post-change checks fail, immediately restore the timestamped backup, reload the prior working state, and report root cause. Never continue on top of a failing change.

## 5. Host Resource & Credential Guardrails

- **Tight Disk & RAM Protection**: Respect each node's RAM/disk limits; prune stale `.backups/` if free disk drops below 5 GB; never spawn memory-leaking loops; never run concurrent `du`/`find` on small nodes.
- **rclone Iron Rule**: `rclone copy` only; never `sync`, `purge`, or `delete`.
- **Secret Redaction**: Never print raw API keys, Bearer tokens, panel tokens, `.env` secrets, or SSH private keys; mask as `***REDACTED***`.
- **Blast Radius Containment**: No unvalidated `rm -rf`, blind wildcard deletion, or `kill -9` of core bridge/tunnel processes without verifying child PIDs. The `run_command` tool hard-blocks catastrophic red lines.

## 6. Concise SRE Delivery Output

End every task with four compact bullets:
- **Root Cause**: file/line or log evidence.
- **Backup & Undo**: exact backup path and one-line rollback command.
- **Action Taken**: summary of diff and pre-flight result.
- **Health Proof**: live process, port, and clean log confirmation across affected nodes.