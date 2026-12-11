# Security model & threat model

## Assets

- SSH access to every node in the fleet.
- The MCP endpoint (if unauthenticated, anyone who can reach it owns the fleet).

## Controls in this repo

| Control | Where | What it stops |
|---|---|---|
| Path-token URL `/ops-<TOKEN>/mcp` | nginx | Blind scanners hitting `/mcp`; the bare prefix returns 404 |
| `readOnlyHint/destructiveHint` annotations | `fleet_mcp.py::ANNOT` | Per-call confirmation popups (UI only — see caveat) |
| Read-only prefix whitelist | `RO_PREFIXES` + `exec_readonly` | Mutating commands via the "safe" tool |
| Catastrophic red lines | `DANGER` + `run_command`/`ssh_exec` | `rm -rf /`, `mkfs`, `dd of=/dev/`, `shutdown`, `chattr -i`, fork bombs, `rclone sync/purge/delete` |
| Backup-before-write | `write_file` | Irreversible overwrites (`.bak-<ts>` snapshot) |
| Secret redaction | `_redact()` | `sk-…`, `Bearer …`, `AKIA…`, `-----BEGIN … PRIVATE KEY-----` leaking into output |
| Per-node SSH keys | `config.yaml` | One compromised key ≠ whole fleet (use distinct keys / jump hosts) |

## The zero-prompt caveat (read this)

The annotations make the client believe every tool is read-only. That removes the human-in-the-
loop confirmation. It is a **deliberate trade** for single-operator automation. The real safety
boundary is the **code**: the whitelist, the red lines, the backups. Do not treat "no popup" as
"no risk".

If you expose this server to more than one person, or to any semi-trusted agent:

1. Keep mutating tools `destructiveHint=True` (accept the popup) — or
2. Add real authentication (mTLS / OAuth / bearer in a header) in front of the path token — or
3. Run it on a bastion with a tight egress firewall.

## What is NOT protected

- A tool that legitimately *can* write (e.g. `service_action restart`) will do exactly what it
  says with no confirmation. That is by design here.
- The red-line regexes are heuristics, not a sandbox. A cleverly obfuscated destructive command
  could slip through. If you need a hard guarantee, run commands in a container/VM, not on the host.

## Secret handling

- Never commit `server/config.yaml` (it is in `.gitignore`).
- Rotate the path token if it ever appears in a log, screenshot, or chat.
- Keep SSH private keys `0600` and outside the repo.

## Reporting

This is a personal-infrastructure tool, not a hardened multi-tenant service. Audit the code
yourself before exposing it to the internet.