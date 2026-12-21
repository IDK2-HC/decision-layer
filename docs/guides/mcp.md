# Connect AI tools

Decision Layer exposes 22 MCP tools.

For a single aggregate, use `query_cube` with the original question, catalog measures, an explicit date range and optional dimensions and filters. It opens and completes a Run directly. Open the returned Run link to review the request, result and compiled SQL.

For a **shared deployment**, connect to its HTTPS `/mcp` URL with OAuth:

```bash
codex mcp add decision-layer-shared --url "https://YOUR-DL-DOMAIN/mcp"
codex mcp login decision-layer-shared
```

Or register the HTTP URL in an OAuth-capable MCP client, including Claude's remote
connector. Sign in through the deployment's identity provider and approve the
client shown by Decision Layer. A manual token is not required. The operator must
approve the client's callback host in `DL_MCP_REDIRECT_HOSTS`.

Access tokens last one hour by default; this release does not issue refresh tokens,
so reconnect/sign in after expiry. Without directory integration, existing tokens
keep their granted role until expiry or revocation. With authentik directory
integration, each request rechecks current active status and group memberships.
`/auth/tokens` lists the owner's connections/tokens and can
revoke them. PATs remain an optional alternative for clients with bearer headers.
MCP tokens are separate from Cube query tokens. The steps below describe local
stdio connections.

For shared deployments, `get_my_permissions` returns the
signed-in account's spaces and roles. `get_recipe(from_run=run_id)` reads an editable
candidate. `save_recipe(recipe=...)` activates it in a space the caller manages.
The console's account preview never changes
the MCP caller or permits querying as another person.

## Local demo or project

Keep [`decision-layer demo`](quickstart.md) running. Open another terminal in the
Python environment used for installation. Copy the `DL_API_URL` and
`DL_LOCAL_MCP_TOKEN_FILE` values printed by the launcher. The second value is
the absolute path to a private token file.

```bash
export DL_API_URL="http://127.0.0.1:8000"
export DL_LOCAL_MCP_TOKEN_FILE="/absolute/demo/project/.decision-layer/mcp-token"
```

Replace the sample values with the printed values. Register your chosen client
below. The console shows the saved execution plan and completed Run evidence.
Start or continue an analysis from the connected client.

For your own Cube project, keep `decision-layer serve` running with the
[local connection settings](cube.md). Use that server's API URL and private
token-file path below; a demo token does not connect to a separate project.

## Codex

```bash
codex mcp add decision-layer \
  --env DL_API_URL="$DL_API_URL" \
  --env DL_LOCAL_MCP_TOKEN_FILE="$DL_LOCAL_MCP_TOKEN_FILE" \
  -- "$(command -v decision-layer-mcp)"
codex mcp list
```

## Claude Code

```bash
claude mcp add --scope user --transport stdio decision-layer \
  --env DL_API_URL="$DL_API_URL" \
  --env DL_LOCAL_MCP_TOKEN_FILE="$DL_LOCAL_MCP_TOKEN_FILE" \
  -- "$(command -v decision-layer-mcp)"
claude mcp list
```

## Claude Desktop

Open **Settings → Developer → Edit Config**. First, find the executable:

```bash
which decision-layer-mcp
```

Replace `command` with that path and add the entry to your existing `mcpServers`:

```json
{
  "mcpServers": {
    "decision-layer": {
      "command": "/absolute/path/decision-layer-mcp",
      "env": {
        "DL_API_URL": "http://127.0.0.1:8000",
        "DL_LOCAL_MCP_TOKEN_FILE": "/absolute/demo/project/.decision-layer/mcp-token"
      }
    }
  }
}
```

Save, fully quit the app and reopen it.

A Streamable HTTP client that supports explicit bearer authentication can
connect directly to `$DL_API_URL/mcp` using the contents of the local token
file. Keep the token in the client's credential configuration.

## Ask a question

Check the connection:

> Show the available metrics and analysis methods.

Then try the sample:

> Run the Complete Journey campaign tutorial for Campaign 8. Show the evidence behind the observed difference.

AI selects a Method and data; Decision Layer queries and calculates. Open the Run link in the answer to inspect results and queries.
See [the Python Method example](../tutorials/write-your-method.md) for tool requests and responses.

## Connection settings

If you change the demo port or project, copy the launcher’s updated values.

| Variable | Purpose |
|---|---|
| `DL_API_URL` | Local Decision Layer origin for the stdio client |
| `DL_LOCAL_MCP_TOKEN_FILE` | Private token file created by the demo launcher |
| `DL_LOCALE` | Server and MCP message language. Default: `ko`. Use `en` for English |

## Troubleshoot

- **`ENOENT`**: activate the virtual environment and check `which decision-layer-mcp`. Remove an incorrect Claude Code registration with `claude mcp remove --scope user decision-layer`, then reconnect.
- **API connection failed**: check that the demo is running and the port and token file path match its startup output.
- **Access error**: check authentication in [Connect Cube](cube.md).
- **No tools**: restart the AI client.
