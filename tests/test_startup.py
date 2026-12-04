"""Start the server over stdio and check that it lists its tools.

Offline: no request is sent to the API. Runs on mcp 1.x and 2.x.
"""

import json
import os
import pathlib
import select
import subprocess
import sys
import time
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
EXPECTED_TOOLS = ['worldcat_export_bibtex', 'worldcat_export_ris', 'worldcat_get_citations', 'worldcat_get_editions', 'worldcat_get_record', 'worldcat_search', 'worldcat_search_by_subject']
COMMANDS = [['server.py']]
ENV = {'WORLDCAT_API_KEY': 'test', 'WORLDCAT_API_SECRET': 'test'}


def list_tools(command):
    env = dict(os.environ, **ENV)
    env["PYTHONPATH"] = str(ROOT / "src")
    proc = subprocess.Popen(
        [sys.executable, *command],
        cwd=ROOT,
        env=env,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )

    def send(message):
        proc.stdin.write(json.dumps(message) + "\n")
        proc.stdin.flush()

    def reply(request_id, timeout=30):
        deadline = time.time() + timeout
        while time.time() < deadline:
            if select.select([proc.stdout], [], [], 0.5)[0]:
                line = proc.stdout.readline()
                if not line:
                    break
                try:
                    message = json.loads(line)
                except ValueError:
                    continue
                if message.get("id") == request_id:
                    return message
            elif proc.poll() is not None:
                break
        proc.kill()
        raise AssertionError("no reply from the server:\n" + proc.stderr.read()[-2000:])

    try:
        send({
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2025-06-18",
                "capabilities": {},
                "clientInfo": {"name": "startup-test", "version": "0"},
            },
        })
        reply(1)
        send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        send({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
        return sorted(tool["name"] for tool in reply(2)["result"]["tools"])
    finally:
        proc.kill()
        proc.communicate()


class StartupTest(unittest.TestCase):
    def test_lists_its_tools(self):
        for command in COMMANDS:
            with self.subTest(command=command):
                self.assertEqual(list_tools(command), EXPECTED_TOOLS)


if __name__ == "__main__":
    unittest.main()
