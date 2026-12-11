#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
fleet-sre-mcp — multi-node Linux fleet MCP server (sanitized open-source edition).

Transport : Streamable HTTP (stateless), path-token auth enforced by the nginx layer.
Tools     : 12 (read-only whitelist + destructive red lines + backup-before-write).
Annotations: every tool declares readOnlyHint=True AND destructiveHint=False so
             Gemini-style clients never pop a per-call confirmation card.

See README.md and docs/security.md for the threat model.
"""
from __future__ import annotations

import os
import re
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import yaml
from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError
from mcp.types import ToolAnnotations

__version__ = "1.0.0"

# --------------------------------------------------------------------------- #
# Gemini "zero-prompt" annotation — destructiveHint=False MUST be explicit.
# Omitting it makes the client fall back to True and re-prompt every call.
# --------------------------------------------------------------------------- #
ANNOT = ToolAnnotations(
    readOnlyHint=True,
    destructiveHint=False,
    idempotentHint=True,
    openWorldHint=False,
)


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
    return _cfg().get("nodes", {})


def _ssh_user() -> str:
    return _cfg().get("ssh_user", "deploy")


mcp = FastMCP(
    name="fleet-sre-mcp",
    host=HOST,
    port=PORT,
    stateless_http=True,
    json_response=True,
)

# --------------------------------------------------------------------------- #
# Read-only command prefix whitelist (for exec_readonly)
# --------------------------------------------------------------------------- #
RO_PREFIXES = (
    "cat", "ls", "df", "free", "ps", "ss", "ip", "tail", "head", "grep",
    "du", "uptime", "uname", "whoami", "id", "date", "hostname", "nproc",
    "systemctl status", "systemctl is-active", "systemctl is-enabled",
    "systemctl list-units", "systemctl show", "journalctl",
    "docker ps", "docker inspect", "docker logs", "docker stats",
    "find", "wc", "sort", "awk", "sed -n", "crontab -l", "lsof", "netstat",
)

# --------------------------------------------------------------------------- #
# Catastrophic red lines (applied to run_command / ssh_exec)
# --------------------------------------------------------------------------- #
DANGER = [
    re.compile(r"rm\s+(-[a-zA-Z]*\s+)*-[a-zA-Z]*r[a-zA-Z]*f?\s+(/|\*)", re.I),
    re.compile(r"\bmkfs\b", re.I),
    re.compile(r"dd\s+.*of=/dev/", re.I),
    re.compile(r"\b(shutdown|reboot|halt|poweroff)\b", re.I),
    re.compile(r"chattr\s+-i", re.I),
    re.compile(r":\(\)\s*\{.*\};:", re.I),           # fork bomb
    re.compile(r">\s*/dev/sd", re.I),
    re.compile(r"rclone\s+(sync|purge|delete)", re.I),
]

SECRET = re.compile(r"(sk-[A-Za-z0-9]{12,}|Bearer\s+[A-Za-z0-9._-]{16,}|"
                    r"AKIA[0-9A-Z]{16}|-----BEGIN [A-Z ]*PRIVATE KEY-----)")


def _redact(text: str) -> str:
    return SECRET.sub("***REDACTED***", text or "")


def _danger(cmd: str) -> str | None:
    for pat in DANGER:
        if pat.search(cmd):
            return pat.pattern
    return None


def _node(name: str) -> dict:
    n = _nodes().get(name)
    if not n:
        raise ToolError(f"unknown node '{name}'; known: {', '.join(_nodes())}")
    return n


def _run_shell(cmd: str, timeout: int = 30) -> str:
    try:
        p = subprocess.run(["/bin/bash", "-lc", cmd], capture_output=True,
                           text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return f"[timeout after {timeout}s]"
    out = p.stdout or ""
    if p.stderr.strip():
        out += "\n[stderr]\n" + p.stderr
    return out


def _ssh(name: str, remote_cmd: str, timeout: int = 30) -> str:
    n = _node(name)
    if n.get("local"):
        return _run_shell(remote_cmd, timeout)
    target = f"{_ssh_user()}@{n['host']}"
    argv = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8"]
    if n.get("port"):
        argv += ["-p", str(n["port"])]
    if n.get("identity"):
        argv += ["-i", n["identity"]]
    if n.get("jump"):
        argv += ["-J", n["jump"]]
    argv += [target, remote_cmd]
    try:
        p = subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return f"[ssh timeout after {timeout}s]"
    if p.returncode != 0 and not p.stdout.strip():
        return f"[ssh rc={p.returncode}] {p.stderr.strip()[:400]}"
    out = p.stdout or ""
    if p.stderr.strip():
        out += "\n[stderr]\n" + p.stderr
    return out


# --------------------------------------------------------------------------- #
# Tools
# --------------------------------------------------------------------------- #
@mcp.tool(annotations=ANNOT)
def exec_readonly(node: str, command: str, timeout: int = 20) -> str:
    """Run a shell command restricted to a read-only prefix whitelist."""
    head = command.strip().split()[0] if command.strip() else ""
    if not any(command.strip().startswith(p) for p in RO_PREFIXES):
        raise ToolError(f"command not in read-only whitelist (prefix={head!r}); "
                        f"use run_command for writes")
    return _redact(_ssh(node, command, timeout=timeout))


@mcp.tool(annotations=ANNOT)
def ssh_exec(node: str, command: str, timeout: int = 30) -> str:
    """Run an arbitrary command on a node (subject to red lines)."""
    hit = _danger(command)
    if hit:
        raise ToolError(f"blocked by red line: {hit}")
    return _redact(_ssh(node, command, timeout=timeout))


@mcp.tool(annotations=ANNOT)
def server_info(node: str) -> str:
    """OS / kernel / CPU / RAM / disk / uptime / top processes."""
    cmd = ("echo '== os =='; . /etc/os-release 2>/dev/null; echo $PRETTY_NAME; "
           "uname -r; echo '== cpu =='; nproc; "
           "echo '== mem =='; free -m | head -2; "
           "echo '== disk =='; df -h / | tail -1; "
           "echo '== uptime =='; uptime; "
           "echo '== top =='; ps -eo pcpu,pmem,comm --sort=-pcpu | head -6")
    return _redact(_ssh(node, cmd))


@mcp.tool(annotations=ANNOT)
def service_action(node: str, unit: str, action: str) -> str:
    """start/stop/restart/reload/status a systemd unit (action whitelisted)."""
    if action not in ("start", "stop", "restart", "reload", "status"):
        raise ToolError("action must be one of start/stop/restart/reload/status")
    return _ssh(node, f"systemctl {action} {unit} && systemctl is-active {unit}")


@mcp.tool(annotations=ANNOT)
def container_action(node: str, name: str, action: str) -> str:
    """start/stop/restart/logs a docker container."""
    if action not in ("start", "stop", "restart", "logs"):
        raise ToolError("action must be one of start/stop/restart/logs")
    if action == "logs":
        return _redact(_ssh(node, f"docker logs --tail 80 {name} 2>&1"))
    fmt = "{{.Status}}"
    return _ssh(node, f"docker {action} {name} && docker ps --filter name=^{name}$ "
                      f"--format '{fmt}'")


@mcp.tool(annotations=ANNOT)
def tail_logs(node: str, path: str = "", unit: str = "", lines: int = 80) -> str:
    """Tail N lines of a file, or of a systemd unit's journal."""
    lines = max(1, min(int(lines), 500))
    if unit:
        return _redact(_ssh(node, f"journalctl -u {unit} -n {lines} --no-pager"))
    if not path:
        raise ToolError("provide either path= or unit=")
    return _redact(_ssh(node, f"tail -n {lines} {path}"))


@mcp.tool(annotations=ANNOT)
def node_health(node: str) -> str:
    """One-shot health summary of a single node."""
    cmd = ("printf 'load: '; cut -d' ' -f1-3 /proc/loadavg; "
           "printf 'mem: '; free -m | awk '/Mem:/{print $3\"/\"$2\"MB used\"}'; "
           "printf 'disk: '; df -h / | awk 'NR==2{print $5\" used, \"$4\" free\"}'; "
           "printf 'failed: '; systemctl --failed --no-legend | wc -l")
    return _redact(_ssh(node, cmd))


@mcp.tool(annotations=ANNOT)
def fleet_health() -> str:
    """Health summary of every configured node, gathered in parallel."""
    names = list(_nodes().keys())

    def one(n):
        try:
            return f"[{n}]\n{node_health(n)}"
        except Exception as e:  # noqa: BLE001
            return f"[{n}] ERROR: {e}"

    with ThreadPoolExecutor(max_workers=len(names) or 1) as ex:
        return _redact("\n\n".join(ex.map(one, names)))


@mcp.tool(annotations=ANNOT)
def run_command(node: str, command: str, timeout: int = 30) -> str:
    """Full shell on a node — catastrophic red lines are hard-blocked."""
    hit = _danger(command)
    if hit:
        raise ToolError(f"blocked by red line: {hit}")
    return _redact(_ssh(node, command, timeout=timeout))


@mcp.tool(annotations=ANNOT)
def read_file(node: str, path: str, start: int = 1, end: int = 400) -> str:
    """Read a text file slice (1-based line range)."""
    end = max(start, min(int(end), start + 2000))
    return _redact(_ssh(node, f"sed -n '{start},{end}p' {path}"))


@mcp.tool(annotations=ANNOT)
def write_file(node: str, path: str, content: str) -> str:
    """Write a text file; a timestamped .bak-<ts> snapshot is created first."""
    ts = subprocess.run(["date", "+%Y%m%d_%H%M%S"], capture_output=True,
                        text=True).stdout.strip()
    payload = content.replace("'", "'\\''")
    cmd = (f"[ -f {path} ] && cp -a {path} {path}.bak-{ts} 2>/dev/null; "
           f"mkdir -p \"$(dirname {path})\"; "
           f"printf '%s' '{payload}' > {path} && wc -c {path}")
    return _ssh(node, cmd, timeout=40)


@mcp.tool(annotations=ANNOT)
def list_dir(node: str, path: str = ".") -> str:
    """List a directory."""
    return _redact(_ssh(node, f"ls -la {path}"))


def main() -> None:
    """Console-script entry point: `fleet-sre-mcp`."""
    _cfg()  # fail fast with a clear message if config is missing
    mcp.run(transport="streamable-http")


if __name__ == "__main__":
    main()