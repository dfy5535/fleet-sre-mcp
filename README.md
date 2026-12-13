# fleet-sre-mcp

**English** | [简体中文](README.zh-CN.md)

[![CI Gate](https://github.com/dfy5535/fleet-sre-mcp/actions/workflows/ci.yml/badge.svg)](https://github.com/dfy5535/fleet-sre-mcp/actions/workflows/ci.yml)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://www.python.org/)
[![MCP Transport](https://img.shields.io/badge/transport-Streamable%20HTTP-orange.svg)](https://modelcontextprotocol.io/)
[![Agent Skills](https://img.shields.io/badge/skills-SKILL.md-brightgreen.svg)](./server/skills/cluster-sre-engineer/SKILL.md)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](./LICENSE)
[![PRs Welcome](https://img.shields.io/badge/PRs-welcome-brightgreen.svg)](#)

> **Stop clicking "Allow" fifty times an hour. Stop letting a rogue agent `rm -rf /` your production fleet.**
>
> **Production-hardened multi-node Linux orchestration for autonomous agents** — Gemini *Zero-Popup*
> execution, hard-coded *Blast-Radius* red lines, atomic `.bak` auto-rollback, and a native
> auto-routing `SKILL.md` for Gemini, Antigravity, Claude Code, Cursor and GitHub Copilot.

This project is the sanitized, generalized extraction of a real 4-node production topology
(edge hub + mainland production host + overseas render node + browser-automation node).
All IPs, domains, path tokens, credentials and private paths have been replaced with
RFC-5737 / placeholder values. The engineering patterns are intact; the secrets are gone.

---

## Why this exists

Web-based Gemini (and many MCP clients) re-prompt for permission on **every** tool call when a
tool is classified as "destructive". The classification logic is the trap:

- If a tool only declares `readOnlyHint: True` and omits `destructiveHint`, the Gemini client
  parser **falls back to the protocol default `destructiveHint: True`** → the tool is bucketed
  into the Write/Delete group → you get a confirm card every single time.
- Manually clicking "Always Allow" on the popup card can even trigger a known front-end bug that
  flips the state back to "Always Ask".

The fix used by every tool in this project:

```python
ANNOT = dict(
    readOnlyHint=True,      # client treats it as a read
    destructiveHint=False,  # MUST be explicit — omission defaults to True
    idempotentHint=True,
    openWorldHint=False,
)
```

Declare **both** fields explicitly and the client stops interrupting. The real safety boundary
moves from "pop up a dialog" to "enforce it in code" — which is exactly what `run_command`'s
red-line filter in this repo does.

---

## Architecture

```
┌──────────────────┐        Streamable HTTP + path-token        ┌───────────────────────────┐
│  AI client        │  https://mcp.example.com/ops-<TOKEN>/mcp   │  fleet-sre-mcp (this repo) │
│  (Gemini / CLI /  │ ─────────────────────────────────────────▶ │  FastMCP 15 tools          │
│   Antigravity)    │                                           │  RO whitelist + red lines  │
└──────────────────┘                                           └──────────────┬────────────┘
                                                                              │ SSH
                              ┌───────────────────┬───────────────────┬───────┴───────────┐
                              ▼                   ▼                   ▼                   ▼
                        edge-hub       prod-host      render        browser
                        203.0.113.10        203.0.113.11       203.0.113.12       203.0.113.13
```

- **One MCP server, many nodes.** Each tool takes a `node` param; the server maps node → SSH target.
- **Path-token auth.** The MCP URL embeds a random path segment (`/ops-<PATH_TOKEN>/mcp`). Nginx
  routes only that exact path to the backend; every other path returns 404. No header/auth plugin
  needed for a single-operator deployment.
- **Stateless Streamable HTTP.** Works behind a plain nginx reverse proxy; no sticky sessions.

---

## Tools (15)

| Tool | Mode | Purpose |
|---|---|---|
| `exec_readonly` | RO | Run a shell command on a node, restricted to a read-only command prefix whitelist |
| `run_command` | RW | Full shell on a node — **the single exec entry**, red-line filtered |
| `server_info` | RO | OS / kernel / CPU / RAM / disk / uptime / top processes, plus the node inventory |
| `service_action` | RW | `start` / `stop` / `restart` / `reload` / `status` a systemd unit (whitelist) |
| `container_action` | RW | `start` / `stop` / `restart` / `logs` / `inspect` a docker container |
| `tail_logs` | RO | Tail N lines of a file or journal |
| `node_health` | RO | One-shot health summary of a single node |
| `fleet_health` | RO | Health summary of every configured node in parallel |
| `probe` | RO | One-shot workspace snapshot: git state, two-level tree, listening ports, recent log errors, disk |
| `search_code` | RO | `ripgrep` search (falls back to `grep -rn`), output line-capped |
| `read_file` | RO | Read a text file slice |
| `write_file` | RW | Write/replace a file: timestamped backup, parent dirs, stdin streaming, syntax gate, atomic `mv` |
| `patch_file` | RW | Anchor-based edit — the anchor must match **exactly once** |
| `bg_job` | RW | Long-running jobs: `start` / `status` / `logs` / `kill` / `list` |
| `list_dir` | RO | List a directory |

Every tool accepts `node=` (omit it → `default_node`) and relative paths (resolved
against that node's `workspace`). `write_file` and `patch_file` stream payloads over
stdin instead of argv, so file size is not capped by the ~128 KiB `ARG_MAX` ceiling.
---

## Quick start

Install from PyPI (the server exposes Streamable HTTP on `127.0.0.1:8766`):

```bash
pip install fleet-sre-mcp
cp "$(python3 -c 'import sys;print(sys.prefix)')/share/fleet-sre-mcp/examples/config.example.yaml" ./config.yaml
# edit config.yaml: node hosts, ssh_user, identity paths
FLEET_CONFIG=./config.yaml fleet-sre-mcp
```

Or run straight from source:

```bash
git clone https://github.com/dfy5535/fleet-sre-mcp.git
cd fleet-sre-mcp

python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt

cp server/config.example.yaml server/config.yaml
# edit nodes, ssh user, path token

export FLEET_PATH_TOKEN="$(openssl rand -hex 10)"
export FLEET_CONFIG="$PWD/server/config.yaml"
python3 server/fleet_mcp.py
```

It listens on `127.0.0.1:8766` (Streamable HTTP, stateless). Put nginx in front:

```nginx
location = /ops-<PATH_TOKEN>/ { return 404; }
location /ops-<PATH_TOKEN>/ {
    proxy_pass http://127.0.0.1:8766/;
    proxy_http_version 1.1;
    proxy_set_header Host $host;
    proxy_buffering off;
    add_header Cache-Control "no-store";
}
```

Then point your client at `https://mcp.example.com/ops-<PATH_TOKEN>/mcp`.

---

## Pairing with a SKILL.md (auto-routing, no `@`)

`server/skills/cluster-sre-engineer/SKILL.md` is a Google-native SKILL.md (YAML `name` +
`description`). Drop it into Gemini's Skills panel (enable *Automatic use*) or the server's
`.agents/skills/` directory. The `description` is dense with trigger words so the skill
auto-mounts on any server/log/deploy mention — no `@`, no fixed chat window.

Copy it after deploy:

```bash
mkdir -p /home/deploy/workspace/.agents/skills/cluster-sre-engineer
cp server/skills/cluster-sre-engineer/SKILL.md \
   /home/deploy/workspace/.agents/skills/cluster-sre-engineer/SKILL.md
```

---

## Security model

- **Path-token, not header auth** — the secret lives in the URL, so it works with dumb clients.
  Treat it like a password; rotate it by editing `config.yaml`.
- **Read-only prefix whitelist** — `exec_readonly` can only run a curated set of inspection commands.
- **Write red lines** — `run_command` hard-refuse catastrophic patterns
  (`rm -rf /`, `mkfs`, `dd of=/dev/`, `shutdown`, `chattr -i`, fork bombs…). See
  `server/fleet_mcp.py::DANGER`.
- **Backup-before-write** — `write_file` snapshots to `<path>.bak-<ts>` before writing.
- **Secret redaction** — logs never echo credential-looking strings.

The "zero-prompt" annotations make the client *think* every tool is read-only. That is the
deliberate trade: convenience at the UI layer, safety enforced at the code layer. Read
`docs/gemini-zero-prompt.md` before enabling it in a shared environment.

---

## Repo layout

```
fleet-sre-mcp/
├── README.md
├── LICENSE                       (MIT)
├── requirements.txt
├── .gitignore
├── server/
│   ├── fleet_mcp.py              # the MCP server (15 tools)
│   ├── config.example.yaml       # node topology (sanitized)
│   └── skills/
│       └── cluster-sre-engineer/
│           └── SKILL.md
├── docs/
│   ├── gemini-zero-prompt.md     # the annotation trick, explained
│   ├── deploy.md                 # nginx + systemd + TLS walkthrough
│   └── security.md               # threat model & red lines
└── examples/
    └── systemd/
        └── fleet-mcp.service
```

## License

MIT. See `LICENSE`.
