"""What WorldCat's tools say when WorldCat does not answer or the connection drops. Offline: no request is sent."""

import pathlib
import sys
import unittest
from unittest import mock

import httpx

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from worldcat_mcp_server import server  # noqa: E402

TIMED_OUT = "Error: WorldCat did not answer in time. Try again shortly."
TOOLS = {
    "worldcat_search": ("jazz",),
    "worldcat_get_record": ("1234",),
    "worldcat_get_editions": ("1234",),
    "worldcat_get_citations": ("1234",),
    "worldcat_search_by_subject": ("Jazz",),
}


def failing(failure):
    """httpx.AsyncClient, with every request ending in the given failure."""
    real_client = httpx.AsyncClient

    def fail(request):
        raise failure

    return lambda **kwargs: real_client(transport=httpx.MockTransport(fail), **kwargs)


class FailuresTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        # With a token at hand, the request for records is what fails
        patch = mock.patch.object(server, "_access_token", "canned-token")
        patch.start()
        self.addCleanup(patch.stop)

    async def replies(self, failure):
        """What each tool says when its request fails this way."""
        with mock.patch.object(server.httpx, "AsyncClient", failing(failure)):
            return {name: await getattr(server, name)(*args) for name, args in TOOLS.items()}

    async def test_a_timeout_is_explained(self):
        # httpx raises these without a message
        for failure in (httpx.ReadTimeout(""), httpx.ConnectTimeout("")):
            for name, reply in (await self.replies(failure)).items():
                with self.subTest(tool=name, failure=type(failure).__name__):
                    self.assertEqual(reply, TIMED_OUT)

    async def test_a_failure_without_a_message_is_named(self):
        for name, reply in (await self.replies(httpx.ReadError(""))).items():
            with self.subTest(tool=name):
                self.assertEqual(reply, "Error: ReadError")

    async def test_a_failure_with_a_message_keeps_it(self):
        for name, reply in (await self.replies(httpx.ConnectError("no route to host"))).items():
            with self.subTest(tool=name):
                self.assertEqual(reply, "Error: no route to host")

    async def test_a_timeout_while_getting_a_token_is_explained(self):
        with mock.patch.object(server, "_access_token", ""):
            for name, reply in (await self.replies(httpx.ReadTimeout(""))).items():
                with self.subTest(tool=name):
                    self.assertEqual(reply, TIMED_OUT)


if __name__ == "__main__":
    unittest.main()
