"""The four commands over the Model Context Protocol, for one assistant.

Needs the `mcp` package. Nothing else in Agent Memory does.
"""
import hashlib
import os
import secrets

import anyio
from mcp import types
from mcp.server.lowlevel import Server
from mcp.server.stdio import stdio_server

from .tools import INSTRUCTIONS, TOOLS, run

READS = {"find", "open"}


def build(memory, who, job=None, labels=()):
    """Each conversation is its own job. Which one a call belongs to is, in this order:
    the job named here, the conversation that Claude's apps name in the call, the Claude Code
    session that started this server, or else this run of the server."""
    code = os.environ.get("CLAUDE_CODE_SESSION_ID")
    usual = job or (_job(code) if code else secrets.token_hex(8))
    # Claude can send several calls at once, or have helpers in one conversation, so nothing
    # says which answers a save was written after.
    sessions, start = {}, lambda name: memory.session(who, name, labels, in_order=False)
    sessions[usual] = start(usual)          # fail now, not at the first call

    async def list_tools(ctx, params):
        return types.ListToolsResult(tools=[_described(tool) for tool in TOOLS])

    async def call_tool(ctx, params):
        chat = (ctx.meta or {}).get("com.anthropic/session")
        name = _job(chat) if chat and not job else usual

        def session():
            if name not in sessions:
                sessions.setdefault(name, start(name))
            return sessions[name]

        # In a thread, so that waiting for another program does not stop the server.
        text = await anyio.to_thread.run_sync(run, session, params.name, params.arguments or {})
        return types.CallToolResult(content=[types.TextContent(type="text", text=text)],
                                    is_error=text.startswith("Not done."))

    return Server("agent-memory", instructions=INSTRUCTIONS,
                  on_list_tools=list_tools, on_call_tool=call_tool)


def serve(*args):
    """Serve one assistant on standard input and output until it hangs up."""
    server = build(*args)

    async def talk():
        async with stdio_server() as (read, write):
            await server.run(read, write, server.create_initialization_options())

    anyio.run(talk)


def _described(tool):
    return types.Tool(
        **tool, _meta={"anthropic/alwaysLoad": True},       # four short tools, always in view
        annotations=types.ToolAnnotations(read_only_hint=tool["name"] in READS,
                                          destructive_hint=False, open_world_hint=False))


def _job(conversation):
    return hashlib.sha256(str(conversation).encode()).hexdigest()[:32]
