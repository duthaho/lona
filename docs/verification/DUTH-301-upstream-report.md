# Draft: preserve secret references in authenticated dashboard config responses

**Status: draft only, not submitted.** duthaho will approve or submit this report.
All values below are intentionally fake, not credentials or test canaries.

## Environment

Hermes Agent v1.1.0, official `nousresearch/hermes-agent:v1.1.0` image. Dashboard
uses its normal authenticated owner session. MCP config uses the supported
command secret source and an Authorization environment reference.

## Minimal reproduction

In an isolated fixture, configure a command helper that emits:

```text
DEMO_MCP_TOKEN=FAKE_ONLY
```

Configure an enabled HTTP MCP server with a dummy local URL and this header:

```yaml
mcp_servers:
  demo:
    url: http://127.0.0.1:18771/mcp
    enabled: true
    headers:
      Authorization: "Bearer ${DEMO_MCP_TOKEN}"
secrets:
  command:
    enabled: true
    command: "printf 'DEMO_MCP_TOKEN=FAKE_ONLY\n'"
```

Start the dashboard locally, authenticate normally, and request `GET /api/config`.
Inspect `mcp_servers.demo.headers.Authorization` in memory without logging real
credentials. It contains `Bearer FAKE_ONLY` instead of the saved
reference. The server need not be reachable for config serialization to reproduce.

Send the same config object unchanged to `PUT /api/config` using the normal
`{"config": <object>}` request shape. In v1.1.0 the saved YAML correctly retains
`Bearer ${DEMO_MCP_TOKEN}`. The round-trip preservation should be kept.
Unauthenticated GET correctly returns 401 in our pinned-image fixture.

## Expected behavior and scope

Return the saved MCP header references or a suitable secret preview in the generic
config response, resolving credentials only for the MCP transport. Preserve the
existing safe round-trip and owner authentication behavior.

Our deployment treats authenticated dashboard sessions as owner-equivalent since
explicit secret reveal already exists. This is an authenticated config-response
hardening request. We found no unauthenticated disclosure and no literal bearer
persistence in the native GET→PUT round-trip.

A minimal candidate serialization patch is retained alongside this report as
`DUTH-301-dashboard-config.patch`. It is not installed in our deployment or sent
upstream. Before proposing a change, broader config/header-shape compatibility
and UI save behavior should be reviewed by upstream maintainers.
