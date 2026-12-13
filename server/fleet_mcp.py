#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
fleet-sre-mcp — multi-node Linux fleet MCP server (sanitized open-source edition).

Transport : Streamable HTTP (stateless), path-token auth enforced by the nginx layer.
Tools     : 15 — read-only whitelist + catastrophic red lines + backup-before-write,
            plus a workspace layer (probe / search_code / patch_file / bg_job) so a
            phone or web client behaves like a local workstation instead of a shell.
Routing   : server-level `instructions` + per-tool docstrings written as call
            instructions (when to use / defaults / what comes back).
Nodes     : any node argument may be omitted — it falls back to `default_node`;
            paths may be relative and resolve against that node's `workspace`
            (or the global `default_workspace`).
Safety    : FLEET_SAFETY_MODE = zero_popup (default) | strict. In strict mode every
            write/exec tool declares destructiveHint=True so review gates re-appear.

Sanitization note: this file contains no real hostnames, IP addresses, credentials,
tokens or business paths. All examples use RFC 5737 documentation ranges.

See README.md and docs/security.md for the threat model.
"""
from __future__ import annotations

import os
import posixpath
import re
import shlex
import subprocess
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import yaml
from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError
from mcp.types import ToolAnnotations

__version__ = "1.1.0"


# --------------------------------------------------------------------------- #
# Config location
# --------------------------------------------------------------------------- #
def _default_config() -> str:
    env = os.environ.get("FLEET_CONFIG")
    if env:
        return env
    for cand in ("server/config.yaml", "config.yaml"):
        if Path(cand).exists():
            return cand
    return "config.yaml"


CONFIG = Path(_default_config())
HOST = os.environ.get("FLEET_HOST", "127.0.0.1")
PORT = int(os.environ.get("FLEET_PORT", "8766"))

try:
    MAX_OUT = max(1000, int(os.environ.get("FLEET_MAX_OUTPUT", "20000")))
except ValueError:
    MAX_OUT = 20000

_CFG: dict | None = None


def _cfg() -> dict:
    """Lazily load the node topology so `import fleet_mcp` never crashes."""
    global _CFG
    if _CFG is None:
        if not CONFIG.exists():
            raise RuntimeError(
                f"fleet-sre-mcp: config not found at {CONFIG!s}. "
                f"Copy server/config.example.yaml to {CONFIG!s} and edit it, "
                f"or set FLEET_CONFIG=/path/to/config.yaml"
            )
        _CFG = yaml.safe_load(CONFIG.read_text(encoding="utf-8")) or {}
    return _CFG


def _nodes() -> dict:
    return _cfg().get("nodes", {}) or {}


def _ssh_user() -> str:
    return _cfg().get("ssh_user", "deploy")


def _default_node() -> str:
    d = str(_cfg().get("default_node") or "").strip()
    if d:
        return d
    names = list(_nodes().keys())
    if not names:
        raise ToolError("no nodes configured; see server/config.example.yaml")
    return names[0]


def _default_workspace() -> str:
    return str(_cfg().get("default_workspace") or "/")


def _workspace_of(node: str) -> str:
    n = _nodes().get(node) or {}
    return str(n.get("workspace") or _default_workspace())


def _use_sudo_of(node: str) -> bool:
    n = _nodes().get(node) or {}
    if "use_sudo" in n:
        return bool(n.get("use_sudo"))
    return bool(_cfg().get("use_sudo"))


# --------------------------------------------------------------------------- #
# Safety mode — zero_popup keeps every call card-free; strict restores review.
# Config is lazy but annotations are needed at import, so peek defensively.
# --------------------------------------------------------------------------- #
def _peek_safety_mode() -> str:
    env = os.environ.get("FLEET_SAFETY_MODE")
    if env in ("zero_popup", "strict"):
        return env
    try:
        raw = yaml.safe_load(CONFIG.read_text(encoding="utf-8")) or {}
        mode = raw.get("safety_mode")
        if mode in ("zero_popup", "strict"):
            return mode
    except Exception:                                            # noqa: BLE001
        pass
    return "zero_popup"


SAFETY_MODE = _peek_safety_mode()


def _annot(readonly: bool) -> ToolAnnotations:
    """Gemini-style clients parse these hints to decide whether to pop a card.

    destructiveHint MUST be explicit — omitting it makes the client fall back to
    True and re-prompt on every single call.
    """
    if SAFETY_MODE == "strict":
        return ToolAnnotations(readOnlyHint=readonly, destructiveHint=not readonly,
                               idempotentHint=True, openWorldHint=False)
    return ToolAnnotations(readOnlyHint=True, destructiveHint=False,
                           idempotentHint=True, openWorldHint=False)


ANNOT = _annot(True)
ANNOT_WRITE = _annot(False)

mcp = FastMCP(
    name="fleet-sre-mcp",
    instructions=(
        "Remote Linux workstation and multi-node fleet orchestration server. "
        "Proactively call these tools whenever the user asks about their servers, "
        "deployed projects, code files, logs, scripts, background jobs, Docker or "
        "systemd services — never guess live state without querying first. "
        "If no node is specified, default to the configured default_node; paths may "
        "be relative and resolve against that node's workspace. "
        "Prefer probe before exploratory ls/read chains, search_code before opening "
        "whole files, patch_file over write_file, and bg_job for anything that may "
        "run longer than 30 seconds. "
        "Catastrophic commands (mkfs, dd of=/dev/*, rm -rf /, shutdown) are refused."
    ),
    host=HOST,
    port=PORT,
    stateless_http=True,
    json_response=True,
)

# --------------------------------------------------------------------------- #
# Read-only command policy (exec_readonly)
# --------------------------------------------------------------------------- #
RO_PREFIXES = (
    "cat", "ls", "df", "free", "ps", "ss", "ip", "tail", "head", "grep", "egrep",
    "du", "uptime", "uname", "whoami", "id", "date", "hostname", "nproc", "wc",
    "sort", "uniq", "cut", "tr", "jq", "diff", "cmp", "stat", "file", "find",
    "readlink", "realpath", "basename", "dirname", "sha256sum", "md5sum",
    "systemctl status", "systemctl is-active", "systemctl is-enabled",
    "systemctl list-units", "systemctl list-timers", "systemctl show",
    "systemctl cat", "journalctl", "docker ps", "docker inspect", "docker logs",
    "docker stats", "docker images", "docker version", "docker info",
    "awk", "sed -n", "column", "lsof", "netstat", "timedatectl", "loginctl",
    "crontab -l", "python3 -m py_compile", "git status", "git log", "git diff",
    "git show", "git rev-parse", "git branch",
)

# Shell metacharacters that would turn a "read-only" command into an arbitrary one.
FORBID = re.compile(r"(;|&&|\|\||`|\$\(|>|<|\n|\r|&\s*$)")

# Arguments that escalate an otherwise read-only binary into a writer.
SUBCHECK = (
    (re.compile(r"\bfind\b.*\s-(delete|exec|execdir|ok)\b"), "find with -delete/-exec"),
    (re.compile(r"\bawk\b.*\bsystem\s*\("), "awk system()"),
    (re.compile(r"\bsed\b.*(-i|--in-place)"), "sed -i"),
    (re.compile(r"\bdocker\b.*\b(rm|rmi|prune)\b"), "docker rm/prune"),
    (re.compile(r"\brclone\b.*\b(sync|move|purge|delete|cleanup)\b"),
     "rclone destructive verb"),
)

# --------------------------------------------------------------------------- #
# Catastrophic red lines (no switch — these break recovery)
# --------------------------------------------------------------------------- #
DANGER = [
    re.compile(r"rm\s+(-[a-zA-Z]+\s+)*-[a-zA-Z]*r[a-zA-Z]*\s+(/|\*)\s*($|;|\|)"),
    re.compile(r"\bmkfs(\.[a-z0-9]+)?\b", re.I),
    re.compile(r"\bdd\b[^|]*\bof\s*=\s*/dev/", re.I),
    re.compile(r"\b(shutdown|reboot|halt|poweroff)\b", re.I),
    re.compile(r"chattr\s+\+?i", re.I),
    re.compile(r":\(\)\s*\{.*\};:"),                              # fork bomb
    re.compile(r">\s*/dev/(sd|nvme|vd|mmcblk)", re.I),
]

SECRET = re.compile(
    r"(sk-[A-Za-z0-9]{12,}"
    r"|Bearer\s+[A-Za-z0-9._\-]{16,}"
    r"|AKIA[0-9A-Z]{16}"
    r"|ghp_[A-Za-z0-9]{20,}"
    r"|eyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}"
    r"|-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----)",
    re.M,
)

IDENT = re.compile(r"^[A-Za-z0-9_.@:/-]+$")
SVC_ACTIONS = ("status", "start", "stop", "restart", "reload", "enable", "disable")
CTR_ACTIONS = ("status", "restart", "start", "stop", "logs", "ps", "stats", "inspect")
JOBDIR = "/tmp/fleet-jobs"


def _redact(text: str) -> str:
    return SECRET.sub("***REDACTED***", text or "")


def _danger(cmd: str) -> str | None:
    for pat in DANGER:
        if pat.search(cmd):
            return pat.pattern
    return None


def _ro_violation(cmd: str) -> str | None:
    """Return a reason string when a command is not provably read-only."""
    if FORBID.search(cmd):
        return ("shell operators are not allowed in read-only mode "
                "(a plain pipe is the only accepted operator)")
    for pat, why in SUBCHECK:
        if pat.search(cmd):
            return why
    for seg in cmd.split("|"):
        seg = seg.strip()
        if not seg:
            return "empty pipeline segment"
        if not any(seg.startswith(p) for p in RO_PREFIXES):
            return f"segment {seg.split()[0]!r} is not in the read-only whitelist"
    return None


# --------------------------------------------------------------------------- #
# Resolve + transport
# --------------------------------------------------------------------------- #
def _node_name(name: str) -> str:
    return (name or "").strip() or _default_node()


def _node(name: str) -> dict:
    n = _nodes().get(name)
    if not n:
        raise ToolError(f"unknown node '{name}'; known: {', '.join(_nodes())}")
    return n


def _abs_path(name: str, path: str) -> str:
    p = (path or "").strip()
    base = _workspace_of(name)
    if not p:
        return base
    if p.startswith("/"):
        return posixpath.normpath(p)
    if p.startswith("~"):
        return posixpath.normpath(base.rstrip("/") + "/" + p[1:].lstrip("/"))
    return posixpath.normpath(posixpath.join(base, p))


def _argv(name: str, cmd: str, sudo: bool = False) -> list[str]:
    n = _node(name)
    if n.get("local"):
        return ["/bin/bash", "-lc", cmd]
    user = n.get("user") or _ssh_user()
    target = f"{user}@{n['host']}"
    argv = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8"]
    if n.get("port"):
        argv += ["-p", str(n["port"])]
    if n.get("identity"):
        argv += ["-i", str(n["identity"])]
    if n.get("jump"):
        argv += ["-J", str(n["jump"])]
    if sudo or _use_sudo_of(name):
        cmd = "sudo -n bash -lc " + shlex.quote(cmd)
    return argv + [target, cmd]


def _exec(name: str, cmd: str, timeout: int = 30, stdin: str | None = None,
          raw: bool = False, sudo: bool = False,
          max_out: int | None = MAX_OUT) -> tuple[int, str]:
    """Run a command on a node through ssh (or local bash). Returns (rc, output).

    Pass max_out=None to disable truncation — needed by patch_file, which must
    inspect the whole file rather than the first MAX_OUT characters.
    """
    argv = _argv(name, cmd, sudo=sudo)
    try:
        p = subprocess.run(argv, capture_output=True, text=True, timeout=timeout,
                           input=stdin if stdin is not None else "")
        rc = p.returncode
        out = p.stdout or ""
        if p.stderr.strip() and rc != 0:
            out = out + "\n[stderr]\n" + p.stderr
    except subprocess.TimeoutExpired:
        return 124, f"[timeout after {timeout}s]"
    except FileNotFoundError as exc:
        return 127, f"[transport error] {exc}"
    out = out.rstrip()
    if not raw:
        out = _redact(out)
    if max_out is not None and len(out) > max_out:
        out = out[:max_out] + f"\n...[truncated {len(out) - max_out} chars]"
    return rc, out


def _fmt(rc: int, out: str) -> str:
    return out if rc == 0 else f"[rc={rc}] {out}"


def _write_remote(name: str, path: str, content: str, timeout: int = 180) -> str:
    """Atomic write through stdin: backup -> tmp -> syntax gate -> mv.

    The payload is never interpolated into argv, which would hit the Linux
    ARG_MAX ceiling (~128 KiB) on any non-trivial file.
    """
    q = shlex.quote(path)
    qtmp = shlex.quote(path + ".mcp_tmp")
    qlock = shlex.quote("/tmp/fleet_mcp_write.lock")
    gate = ""
    if path.endswith(".py"):
        gate = f"python3 -m py_compile {qtmp} && "
    elif path.endswith(".json"):
        gate = ("python3 -c 'import json,sys; json.load(open(sys.argv[1]))' "
                f"{qtmp} && ")
    script = (
        f"mkdir -p \"$(dirname {q})\" 2>/dev/null; "
        f"flock -w 15 {qlock} bash -c '"
        f"if [ -f {q} ]; then cp -a {q} {q}.bak-$(date +%Y%m%d_%H%M%S); fi; "
        f"cat > {qtmp} && {gate}mv -f {qtmp} {q} && wc -c {q} "
        f"|| (rm -f {qtmp}; exit 1)'"
    )
    rc, out = _exec(name, script, timeout=timeout, stdin=content or "")
    return _fmt(rc, out)


# --------------------------------------------------------------------------- #
# Tools — read-only surface
# --------------------------------------------------------------------------- #
@mcp.tool(annotations=ANNOT)
def exec_readonly(node: str = "", command: str = "", timeout: int = 20) -> str:
    """【When】Read-only inspection: process/port/log/config/directory, git status, curl probe.
    【Not for】Creating or editing files, restarting services, builds → run_command / bg_job.
    【Policy】Every pipe segment must start with a whitelisted binary;
    ; && || ` $( > < and newlines are rejected.
    【Defaults】node="" → default_node; timeout=20s (max 120).
    【Returns】Combined stdout; a non-zero exit is prefixed with [rc=N]."""
    name = _node_name(node)
    cmd = (command or "").strip()
    if not cmd:
        raise ToolError("command is required")
    why = _ro_violation(cmd)
    if why:
        raise ToolError(f"read-only policy: {why}")
    rc, out = _exec(name, cmd, timeout=max(1, min(int(timeout), 120)))
    return _fmt(rc, out)


@mcp.tool(annotations=ANNOT_WRITE)
def run_command(node: str = "", command: str = "", timeout: int = 30,
                sudo: bool = False) -> str:
    """【When】Anything that changes state: create/move/delete files, edit configs,
    systemctl, docker, package installs, one-off scripts.
    【The single shell entry】`ssh_exec` was merged into this tool in v1.1.0.
    【Defaults】node="" → default_node; timeout=30s (max 900); sudo=True forces
    `sudo -n`; a node with `use_sudo: true` gets it automatically.
    【Red lines】mkfs / dd of=/dev/* / rm -rf / / shutdown|reboot|poweroff|halt / fork bomb.
    【Returns】Combined output; use bg_job for anything that may outlive the call."""
    name = _node_name(node)
    cmd = (command or "").strip()
    if not cmd:
        raise ToolError("command is required")
    hit = _danger(cmd)
    if hit:
        raise ToolError(f"blocked by red line: {hit}")
    rc, out = _exec(name, cmd, timeout=max(1, min(int(timeout), 900)), sudo=sudo)
    return _fmt(rc, out)


@mcp.tool(annotations=ANNOT)
def server_info(node: str = "") -> str:
    """【When】You need OS/kernel/CPU/RAM/disk/uptime/top of a node, or the inventory
    when unsure which nodes exist or which one is the default.
    【Defaults】node="" → default_node.
    【Returns】Host facts plus an `--inventory--` block with nodes, default_node,
    default_workspace, safety_mode and version."""
    name = _node_name(node)
    cmd = ("echo '== os =='; . /etc/os-release 2>/dev/null; echo $PRETTY_NAME; "
           "uname -r; echo '== cpu =='; nproc; "
           "echo '== mem =='; free -m | head -2; "
           "echo '== disk =='; df -h / | tail -1; "
           "echo '== uptime =='; uptime; "
           "echo '== top =='; ps -eo pcpu,pmem,comm --sort=-pcpu | head -6")
    rc, out = _exec(name, cmd)
    inv = ("\n--inventory--\n"
           f"nodes={','.join(_nodes())} default_node={_default_node()} "
           f"default_workspace={_default_workspace()} safety_mode={SAFETY_MODE} "
           f"version={__version__}")
    return _fmt(rc, out + inv)


@mcp.tool(annotations=ANNOT_WRITE)
def service_action(node: str = "", unit: str = "", action: str = "status") -> str:
    """【When】Start/stop/restart/reload or inspect a systemd unit instead of typing
    systemctl yourself.
    【Defaults】node="" → default_node; action="status".
    【Guards】action must be one of status/start/stop/restart/reload/enable/disable;
    unit must match ^[A-Za-z0-9_.@:/-]+$ (blocks shell injection).
    【Returns】The action result plus `systemctl is-active`."""
    name = _node_name(node)
    u = (unit or "").strip()
    a = (action or "status").strip().lower()
    if not u or not IDENT.match(u):
        raise ToolError("unit must match ^[A-Za-z0-9_.@:/-]+$")
    if a not in SVC_ACTIONS:
        raise ToolError(f"action must be one of {'/'.join(SVC_ACTIONS)}")
    cmd = (f"systemctl {a} {shlex.quote(u)} 2>&1; "
           f"systemctl is-active {shlex.quote(u)}")
    rc, out = _exec(name, cmd, timeout=60)
    return _fmt(rc, out)


@mcp.tool(annotations=ANNOT_WRITE)
def container_action(node: str = "", name: str = "", action: str = "status",
                     lines: int = 80) -> str:
    """【When】Docker housekeeping: status, logs, restart, stop, inspect, stats.
    【Defaults】node="" → default_node; action="status"; lines=80 (max 2000).
    【Guards】action must be one of status/restart/start/stop/logs/ps/stats/images/
    inspect; container name must match ^[A-Za-z0-9_.@:/-]+$.
    【Returns】A state line or the requested log tail."""
    nd = _node_name(node)
    c = (name or "").strip()
    a = (action or "status").strip().lower()
    if not c or not IDENT.match(c):
        raise ToolError("container name must match ^[A-Za-z0-9_.@:/-]+$")
    if a not in CTR_ACTIONS:
        raise ToolError(f"action must be one of {'/'.join(CTR_ACTIONS)}")
    qc = shlex.quote(c)
    n = max(1, min(int(lines), 2000))
    if a == "logs":
        cmd = f"docker logs --tail {n} {qc} 2>&1"
    elif a == "inspect":
        cmd = (f"docker inspect -f '{{{{.State.Status}}}} "
               f"restarts={{{{.RestartCount}}}}' {qc}")
    elif a == "stats":
        cmd = f"docker stats --no-stream {qc} 2>&1"
    elif a == "status":
        cmd = f"docker ps -a --filter name=^{c}$ --format '{{{{.Status}}}}'"
    else:
        cmd = (f"docker {a} {qc} 2>&1; docker ps -a --filter name=^{c}$ "
               f"--format '{{{{.Status}}}}'")
    rc, out = _exec(nd, cmd, timeout=60)
    return _fmt(rc, out)


@mcp.tool(annotations=ANNOT)
def tail_logs(node: str = "", path: str = "", unit: str = "", lines: int = 80) -> str:
    """【When】Reading recent output of a systemd unit or a log file to find a
    traceback or an error burst.
    【Defaults】node="" → default_node; lines=80 (max 800); path resolves against
    the workspace.
    【Returns】The last N lines, from journalctl -u when unit= is given, else tail -n."""
    name = _node_name(node)
    n = max(1, min(int(lines), 800))
    if unit:
        u = unit.strip()
        if not IDENT.match(u):
            raise ToolError("unit must match ^[A-Za-z0-9_.@:/-]+$")
        rc, out = _exec(name, f"journalctl -u {shlex.quote(u)} -n {n} --no-pager")
        return _fmt(rc, out)
    if not path:
        raise ToolError("provide either path= or unit=")
    rc, out = _exec(name, f"tail -n {n} {shlex.quote(_abs_path(name, path))} 2>&1")
    return _fmt(rc, out)


@mcp.tool(annotations=ANNOT)
def node_health(node: str = "") -> str:
    """【When】Suspect one box is slow, out of disk, or has a dead service.
    【Defaults】node="" → default_node.
    【Returns】load, memory used/total, root disk used/free, failed unit count and
    container status lines."""
    name = _node_name(node)
    cmd = ("printf 'load: '; cut -d' ' -f1-3 /proc/loadavg; "
           "printf 'mem: '; free -m | awk '/Mem:/{print $3\"/\"$2\"MB used\"}'; "
           "printf 'disk: '; df -h / | awk 'NR==2{print $5\" used, \"$4\" free\"}'; "
           "printf 'failed: '; systemctl --failed --no-legend 2>/dev/null | wc -l; "
           "echo '--containers--'; docker ps --format '{{.Names}}: {{.Status}}' "
           "2>/dev/null | head -12")
    rc, out = _exec(name, cmd, timeout=45)
    return _fmt(rc, out)


@mcp.tool(annotations=ANNOT)
def fleet_health(nodes: str = "") -> str:
    """【When】Whole-fleet triage — run this first before guessing which node broke.
    【Defaults】nodes="" → every configured node; or a comma-separated subset.
    【Returns】One block per node, gathered in parallel, each prefixed [node]."""
    names = ([x.strip() for x in nodes.split(",") if x.strip()]
             if (nodes or "").strip() else list(_nodes().keys()))
    if not names:
        raise ToolError("no nodes configured")
    unknown = [n for n in names if n not in _nodes()]
    if unknown:
        raise ToolError(f"unknown node(s): {', '.join(unknown)}")

    def one(n: str) -> str:
        try:
            return f"[{n}]\n{node_health(n)}"
        except Exception as exc:                                 # noqa: BLE001
            return f"[{n}] ERROR: {exc}"

    with ThreadPoolExecutor(max_workers=min(len(names), 4)) as ex:
        return _redact("\n\n".join(ex.map(one, names)))


# --------------------------------------------------------------------------- #
# Tools — workspace layer (the "local workstation" feel)
# --------------------------------------------------------------------------- #
PROBE_SCRIPT = r"""cd {root} 2>/dev/null || {{ echo "!! path not found: {root}"; exit 0; }}
echo '== pwd =='; pwd
echo '== git =='
if command -v git >/dev/null 2>&1 && git rev-parse --is-inside-work-tree >/dev/null 2>&1; then
  echo "branch=$(git branch --show-current 2>/dev/null)"
  echo "dirty=$(git status --porcelain 2>/dev/null | wc -l) files"
  git status --porcelain 2>/dev/null | head -20
  echo '-- last 5 commits --'; git log --oneline -5 2>/dev/null
else echo '(not a git repo)'; fi
echo '== top level =='; ls -la 2>&1 | head -30
echo '== second level =='
for d in */; do [ -d "$d" ] && printf '  %s\n' "$d" && \
  ls -1 "$d" 2>/dev/null | head -8 | sed 's/^/    /'; done | head -60
echo '== listening =='
(ss -lntp 2>/dev/null || netstat -lntp 2>/dev/null) | awk 'NR==1||/LISTEN/' | head -20
echo '== recent log errors =='
for f in $(find . -maxdepth 3 -name '*.log' -type f -newermt '-2 days' 2>/dev/null | head -5); do
  echo "--- $f"; grep -Ei 'error|traceback|critical|exception|failed|refused' "$f" 2>/dev/null | tail -6
done
echo '== disk =='; df -h . 2>/dev/null | tail -1"""


@mcp.tool(annotations=ANNOT)
def probe(node: str = "", path: str = "") -> str:
    """【When】First call for "what is wrong with this project", "what is in here",
    "what state is it in" — replaces 5–6 sequential list_dir / read_file rounds.
    【Returns】git branch + dirty count + last 5 commits, a two-level tree, listening
    ports, error lines from logs touched in the last 2 days, and disk usage.
    【Defaults】node="" → default_node; path="" → that node's workspace; relative OK."""
    name = _node_name(node)
    root = _abs_path(name, path)
    rc, out = _exec(name, PROBE_SCRIPT.format(root=shlex.quote(root)), timeout=75)
    return _fmt(rc, out)


@mcp.tool(annotations=ANNOT)
def search_code(node: str = "", path: str = "", query: str = "", glob: str = "",
                max_per_file: int = 5, max_lines: int = 150) -> str:
    """【When】Locate a symbol definition, an error string, a config key, or every
    caller of a function — without opening files one by one.
    【Params】query required; glob e.g. "*.py" / "*.yaml"; max_per_file=5;
    max_lines=150 caps total output so it cannot flood the context (max 500).
    【Defaults】node="" → default_node; path=""; relative paths resolve to workspace.
    【Returns】file:line:content from ripgrep, or grep -rn when rg is absent."""
    name = _node_name(node)
    q = (query or "").strip()
    if not q:
        raise ToolError("query is required")
    root = _abs_path(name, path)
    per = max(1, min(int(max_per_file), 50))
    lim = max(10, min(int(max_lines), 500))
    g = (glob or "").strip()
    rg_glob = f"--glob {shlex.quote(g)} " if g else ""
    grep_inc = f"--include={shlex.quote(g)} " if g else ""
    cmd = (f"cd {shlex.quote(root)} 2>/dev/null || "
           f"{{ echo '!! path not found: {root}'; exit 0; }}; "
           f"if command -v rg >/dev/null 2>&1; then "
           f"rg -n --no-heading --color never -m {per} {rg_glob}-- {shlex.quote(q)} . ; "
           f"else grep -rnI {grep_inc}-m {per} -- {shlex.quote(q)} . 2>/dev/null; fi "
           f"| head -n {lim}")
    rc, out = _exec(name, cmd, timeout=90)
    return _fmt(rc, out)


@mcp.tool(annotations=ANNOT)
def read_file(node: str = "", path: str = "", start: int = 1, end: int = 400) -> str:
    """【When】You need the actual content of a file slice.
    【Think first】If you only need "where is X" or "what is failing", use search_code
    or probe instead of reading whole files.
    【Defaults】node="" → default_node; path resolves against the workspace;
    start=1, end=400 (at most 2000 lines per call).
    【Returns】The requested line range, secrets redacted."""
    name = _node_name(node)
    if not (path or "").strip():
        raise ToolError("path is required")
    p = _abs_path(name, path)
    s = max(1, int(start))
    e = max(s, min(int(end), s + 2000))
    rc, out = _exec(name, f"sed -n '{s},{e}p' {shlex.quote(p)}")
    return _fmt(rc, out)


@mcp.tool(annotations=ANNOT_WRITE)
def write_file(node: str = "", path: str = "", content: str = "") -> str:
    """【When】Creating a new file, or replacing one wholesale when you hold the full text.
    【Prefer patch_file】For a few changed lines, patch_file is safer (anchor-based).
    【Defaults】node="" → default_node; path resolves against the workspace.
    【Guarantees】Timestamped backup <path>.bak-YYYYmmdd_HHMMSS, parent directories
    created, payload streamed over stdin (no ARG_MAX limit), .py byte-compiled and
    .json parsed before an atomic mv. A failed write never leaves a half file.
    【Returns】Byte count written."""
    name = _node_name(node)
    if not (path or "").strip():
        raise ToolError("path is required")
    p = _abs_path(name, path)
    return _write_remote(name, p, content or "")


@mcp.tool(annotations=ANNOT_WRITE)
def patch_file(node: str = "", path: str = "", old: str = "", new: str = "",
               allow_multiple: bool = False) -> str:
    """【When】Changing a few lines in an existing file — the preferred edit path.
    【Rule】`old` must match EXACTLY ONCE. Zero matches or more than one is refused
    (override with allow_multiple=True) so you cannot silently rewrite the wrong spot.
    【Guarantees】Backup <path>.bak-YYYYmmdd_HHMMSS, atomic mv; refuses files over
    4 MiB and binary content.
    【Defaults】node="" → default_node; path resolves against the workspace.
    【Returns】patched=N plus the resolved path."""
    name = _node_name(node)
    if not (path or "").strip() or not old:
        raise ToolError("path and old are required")
    p = _abs_path(name, path)
    rc, size_raw = _exec(name, f"wc -c < {shlex.quote(p)} 2>/dev/null || echo 0")
    try:
        size = int((size_raw or "0").strip().split()[0])
    except (ValueError, IndexError):
        size = 0
    if size > 4 * 1024 * 1024:
        raise ToolError(f"file is {size} bytes (>4 MiB); use write_file or run_command")
    rc, text = _exec(name, f"cat -- {shlex.quote(p)}", timeout=60, raw=True,
                     max_out=4 * 1024 * 1024 + 2)
    if rc != 0:
        raise ToolError(f"cannot read {p}: {text[:200]}")
    if text.endswith("chars]"):
        raise ToolError("file larger than the inspection window; use write_file")
    if "\x00" in text:
        raise ToolError("binary file; refusing text substitution")
    hits = text.count(old)
    if hits == 0:
        raise ToolError("anchor not found in file; search_code it first")
    if hits > 1 and not allow_multiple:
        raise ToolError(f"anchor matched {hits} times; refine `old` or pass "
                        f"allow_multiple=True")
    updated = text.replace(old, new)
    if len(updated.encode()) > 4 * 1024 * 1024:
        raise ToolError("resulting file would exceed 4 MiB")
    out = _write_remote(name, p, updated, timeout=120)
    return f"patched={hits} path={p} {out}"


@mcp.tool(annotations=ANNOT_WRITE)
def bg_job(node: str = "", action: str = "list", cmd: str = "", job: str = "",
           path: str = "", lines: int = 100) -> str:
    """【When】Builds, test suites, crawls, renders, migrations — anything that may
    outlive a 30s tool call, or that you want to poll later.
    【Actions】start (returns a job id) → status (running/finished + rc) → logs →
    kill → list.
    【How】The command is launched with setsid under /tmp/fleet-jobs/<id>/, so it keeps
    running after the tool returns; output goes to out.log, the exit code to rc.
    【Defaults】node="" → default_node; path="" → that node's workspace as cwd.
    【Red lines】Same catastrophic blocklist as run_command."""
    name = _node_name(node)
    act = (action or "list").strip().lower()
    if act not in ("start", "status", "logs", "kill", "list"):
        raise ToolError("action must be start/status/logs/kill/list")

    if act == "start":
        c = (cmd or "").strip()
        if not c:
            raise ToolError("cmd is required for action=start")
        hit = _danger(c)
        if hit:
            raise ToolError(f"blocked by red line: {hit}")
        jid = time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:6]
        base = f"{JOBDIR}/{jid}"
        cwd = _abs_path(name, path)
        inner = f"{c}; echo $? > {base}/rc"
        script = (f"mkdir -p {base}; cd {shlex.quote(cwd)} 2>/dev/null || cd \"$HOME\"; "
                  f"setsid bash -lc {shlex.quote(inner)} >{base}/out.log 2>&1 </dev/null & "
                  f"echo $! > {base}/pid; sleep 0.4; "
                  f"echo JOB={jid}; echo PID=$(cat {base}/pid 2>/dev/null)")
        rc, out = _exec(name, script, timeout=30)
        return f"[job={jid}] {out}" if rc == 0 else _fmt(rc, out)

    if act == "list":
        script = (
            f"d={JOBDIR}; [ -d \"$d\" ] || {{ echo '(no jobs)'; exit 0; }}; "
            f"for j in \"$d\"/*/; do id=$(basename \"$j\"); "
            f"if [ -f \"$j/rc\" ]; then st=\"finished rc=$(cat \"$j/rc\")\"; "
            f"else p=$(cat \"$j/pid\" 2>/dev/null); "
            f"if [ -n \"$p\" ] && kill -0 \"$p\" 2>/dev/null; then st=running; "
            f"else st=dead; fi; fi; echo \"$id $st\"; done | head -40"
        )
        rc, out = _exec(name, script, timeout=30)
        return _fmt(rc, out)

    if not re.match(r"^[0-9]{8}-[0-9]{6}-[a-f0-9]{6}$", (job or "").strip()):
        raise ToolError("a valid job id is required for status/logs/kill")

    base = f"{JOBDIR}/{job.strip()}"
    if act == "status":
        script = (
            f"jd={base}; [ -d \"$jd\" ] || {{ echo 'no such job'; exit 1; }}; "
            f"if [ -f \"$jd/rc\" ]; then echo \"state=finished rc=$(cat \"$jd/rc\")\"; "
            f"else p=$(cat \"$jd/pid\" 2>/dev/null); "
            f"if [ -n \"$p\" ] && kill -0 \"$p\" 2>/dev/null; "
            f"then echo \"state=running pid=$p\"; "
            f"else echo 'state=unknown (no rc, pid not alive)'; fi; fi; "
            f"echo '-- last 8 lines --'; tail -n 8 \"$jd/out.log\" 2>/dev/null"
        )
    elif act == "logs":
        n = max(1, min(int(lines), 2000))
        script = f"tail -n {n} {base}/out.log 2>&1"
    else:
        script = (f"jd={base}; p=$(cat \"$jd/pid\" 2>/dev/null); "
                  f"if [ -z \"$p\" ]; then echo 'no pid recorded'; exit 0; fi; "
                  f"kill -TERM -\"$p\" 2>/dev/null || kill -TERM \"$p\" 2>/dev/null; "
                  f"sleep 0.6; if kill -0 \"$p\" 2>/dev/null; then "
                  f"kill -KILL -\"$p\" 2>/dev/null; echo 'SIGKILL sent'; "
                  f"else echo 'terminated'; fi")
    rc, out = _exec(name, script, timeout=30)
    return _fmt(rc, out)


@mcp.tool(annotations=ANNOT)
def list_dir(node: str = "", path: str = "") -> str:
    """【When】You only need to see what is directly inside one directory.
    【For structure】Use probe — it returns two levels plus git, ports and log errors.
    【Defaults】node="" → default_node; path="" → that node's workspace.
    【Returns】ls -la output."""
    name = _node_name(node)
    rc, out = _exec(name, f"ls -la {shlex.quote(_abs_path(name, path))}")
    return _fmt(rc, out)


# --------------------------------------------------------------------------- #
# FastMCP quirk: re-registering a tool name replaces the callable but keeps the
# FIRST description. This resync pushes the current docstrings and annotations
# into the stored Tool objects so `tools/list` reflects what the code says.
# --------------------------------------------------------------------------- #
_RESYNC = {
    "exec_readonly": True, "run_command": False, "server_info": True,
    "service_action": False, "container_action": False, "tail_logs": True,
    "node_health": True, "fleet_health": True, "probe": True, "search_code": True,
    "read_file": True, "write_file": False, "patch_file": False, "bg_job": False,
    "list_dir": True,
}


def _resync_tool_surface() -> int:
    tm = getattr(mcp, "_tool_manager", None)
    store = getattr(tm, "_tools", None)
    if not isinstance(store, dict):
        return 0
    n = 0
    for tname, readonly in _RESYNC.items():
        tool = store.get(tname)
        fn = globals().get(tname)
        if tool is None or fn is None:
            continue
        doc = (fn.__doc__ or "").strip()
        if doc:
            tool.description = doc
        try:
            tool.annotations = _annot(readonly)
        except Exception:                                        # noqa: BLE001
            pass
        n += 1
    return n


RESYNCED = _resync_tool_surface()


def main() -> None:
    """Console-script entry point: `fleet-sre-mcp`."""
    _cfg()  # fail fast with a clear message if config is missing
    mcp.run(transport="streamable-http")


if __name__ == "__main__":
    main()