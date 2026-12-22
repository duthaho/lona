"""Real official MCP client interoperability; optional test-only SDK, loopback IO.

Run: PYTHONPATH=apps/brain:apps/brain/tests uv run --with mcp==1.26.0 --with pyyaml --with fsrs python tests/brain_mcp_client_test.py
"""

import asyncio
import json
import tempfile
import threading
from pathlib import Path

from brain.mcp import server
from brain.mcp_token import generate
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from test_mcp import fixture


async def check(url, token):
    import httpx

    async with (
        httpx.AsyncClient(headers={"Authorization": "Bearer " + token}) as http,
        streamable_http_client(url, http_client=http) as (read, write, _),
        ClientSession(read, write) as session,
    ):
        initialized = await session.initialize()
        assert initialized.serverInfo.name == "growth-brain"
        discovered = await session.list_tools()
        assert {tool.name for tool in discovered.tools} == {
            "brain_search",
            "brain_read_page",
            "brain_list_skills",
            "brain_list_evidence",
        }
        for name, args in [
            ("brain_search", {"query": "retrieval"}),
            ("brain_read_page", {"slug": "retrieval"}),
            ("brain_list_skills", {}),
            ("brain_list_evidence", {}),
        ]:
            result = await session.call_tool(name, args)
            assert not result.isError
            data = json.loads(result.content[0].text)
            assert data["untrusted_content"] is True
        await session.send_ping()


with tempfile.TemporaryDirectory() as directory:
    root = Path(directory)
    store = fixture(root)
    token = generate(root)
    httpd = server(root, port=0)
    thread = threading.Thread(target=httpd.serve_forever)
    thread.start()
    try:
        asyncio.run(check(f"http://127.0.0.1:{httpd.server_port}/mcp", token))
    finally:
        httpd.shutdown()
        thread.join()
        httpd.server_close()
        store.close()
print("Official MCP client: initialize, discovery, four tools, ping PASS")
