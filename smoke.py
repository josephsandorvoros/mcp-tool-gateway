"""Run against the unmodified example stack with uv run smoke.py."""
# /// script
# dependencies = ["mcp==1.30.0", "httpx"]
# ///

import asyncio
import json
import os

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client

BASE = f"http://{os.environ.get('CLIENT_IP', '127.0.0.1')}:18080/mcp"
ADMIN = "http://127.0.0.1:18081/mcp/gateway/admin/upstreams"


async def check_admin(client: ClientSession) -> None:
    entry = {"name": "temporary", "url": "http://demo:8000/mcp"}
    for bad in ({"name": "demo"}, {"url": "http://user@example.org/mcp"}, {"url": "http://demo/mcp?key=test"}):
        assert (await client.call_tool("register_server", {**entry, **bad})).isError
    assert (await client.call_tool("remove_server", {"name": "demo"})).isError
    added = await client.call_tool("register_server", entry)
    assert not added.isError, added
    try:
        assert (await client.call_tool("register_server", entry)).isError
        status = await client.call_tool("refresh_catalog", {})
        assert not status.isError and "1 tools [runtime]" in status.content[0].text, status
        result = await client.call_tool("search_tools", {"query": "temporary"})
        assert "temporary/add" in result.content[0].text, result
    finally:
        removed = await client.call_tool("remove_server", {"name": "temporary"})
        assert not removed.isError, removed
    status = await client.call_tool("list_servers", {})
    assert not status.isError and "temporary" not in status.content[0].text, status


async def check(route: str) -> None:
    async with streamablehttp_client(f"{BASE}/{route}") as (read, write, _):
        async with ClientSession(read, write) as client:
            await client.initialize()
            tools = {t.name for t in (await client.list_tools()).tools}
            args = {"a": 2, "b": 3}
            if route == "demo":
                assert tools == {"add"}, tools
                result = await client.call_tool("add", args)
            else:
                expected = {"search_tools", "describe_tools", "call_tool", "list_servers"}
                if os.environ.get("ENABLE_ADMIN_TOOLS") == "true":
                    expected.update({"register_server", "remove_server", "refresh_catalog"})
                    await check_admin(client)
                assert tools == expected, tools
                search = await client.call_tool("search_tools", {"query": "add"})
                assert "demo/add" in search.content[0].text, search
                desc = await client.call_tool("describe_tools", {"names": ["demo/add"]})
                schema = json.loads(desc.content[0].text)["input_schema"]
                assert set(schema["required"]) == {"a", "b"}, schema
                result = await client.call_tool("call_tool", {"name": "demo/add", "arguments": args})
            assert not result.isError and result.content[0].text == "5", result


async def main() -> None:
    async with httpx.AsyncClient(transport=httpx.AsyncHTTPTransport(retries=4)) as http:
        (await http.get(ADMIN)).raise_for_status()
        assert (await http.get(f"{BASE}/gateway/admin/upstreams")).status_code == 404
        assert (await http.get(ADMIN, headers={"Origin": "https://example.org"})).status_code == 403
        entry = {"name": "second", "url": "http://demo:8000/mcp", "force_refresh": True}
        assert (await http.post(ADMIN, json={**entry, "name": 123})).status_code == 400
        response = await http.post(ADMIN, json=entry)
        response.raise_for_status()
        try:
            servers = (await http.get(ADMIN)).raise_for_status().json()["upstreams"]
            assert any(s["name"] == "second" and s["tools"] == 1 for s in servers), servers
            assert (await http.post(ADMIN, json={**entry, "name": "demo"})).status_code == 400
        finally:
            (await http.delete(f"{ADMIN}/second")).raise_for_status()
        assert (await http.delete(f"{ADMIN}/second")).status_code == 404
    await check("demo")
    await check("gateway")
    print("Passed: registry, routing, discovery, schema and 2 + 3 = 5")


if __name__ == "__main__":
    asyncio.run(main())
