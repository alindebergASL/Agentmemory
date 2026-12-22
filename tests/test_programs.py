"""The command line and the server as separate programs sharing one file."""
import asyncio
import importlib.util
import json
import os
import re
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import mock

from agent_memory import TOOLS, Memory

HOME = Path(__file__).resolve().parents[1]
needs_mcp = unittest.skipUnless(importlib.util.find_spec("mcp"), "the mcp package is not installed")


class Programs(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.file = str(Path(folder.name) / "m.db")

    def owner(self, *words, ok=True):
        done = subprocess.run([sys.executable, "-m", "agent_memory", self.file, *map(str, words)],
                              cwd=HOME, capture_output=True, text=True)
        self.assertEqual(done.returncode == 0, ok, done.stdout + done.stderr)
        self.assertNotIn("Traceback", done.stderr)
        return done.stdout + done.stderr

    def number(self, reply):
        return int(re.search(r"#(\d+)", reply)[1])

    def test_owner_commands(self):
        self.assertIn("Start one with init", self.owner("held", ok=False))
        self.assertFalse(Path(self.file).exists())
        self.owner("init")
        self.assertEqual(Path(self.file).stat().st_mode & 0o77, 0)
        self.owner("allow", "agent", "supplier")
        a = self.number(self.owner("add", "The fee is 4 dollars per order", "--label", "supplier",
                                   "--dated", "2026-12-01"))
        b = self.number(self.owner("add", "The fee is 5", "--replaces", a))
        self.assertIn(f"replaced (by #{b})", self.owner("open", a))
        self.assertIn("limited to: supplier", self.owner("open", a))
        self.assertIn("Nothing is on hold", self.owner("held"))
        self.assertIn(f"#{b}", self.owner("erase", a, ok=False))
        self.assertIn("Erased", self.owner("erase", a, "--keep", b))
        self.owner("withdraw", b, "wrong")
        self.owner("open", 12, ok=False)
        self.assertIn("There is no entry", self.owner("open", 10**30, ok=False))

    def test_an_old_sqlite_is_refused_before_a_file_is_made(self):
        with mock.patch("sqlite3.sqlite_version_info", (3, 41, 2)):
            with self.assertRaisesRegex(sqlite3.NotSupportedError, "3.42"):
                Memory(self.file, create=True)
        self.assertFalse(Path(self.file).exists())

    def test_starting_one_memory_from_many_programs_at_once(self):
        for _ in range(3):
            with ThreadPoolExecutor(6) as pool:
                list(pool.map(lambda _: self.owner("init"), range(6)))
            self.file += "x"

    def test_many_programs_writing_at_once_lose_nothing(self):
        self.owner("init")
        with ThreadPoolExecutor(8) as pool:
            replies = list(pool.map(lambda i: self.owner("add", f"Entry number {i}"), range(24)))
        numbers = {self.number(r) for r in replies}
        self.assertEqual(len(numbers), 24)
        for n in numbers:
            self.owner("open", n)

    def client(self, who, **env):
        from mcp import Client, StdioServerParameters
        from mcp.client.stdio import stdio_client

        return Client(stdio_client(StdioServerParameters(
            command=sys.executable, args=["-m", "agent_memory", self.file, "serve", who],
            cwd=str(HOME), env=env)))

    def rests_on(self, number):
        return re.search("rests on: (.*)", self.owner("open", number))[1]

    @needs_mcp
    def test_two_chats_in_one_server_stay_apart(self):
        """Claude's apps can run one server for every chat, and name the chat in each call."""
        self.owner("init")
        self.owner("allow", "claude")
        fee = self.number(self.owner("add", "The fee is 4 dollars per order"))

        async def talk():
            # As if Claude Code had started it: what a call says still comes first.
            async with self.client("claude", CLAUDE_CODE_SESSION_ID="a") as c:
                async def call(chat, name, **arguments):
                    meta = {"com.anthropic/session": chat} if chat else None
                    return (await c.call_tool(name, arguments, meta=meta)).content[0].text

                await call("v1.one/with+odd=signs", "open", number=fee)
                return [self.number(await call(chat, "add", text=f"Note from {chat}"))
                        for chat in ("v1.one/with+odd=signs", "v1.two", None)]

        one, two, unnamed = asyncio.run(talk())
        self.assertEqual(self.rests_on(one), f"#{fee}")
        self.assertEqual(self.rests_on(two), "nothing")
        self.assertEqual(self.rests_on(unnamed), "nothing")

    @needs_mcp
    def test_the_server_answers_when_it_cannot_start_a_job(self):
        from mcp import Client

        from agent_memory.server import build

        self.owner("connect")
        memory = Memory(self.file)
        self.addCleanup(memory.close)
        memory.db.execute("pragma busy_timeout=50")
        blocker = sqlite3.connect(self.file, isolation_level=None)
        self.addCleanup(blocker.close)

        async def talk():
            async with Client(build(memory, "claude")) as c:
                async def find():
                    reply = await c.call_tool("find", {"words": "fee"})
                    self.assertTrue(reply.is_error)
                    return reply.content[0].text
                blocker.execute("begin immediate")
                busy = await find()
                blocker.execute("rollback")
                self.owner("remove", "claude")
                return busy, await find()

        busy, removed = asyncio.run(talk())
        self.assertEqual(busy, "Not done. Memory is busy. Try again.")
        self.assertEqual(removed, "Not done. claude has no access to this memory")

    def test_files_that_are_not_a_memory_are_left_alone(self):
        other = sqlite3.connect(self.file)
        other.execute("create table entry(id integer primary key, title text)")
        other.commit()
        other.close()
        before = Path(self.file).read_bytes()
        self.assertIn("belongs to another program", self.owner("init", ok=False))
        self.assertEqual(Path(self.file).read_bytes(), before)
        Path(self.file).write_text("Just some notes. " * 100)
        self.assertIn("belongs to another program", self.owner("held", ok=False))
        self.file += "/no/such.db"
        self.assertIn("no folder", self.owner("init", ok=False))

    @needs_mcp
    def test_a_claude_code_session_resumed_by_id_keeps_its_links(self):
        self.owner("init")
        self.owner("allow", "claude")
        fee = self.number(self.owner("add", "The fee is 4 dollars per order"))

        async def once(session, name, **arguments):
            async with self.client("claude", CLAUDE_CODE_SESSION_ID=session) as c:
                return (await c.call_tool(name, arguments)).content[0].text

        asyncio.run(once("a", "open", number=fee))
        same = self.number(asyncio.run(once("a", "add", text="Quote at 4")))
        other = self.number(asyncio.run(once("b", "add", text="Unrelated")))
        self.assertEqual(self.rests_on(same), f"#{fee}")
        self.assertEqual(self.rests_on(other), "nothing")

    @needs_mcp
    def test_claude_has_to_open_its_own_correction_because_calls_may_overlap(self):
        self.owner("connect")

        async def talk():
            async with self.client("claude") as c:
                async def call(name, **arguments):
                    return (await c.call_tool(name, arguments)).content[0].text
                four = self.number(await call("add", text="The fee is 4"))
                await call("open", number=four)
                five = self.number(await call("add", text="The fee is 5", replaces=[four]))
                late = await call("add", text="Quote at 4")
                self.assertIn("This is on hold", late)
                await call("open", number=five)
                quote = await call("add", text="Quote at 5", replaces=[self.number(late)])
                self.assertNotIn("on hold", quote)
                self.assertIn("This is on hold", await call("add", text="Quote at 4"))

        asyncio.run(talk())

    @needs_mcp
    def test_connect_prints_settings_that_work(self):
        from mcp import Client, StdioServerParameters
        from mcp.client.stdio import stdio_client

        said = self.owner("connect")
        self.assertIn("claude mcp add --scope user memory -- ", said)
        server = json.loads(said[said.index("{"):])["mcpServers"]["memory"]

        async def tools():
            # Started from a folder it does not know, which holds a file named like one it uses.
            (Path(self.file).parent / "json.py").write_text("raise SystemExit('wrong file')")
            async with Client(stdio_client(StdioServerParameters(
                    **server, cwd=os.path.dirname(self.file), env={"PYTHONPATH": str(HOME)}))) as c:
                return (await c.list_tools()).tools

        found = asyncio.run(tools())
        self.assertEqual([t.name for t in found if t.annotations.read_only_hint], ["find", "open"])
        self.assertEqual([t.input_schema for t in found], [t["input_schema"] for t in TOOLS])
        self.owner("allow", "claude", "plan")
        self.owner("connect")       # again, without taking away what it has
        self.owner("add", "Plan: 2 shipments", "--label", "plan")
        memory = Memory(self.file)
        self.addCleanup(memory.close)
        self.assertIn("Plan", memory.session("claude").find("shipments")[0].text)

    @needs_mcp
    def test_two_assistants_over_mcp(self):
        self.owner("init")
        self.owner("allow", "agent", "supplier")
        self.owner("allow", "scheduler")
        fee = self.number(self.owner("add", "The fee is 4 dollars per order", "--label", "supplier"))

        async def talk():
            async def call(c, name, **arguments):
                return (await c.call_tool(name, arguments)).content[0].text

            async with self.client("agent") as agent, self.client("scheduler") as scheduler:
                tools = (await agent.list_tools()).tools
                self.assertEqual([t.name for t in tools], ["find", "open", "add", "withdraw"])
                self.assertIn("Nothing in it is ever edited", agent.instructions)
                self.assertIn(f"#{fee}", await call(agent, "find", words="fee"))
                self.assertIn("4 dollars per order", await call(agent, "open", number=fee))
                draft = self.number(await call(agent, "add", text="Quote at 4 dollars"))
                self.assertIn("Nothing found", await call(scheduler, "find", words="fee quote"))
                self.assertIn("There is no entry", await call(scheduler, "open", number=draft))
                self.owner("add", "The fee is 4 per shipment", "--replaces", fee)
                self.assertIn("on hold", await call(agent, "open", number=draft))

        asyncio.run(talk())


if __name__ == "__main__":
    unittest.main()
