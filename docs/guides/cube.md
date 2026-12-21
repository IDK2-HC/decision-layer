# Connect Cube

Use your own Cube connection with a local Decision Layer project. You need a
running Cube REST API and credentials approved by its operator.

## 1. Create a local project

Activate the Python environment where Decision Layer is installed, then run:

```bash
decision-layer init my_team --with-example-methods
cd my_team
```

This copies editable starter Methods, including the metric lookup and drilldown
Skills. Keep this project separate from the demo directory.

## 2. Configure the connection

The following setup is for **one trusted operator on their own computer**.
It uses a service identity signed with the Cube API secret. Replace the URL,
secret and groups with values approved for your Cube deployment. Everyone using
this local runtime would share that identity; for user-specific access, use a
shared deployment with application login and [MCP OAuth](mcp.md).

```bash
export CUBE_API_URL="https://your-cube.example/cubejs-api/v1"
export CUBE_API_SECRET="REPLACE_WITH_OPERATOR_APPROVED_SECRET"
export CUBE_SERVICE_GROUPS="REPLACE_WITH_APPROVED_GROUPS"
export CUBE_AUTH_METHOD="api_secret"
export DL_DEPLOYMENT_MODE="local"
export DL_ALLOW_SERVICE_CREDENTIALS="true"
```

These commands apply to the current terminal. Decision Layer does not
automatically load a project's `.env` file. Keep real credentials outside Git.

| Cube location | Example API URL |
|---|---|
| Your computer | `http://127.0.0.1:4000/cubejs-api/v1` |
| Remote server | `https://your-cube.example/cubejs-api/v1` |
| Decision Layer runs in Docker | `http://host.docker.internal:4000/cubejs-api/v1` |

The URL must be reachable from the Decision Layer server. This example assumes
Cube accepts API-secret-signed service tokens. If your Cube uses custom
authentication, have its operator configure the corresponding identity flow.

## 3. Enable local MCP access and start

Create a private Agent token once. Repeating this block keeps the existing token:

```bash
python - <<'PY'
import os
import secrets
from pathlib import Path

path = Path(".decision-layer/mcp-token")
path.parent.mkdir(mode=0o700, exist_ok=True)
if not path.exists():
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w") as stream:
        stream.write(secrets.token_urlsafe(32) + "\n")
PY
```

Run that block from the project directory, then in the same terminal:

```bash
export DL_LOCAL_MCP_TOKEN_FILE="$PWD/.decision-layer/mcp-token"
export DL_API_URL="http://127.0.0.1:8000"
export DL_WEB_URL="$DL_API_URL/ui"
decision-layer serve
```

Open `http://127.0.0.1:8000/ui/sources` to inspect the configured connection
and **Metrics** to confirm the visible measures and dimensions. The connection
comes from server settings, so its fields are read-only; no UI save is needed.

Keep the server running. In a second terminal, activate the same Python
environment and use the absolute token-file path and API URL above to
[connect your AI client](mcp.md). Ask it to list the visible metrics and Methods,
then query a metric with an explicit period.

If port 8000 is occupied by the demo, stop that demo with `Ctrl+C`, or use
`decision-layer serve --port 8001` and change both URLs to port 8001.

## Python calculations and shared deployments

Local calculation tests (`decision-layer test`) need no Cube or worker.
Running or registering a Python Method against governed data additionally
requires an operator-configured isolated worker and `DL_ISOLATION_SOCKET`.
`serve` does not start that worker. The [packaged demo](quickstart.md) includes
one for practice. Query Skills can use the Cube connection above without it.

For shared deployments, configure application login, user-specific Cube
permissions and worker isolation before exposing the server. Do not enable
the local service-identity setup for other users.

Set `DL_CUBE_STUDIO_URL` to the browser address of Cube Playground or Heartcube Studio to show **Open semantic layer** in Sources and Metrics. Local deployments accept loopback HTTP addresses. Shared deployments use HTTPS and show the shortcut to signed-in platform administrators. Studio handles its own sign-in.

## Troubleshoot

- **Connection refused**: check the API URL, port and network from the server.
- **401 or 403 querying metrics**: check the Cube secret, approved groups and
  `DL_ALLOW_SERVICE_CREDENTIALS` setting.
- **Source settings locked / `SOURCE_ADMIN_REQUIRED`**: environment-based
  connections are inspected, not saved in Web. Optional UI editing requires
  `DL_SOURCE_ADMIN_TOKEN` and endpoint approval through
  `DL_SOURCE_ALLOWED_URLS`. Saving a secret also requires a stable
  `DL_SOURCE_CONFIG_KEY`. Environment-fixed values remain read-only.
- **MCP returns 404**: set `DL_LOCAL_MCP_TOKEN_FILE` in the server terminal
  before starting `serve`. The client must use the same file.
- **MCP returns 401**: check the token-file path and owner-only file permissions.
- **Python worker unavailable**: configure `DL_ISOLATION_SOCKET` or use the
  packaged demo to practice Python execution.
- **Missing metric**: check Cube model definitions and access policies.

See [.env.example](https://github.com/IDK2-HC/decision-layer/blob/main/.env.example)
for the supported settings. Continue by [creating a Recipe](authoring.md).
