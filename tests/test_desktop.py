import asyncio
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tokenforge.server import load_policy, run_task

try:
    import mcp
    import tomlkit
except ImportError:
    mcp = None


@unittest.skipIf(mcp is None, "Install the desktop extra")
class DesktopTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.policy = {"workspace": str(self.root), "commands": {
            "echo": [sys.executable, "-c", "import sys;print('hello');print('failure',file=sys.stderr);sys.exit(7)"],
            "wait": [sys.executable, "-c", "import time;time.sleep(5)"],
            "large": [sys.executable, "-c", "import sys;sys.stdout.write('x'*3000000)"],
        }, "allow_raw": True, "timeout_seconds": 1}
        self.path = self.root / "policy.json"
        self.path.write_text(json.dumps(self.policy), encoding="utf-8")
        env = patch.dict(os.environ, TOKENFORGE_HOME=str(self.root / "state"))
        env.start()
        self.addCleanup(env.stop)

    def test_permissions_failure_timeout_and_overflow(self):
        self.assertEqual(load_policy(self.path), {**self.policy, "workspace": str(self.root.resolve())})
        with self.assertRaises(ValueError):
            run_task(self.policy, "arbitrary")
        with self.assertRaises(ValueError):
            run_task({**self.policy, "allow_raw": False}, "echo", True)
        result = run_task(self.policy, "echo")
        self.assertEqual(result["exit_code"], 7)
        self.assertIn("failure", result["stderr"]["data"])
        with self.assertRaises(TimeoutError):
            run_task(self.policy, "wait")
        with self.assertRaises(OverflowError):
            run_task(self.policy, "large")

    def test_preserves_configuration_and_refuses_conflicts(self):
        from tokenforge.desktop import install
        for agent, initial in (("codex", '# existing comment\nmodel="example"\n'),
                               ("claude", '{"preferences":{"theme":"dark"}}')):
            destination = self.root / agent
            destination.write_text(initial, encoding="utf-8")
            self.assertEqual(install(agent, self.path, destination), "installed")
            saved = destination.read_bytes()
            self.assertEqual(install(agent, self.path, destination), "already installed")
            self.assertEqual(destination.read_bytes(), saved)
            other = self.root / "other.json"
            other.write_bytes(self.path.read_bytes())
            with self.assertRaises(ValueError):
                install(agent, other, destination)
            self.assertEqual(destination.read_bytes(), saved)
            self.assertIn("existing comment" if agent == "codex" else "dark", saved.decode())

    def test_real_stdio_protocol_and_recall(self):
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client

        from tokenforge.session import session
        from tokenforge.storage import retain_raw
        sid = session("start", root=self.root)["id"]
        foreign = retain_raw(b"private", b"", 0, root=self.root.parent)
        (self.root / "a.py").write_text("def a():\n    password = 'never_return'\n")
        self.policy.update(allow_inspect=True, redact=True)
        git = shutil.which("git")
        if git:
            subprocess.run([git, "init", "-q"], cwd=self.root, check=True)
            subprocess.run([git, "add", "a.py"], cwd=self.root, check=True)
            self.policy["git_executable"] = git
        self.path.write_text(json.dumps(self.policy))
        async def verify():
            params = StdioServerParameters(command=sys.executable,
                args=["-m", "tokenforge", "serve", "--policy", str(self.path)],
                env={**os.environ})
            async with stdio_client(params) as (read, write):
                async with ClientSession(read, write) as client:
                    await client.initialize()
                    tools = await client.list_tools()
                    self.assertEqual({tool.name for tool in tools.tools},
                        {"tokenforge_run", "tokenforge_recall", "tokenforge_stats",
                         "tokenforge_session_stats", "tokenforge_inspect_file", "tokenforge_file_outline",
                         "tokenforge_get_symbol", "tokenforge_diff_summary", "tokenforge_get_diff_hunk",
                         "tokenforge_check_freshness"})
                    for name, args in (("inspect_file", {"path": "a.py"}), ("file_outline", {"path": "a.py"}),
                                       ("get_symbol", {"path": "a.py", "symbol": "a"}),
                                       ("check_freshness", {"path": "a.py", "session_id": sid}),
                                       ("session_stats", {"session_id": sid})):
                        call = await client.call_tool("tokenforge_" + name, args)
                        self.assertFalse(call.isError, call.content)
                        self.assertNotIn("never_return", call.content[0].text)
                    if git:
                        for name, args in (("diff_summary", {"staged": True}),
                                           ("get_diff_hunk", {"path": "a.py", "hunk": 1, "staged": True})):
                            call = await client.call_tool("tokenforge_" + name, args)
                            self.assertFalse(call.isError, call.content)
                            self.assertNotIn("never_return", call.content[0].text)
                    for name, args in (("inspect_file", {"path": "../a.py"}),
                                       ("diff_summary", {"path": "../a.py"}), ("get_diff_hunk", {"path": "a.py", "hunk": 1}),
                                       ("recall", {"capture_id": foreign})):
                        self.assertTrue((await client.call_tool("tokenforge_" + name, args)).isError)
                    result = await client.call_tool("tokenforge_run", {"task": "echo", "keep_raw": True})
                    self.assertTrue(result.isError)
                    payload = json.loads(result.content[0].text)
                    replay = await client.call_tool("tokenforge_recall", {"capture_id": payload["capture_id"]})
                    recalled = json.loads(replay.content[0].text)
                    self.assertEqual(recalled["stdout"], payload["stdout"])
                    self.assertEqual(recalled["stderr"], payload["stderr"])
                    self.assertEqual(recalled["exit_code"], 7)
                    stats = await client.call_tool("tokenforge_stats", {})
                    self.assertEqual(json.loads(stats.content[0].text)["runs"], 1)
                    denied = await client.call_tool("tokenforge_run", {"task": "unknown"})
                    self.assertTrue(denied.isError)
        asyncio.run(verify())
