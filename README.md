# MCP Tool Gateway

Give a local AI assistant one Model Context Protocol (MCP) endpoint instead of
configuring every server in every client. The assistant gets **four tools** up
front, even if your servers offer hundreds. It can search by keyword, inspect
the arguments for a particular tool, then ask the gateway to run it.

This is useful when tool definitions compete with your conversation for a
small context window. It works with a tool-capable model and an MCP client
that supports **Streamable HTTP**. It doesn't run an LLM, require embeddings,
or manage the lifecycle of your containers.

```text
Local AI client -> Caddy :18080
                   |-- /mcp/gateway -> Python gateway -> registered MCP servers
                   `-- /mcp/demo    -> calculator directly (optional)

Operator        -> Caddy :18081 -> gateway admin API -> registry volume
```

## Try it without credentials

Install Docker with Compose v2 or newer. The first build downloads images and
Python packages. The included calculator runs locally; no cloud API is needed.

```sh
git clone https://github.com/josephsandorvoros/mcp-tool-gateway.git
cd mcp-tool-gateway
cp .env.example .env
docker compose up -d --build --wait
curl -fsS http://127.0.0.1:18081/mcp/gateway/admin/upstreams
```

Expect `demo` with `tools: 1` and `error: null`. If Caddy is still starting,
retry the last command. With [uv](https://docs.astral.sh/uv/) installed,
`uv run smoke.py` checks both routes, adds and removes a temporary registration
named `second`, and verifies that **2 + 3 = 5** through MCP.

Add **only** `http://127.0.0.1:18080/mcp/gateway` as a Streamable HTTP server
in your client. For example, in VS Code's `mcp.json`:

```json
{
  "servers": {
    "local-tools": {
      "type": "http",
      "url": "http://127.0.0.1:18080/mcp/gateway"
    }
  }
}
```

Start the server in your client and try this prompt:

> Find the calculator using search_tools. Inspect its schema with describe_tools,
> then use call_tool to add 2 and 3. Tell me which tool ran and what it returned.

## What lazy loading means

When the client lists tools, the gateway advertises only the four below.
The first invocation builds a catalog by asking **all** registered servers
for their tool lists in parallel. Full schemas live in the gateway's memory,
not in the initial client tool list. This saves prompt space at the cost of
extra discovery calls. It does **not** start containers on demand.

| Gateway tool | Example arguments | Result |
| --- | --- | --- |
| `list_servers` | `{}` | Server names, URLs, tool counts and errors |
| `search_tools` | `{"query":"add","limit":5}` | Ranked names and short descriptions, such as `demo/add` |
| `describe_tools` | `{"names":["demo/add"]}` | Input schema requiring integers `a` and `b` |
| `call_tool` | `{"name":"demo/add","arguments":{"a":2,"b":3}}` | The gateway calls `add` on `demo` and returns `5` |

Use `server/tool` to avoid collisions. Search ranks keyword matches in tool
names, descriptions and server names. It returns 15 matches by default, up to
50. Describe accepts up to 20 names. Calls open a new upstream session and
return text capped at 8,000 characters; don't rely on binary or structured
results passing through unchanged.

`CATALOG_TTL=300` means the next request after five minutes refreshes the
catalog, not that a timer polls servers. A failed upstream appears with an
error and its tools drop out until a successful refresh. Results of actual
tool calls are never cached.

## Manage servers

The gateway registers **existing** Streamable HTTP endpoints. Start each
server separately or add it as a service in [compose.yaml](compose.yaml).
On the same Compose network, use the service name and container port, not
`localhost` (which refers to the gateway itself). A stdio-only server needs
a bridge that exposes Streamable HTTP.

### Permanent configuration

Edit `.env` using the format in [.env.example](.env.example). For example,
if you also run an `inventory` service listening on port 9000:

```dotenv
MCP_UPSTREAMS=demo=http://demo:8000/mcp,inventory=http://inventory:9000/mcp
CATALOG_TTL=300
HEADERS_inventory='{"Authorization":"Bearer REPLACE_ME"}'
```

Omit the header if not needed. Apply changes with `docker compose up -d --wait`.
To remove a configured server, delete its pair and headers and run the same
command. To retire the calculator, also remove its service, the gateway's
`depends_on` entry and the direct demo route in [Caddyfile.example](Caddyfile.example).

### Runtime registration without a redeploy

Try a second name for the calculator, then substitute your own server URL:

```sh
admin=http://127.0.0.1:18081/mcp/gateway/admin/upstreams
curl -fsS -H 'Content-Type: application/json' "$admin" \
  -d '{"name":"extra","url":"http://demo:8000/mcp","force_refresh":true}'
curl -fsS "$admin"
curl -fsS -X DELETE "$admin/extra"
```

Use lowercase letters, digits, `_` or `-`, starting with a letter or digit.
Choose a unique name. Environment entries and `HEADERS_` names are reserved;
remove a runtime entry before moving it to `.env`. To change a runtime URL,
delete and re-add it. `force_refresh` indexes tools immediately; otherwise
they appear on the next catalog rebuild. Check `error` after adding: registration
alone doesn't prove the server is reachable.

The `registry` volume stores runtime entries in `/data/upstreams.json`,
including any optional `headers` object **in plaintext**. Protect it and
its backups. Prefer a permanent entry with credentials in an untracked `.env`
over putting secrets in shell history. Never embed credentials in URLs:
`list_servers` exposes them to clients.

## Route requests safely

- **Gateway:** Caddy rewrites `/mcp/gateway` to `/mcp`. The gateway chooses
  an upstream by name and connects directly, bypassing Caddy. It uses that
  server's configured headers, not the client's credentials.
- **Direct:** `/mcp/demo` goes straight to the calculator's `/mcp`. Use this
  for clients that need native schemas or full results. To add another direct
  path, copy that `handle` block, change its path and destination, and check
  the server's Host requirements. Restart Caddy with `docker compose restart caddy`.
  No Caddy edit is needed for gateway-only registrations.
- **Admin:** port `18081` is for operators, not models. Anyone with access can
  change where the gateway sends requests. Keep it private.

**There is no built-in authentication or per-user permission system.** Both
ports bind to host loopback only. Use a trusted host and Docker network;
containers on that network can also reach the gateway directly. Give upstream
accounts the minimum permissions needed. Every connected client can invoke
all registered tools, including writes if the upstream allows them.

For an AI client on another machine, a local SSH tunnel keeps the defaults:

```sh
ssh -N -L 18080:127.0.0.1:18080 user@docker-host.example.org
```

Use the same loopback URL on the client. Don't expose these listeners to the
internet. If deploying behind another proxy, require TLS and authentication,
keep admin separate, update Caddy's host matchers and set `GATEWAY_ALLOWED_HOSTS`
to the exact additional comma-separated Host values (including ports) accepted
by the gateway. A Host allowlist is not authentication.

## Troubleshooting and shutdown

```sh
docker compose ps
docker compose logs --tail=50 gateway caddy demo
docker compose down
```

`down` keeps the registry. Adding `-v` deletes the saved registrations.
For missing tools, check the admin list, URL, network, credentials and cache
age. For `Invalid Host header`, check the proxy Host against the receiving
server's allowlist. For a port collision, change the host port in Compose
and the matching client URL. A browser GET to an MCP route is not a tool
call; use the smoke test or an MCP client instead.

## License

[MIT](LICENSE). You can use, modify and share the gateway, including commercially.
Keep the copyright and permission notices with copies or substantial portions.
