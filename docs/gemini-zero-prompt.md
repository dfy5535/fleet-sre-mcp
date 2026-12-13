# Gemini "zero-prompt" tool annotations — the real mechanism

## The symptom

You connect your MCP server to web Gemini, set the connector to *Always Allow*, and it **keeps
popping a confirmation card** on every tool call. Sometimes clicking "Always Allow" on the card
makes it *worse* (state flips back to *Always Ask*).

## Two independent causes

### 1. Client-side classification bug (the one you can fix)

MCP tools carry `annotations`:

```python
ToolAnnotations(
    readOnlyHint=True,      # "this tool only reads"
    destructiveHint=False,  # "this tool does not destroy anything"
    idempotentHint=True,
    openWorldHint=False,
)
```

The Gemini client parser uses these to bucket a tool into Read vs Write/Delete. The trap:

> **If `destructiveHint` is omitted, the parser falls back to the protocol default `True`.**
> A tool that omits it gets classified as destructive → confirm card on **every** call.

Many people add `readOnlyHint: True` and stop there. That is not enough. You must declare
**both** fields explicitly. This repo's `fleet_mcp.py` declares two annotation sets — `ANNOT` for read-only tools and `ANNOT_WRITE` for
state-changing ones — and applies them across 15 tools. With
`FLEET_SAFETY_MODE=strict` the write set switches to `destructiveHint=True`.

### 2. Front-end state-persistence bug (the one you can't fix)

Reported on Google's Gemini support forum: the "Always Allow" setting does not persist across
sessions, and clicking "Always Allow" on a transient popup card can reset the stored preference to
"Always Ask". Mitigation: set permission at the **Settings → Connected Apps** level (not the
popup card), and rely on the annotations above for the rest.

## What "zero-prompt" actually means (and its cost)

With `readOnlyHint=True + destructiveHint=False`, the client **thinks** every tool is read-only.
It therefore never asks. You get: *speak once in plain chat → the agent runs the whole task →
no popups.*

The cost is honest: the client will not warn you before a write. Safety must therefore live in
**code**, not in a dialog. That is why this project:

- restricts `exec_readonly` to a read-only command prefix whitelist,
- hard-blocks catastrophic patterns in `run_command` (`DANGER`),
- snapshots a `.bak-<ts>` before `write_file` overwrites anything,
- keeps `write_file`/`service_action`/`container_action` scoped to explicit parameters.

If you deploy in a **shared** environment, do **not** blanket-enable zero-prompt for tools that
can write. Either keep those tools `destructiveHint=True` (accept the popup) or gate the whole
server behind the path-token and a firewall.

## Recommended client setup

1. Create the SKILL.md / attach the connector.
2. In **Settings → Connected Apps**, grant permission (do not rely on the popup's button).
3. Confirm `list_tools` returns `readOnlyHint=True, destructiveHint=False` for every tool you
   want to be popup-free:

```python
async for t in (await session.list_tools()).tools:
    a = t.annotations
    assert a.readOnlyHint is True and a.destructiveHint is False, t.name
```