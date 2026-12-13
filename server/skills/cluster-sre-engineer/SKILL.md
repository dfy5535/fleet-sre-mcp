---
name: cluster-sre-engineer
description: "Turns a phone or web client into a full remote Linux workstation and automates multi-node server administration through connected MCP tools (fleet-sre-mcp). Auto-triggers on server/node/cluster/Ubuntu/SSH-tunnel/Docker/systemd/Nginx/gateway/disk/memory/log-error/deployment mentions AND on everyday development work, which is the most common case: reading, creating or editing any code or config file; finding where a symbol, key or error string is defined; running a script, test suite, build or migration; starting a long render or crawl in the background and checking on it later; tailing logs to find a traceback; checking git branch, dirty files or project status; inspecting directory layout or listening ports; or asking to fix, diagnose, restart, back up, deploy or roll back anything on the remote fleet. Route first, do not ask: use probe before exploratory ls/read chains, search_code before opening whole files, patch_file before write_file, and bg_job for anything that may exceed 30 seconds."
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

## 7. Tool Selection Cheatsheet (v1.3 surface)

Pick the aggregate tool first; only fall back to raw reads when it genuinely misses.

| Intent | Call |
|---|---|
| "what is wrong with this project / what is in here" | `probe` — one call returns git branch + dirty count + last 5 commits, two-level tree, listening ports, recent log errors, disk |
| "where is X defined / who calls Y / find this error string" | `search_code` (rg, falls back to grep; line-capped) |
| "change these few lines" | `patch_file` — anchor must match **exactly once**, auto `.bak-kira-<ts>`, atomic mv |
| "create a file / replace it wholesale" | `write_file` — stdin streaming (no size limit), parent dirs created, `.py`/`.json` syntax-gated |
| "run tests / build / render / crawl" | `bg_job start` → poll `status` → `logs` → `kill`; jobs survive the call via setsid |
| "show me a file / a directory / the last log lines" | `read_file` / `list_dir` / `tail_logs` |
| "restart that service / container" | `service_action` / `container_action` (whitelist-bound) |
| "is the box healthy / is anything down" | `node_health` / `fleet_health` |
| anything else, arbitrary shell | `run_command` — the single exec entry; `ssh_exec` has been merged away |

- `node` may be omitted: it falls back to `default_node` from `config.yaml`. Paths may be relative and resolve against each node's `workspace`. Never ask the user for a node name or an absolute path before trying.
- Safety modes: `FLEET_SAFETY_MODE=zero_popup` (default) keeps every tool popup-free; `strict` flips write/exec tools to `destructiveHint=True` for shared or reviewed environments.
- Hard red lines with no switch: `mkfs`, `dd of=/dev/*`, `rm -rf /`, `shutdown|reboot|poweroff|halt`, fork bombs. `exec_readonly` additionally rejects `;` `&&` `||` backticks `$(` `>` `<` newlines and validates every pipe segment.