"""The four commands over the Model Context Protocol, for one assistant.

Needs the `mcp` package. Nothing else in Agent Memory does.
"""
import hashlib
import os
import secrets

from mcp.server.mcpserver import Context, MCPServer
from mcp.types import ToolAnnotations

from .tools import INSTRUCTIONS, TOOLS, run

READS = {"find", "open"}


def build(memory, who, job=None, labels=()):
    """Each conversation is its own job. Which one a call belongs to is, in this order:
    the job named here, the Claude Code session that started this server, the conversation
    that Claude's apps name in the call, or else this run of the server."""
    server = MCPServer("agent-memory", instructions=INSTRUCTIONS)
    code = os.environ.get("CLAUDE_CODE_SESSION_ID")
    fixed = job or (code and _job(code))
    unnamed = secrets.token_hex(8)
    memory.session(who, fixed or unnamed, labels)      # fail now, not at the first call

    def session(ctx):
        chat = (ctx.request_context.meta or {}).get("com.anthropic/session")
        return memory.session(who, fixed or (_job(chat) if chat else unnamed), labels)

    def find(words: str, ctx: Context) -> str:
        return run(session(ctx), "find", {"words": words})

    def open(number: int, ctx: Context) -> str:
        return run(session(ctx), "open", {"number": number})

    def add(text: str, ctx: Context, replaces: list[int] | None = None) -> str:
        return run(session(ctx), "add", {"text": text, "replaces": replaces})

    def withdraw(number: int, ctx: Context, reason: str = "") -> str:
        return run(session(ctx), "withdraw", {"number": number, "reason": reason})

    for tool, command in zip(TOOLS, (find, open, add, withdraw), strict=True):
        reads = tool["name"] in READS
        server.add_tool(command, name=tool["name"], description=tool["description"],
                        annotations=ToolAnnotations(read_only_hint=reads, destructive_hint=False,
                                                    open_world_hint=False),
                        meta={"anthropic/alwaysLoad": True},    # four short tools, always in view
                        structured_output=False)
    return server


def _job(conversation):
    return hashlib.sha256(str(conversation).encode()).hexdigest()[:32]
