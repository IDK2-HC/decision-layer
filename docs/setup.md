---
title: 에이전트용 데모 설치
description: 사용자 노트북에서 Decision Layer 0.1.4 데모를 시작하고 로컬 MCP를 연결합니다.
---

# 에이전트용 데모 설치

사용자가 이 문서 URL로 세팅을 요청하면, 아래 명령을 로컬 노트북에서 실행해 **Decision Layer 0.1.4 Complete Journey 데모**와 MCP를 준비하세요. 포트와 폴더는 직접 선택하고 완료 보고까지 진행합니다. 로컬 터미널을 사용할 수 없는 세션이면 사용자가 로컬 에이전트에서 다시 열 때까지 대기하세요.

## 1. Docker Desktop 설치 및 기동

macOS면 로컬 터미널에서, Windows면 먼저 로컬 PowerShell에서 실행합니다. `docker info`로 Docker Desktop Linux 엔진이 이미 응답하면 설치와 앱 기동을 건너뜁니다. Windows는 이어서 WSL 통합도 확인합니다.

### macOS

1. Docker Desktop이 없고 Homebrew가 있으면 `brew install --cask docker`를 실행합니다. 이전 cask 이름을 인식하지 않으면 현재 이름인 `brew install --cask docker-desktop`을 사용합니다. Homebrew가 없으면 [공식 Homebrew 설치](https://brew.sh/)를 시도하고 새 셸에서 다시 확인합니다. Homebrew 설치가 불가능하면 [기종별 공식 Docker Desktop DMG](https://docs.docker.com/desktop/setup/install/mac-install/)를 안내합니다. [Homebrew Docker Desktop cask](https://formulae.brew.sh/cask/docker-desktop)
2. Docker Desktop 엔진이 아직 응답하지 않을 때 아래 블록을 실행합니다. 현재 컨텍스트가 다른 엔진을 가리키면 데모 셸에서만 `DOCKER_CONTEXT=desktop-linux`를 내보낸 뒤 다시 확인합니다.

```bash
open -a Docker
for attempt in {1..36}; do
  if docker info --format '{{.OperatingSystem}} / {{.OSType}}' 2>/dev/null |
    grep -q '^Docker Desktop / linux$'; then
    break
  fi
  sleep 5
done
docker info --format '{{.OperatingSystem}} / {{.OSType}}' |
  grep -x 'Docker Desktop / linux'
```

### Windows

1. PowerShell에서 `wsl --list --verbose`를 실행합니다. Ubuntu 또는 사용할 배포판이 없으면 `wsl --install -d Ubuntu`를 시도합니다. 배포판이 VERSION 1이면 `wsl --set-version Ubuntu 2`를 실행합니다. 이름이 다르면 목록의 이름을 사용합니다. [WSL 설치 및 재부팅](https://learn.microsoft.com/windows/wsl/install)
2. Docker Desktop이 없으면 PowerShell에서 `winget install -e --id Docker.DockerDesktop`을 실행합니다. 설치 후 새 PowerShell에서 Docker CLI를 확인합니다. WinGet을 사용할 수 없으면 [공식 Windows 설치 프로그램](https://docs.docker.com/desktop/setup/install/windows-install/)을 사용합니다.
3. Docker Desktop 엔진이 아직 응답하지 않을 때 아래 블록을 실행합니다. Docker가 다른 위치에 설치됐다면 시작 메뉴의 Docker Desktop 실행 경로를 사용합니다.

```powershell
$dockerApp = @(
  "$env:LOCALAPPDATA\Programs\DockerDesktop\Docker Desktop.exe"
  "$env:ProgramFiles\Docker\Docker\Docker Desktop.exe"
) | Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1
if (-not $dockerApp) { throw "Docker Desktop 실행 파일 경로를 확인하세요." }
Start-Process -FilePath $dockerApp
for ($attempt = 0; $attempt -lt 36; $attempt++) {
  $engine = docker info --format '{{.OperatingSystem}} / {{.OSType}}' 2>$null
  if ($LASTEXITCODE -eq 0 -and $engine -eq 'Docker Desktop / linux') { break }
  Start-Sleep -Seconds 5
}
docker info --format '{{.OperatingSystem}} / {{.OSType}}'
```

4. PowerShell의 결과가 `Docker Desktop / linux`이면 `wsl -d Ubuntu`로 들어갑니다. Ubuntu의 `docker info`가 실패하면 Docker Desktop의 **WSL 2 엔진**과 **Resources → WSL Integration → 해당 배포판**을 확인합니다. 이후 데모는 WSL 홈 폴더에서 일반 사용자로 실행합니다. [Docker Desktop WSL 2 통합](https://docs.docker.com/desktop/features/wsl/)

**사람이 직접 해야 할 때만 대기합니다.** 관리자 암호 입력, GUI 약관·권한 승인, WSL 재부팅 또는 최초 사용자 생성이 실제로 필요한 경우 그 단계만 한 줄로 요청합니다. 예시 문구는 “Docker Desktop에 표시된 첫 실행 설정을 마치고 알려주세요.”입니다. 확인을 받으면 설치를 처음부터 반복하지 않고 실패했던 확인 명령부터 재개합니다. 폴링 후에도 승인 창이 없고 엔진이 실패하면 마지막 오류를 확인한 뒤 원인과 다음 조치를 보고합니다.

데모를 실행할 **macOS 또는 WSL 셸**에서 아래를 확인합니다. Docker Desktop의 Linux 엔진, `unix:///` 소켓과 Compose가 필요합니다. `uvx` 또는 Python 3.11 이상 중 하나를 사용합니다.

```bash
docker info --format '{{.OperatingSystem}} / {{.OSType}}'
docker context inspect "$(docker context show)" --format '{{.Endpoints.docker.Host}}'
docker compose version
if command -v uvx >/dev/null 2>&1; then uvx --version; else python3 --version; fi
```

## 2. 새 폴더에서 데모 기동

아래 첫 블록에서 `uvx`가 있으면 관리 Python 3.12를 사용합니다. `uvx`가 없으면 Python 3.11 이상을 확인한 뒤 venv를 사용합니다. 둘 다 없으면 해당 터미널에 [공식 uv 사용자 설치](https://docs.astral.sh/uv/getting-started/installation/)를 적용한 뒤 다시 확인합니다.

```bash
DEMO_DIR="$(mktemp -d "$HOME/decision-layer-demo.XXXXXX")"
DEMO_LOG="${DEMO_DIR}.log"
if command -v uvx >/dev/null 2>&1; then
  DL=(uvx --python 3.12 --managed-python --from 'decision-layer==0.1.4' decision-layer)
  DL_PY=(uv run --no-project --python 3.12 --managed-python python)
else
  python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)' &&
    python3 -m venv "$DEMO_DIR/.venv" &&
    "$DEMO_DIR/.venv/bin/python" -m pip install 'decision-layer==0.1.4' &&
    DL=("$DEMO_DIR/.venv/bin/decision-layer") &&
    DL_PY=("$DEMO_DIR/.venv/bin/python")
fi
```

설치 성공 후 같은 셸에서 아래 블록을 **유지되는 로컬 터미널 또는 백그라운드 작업**으로 실행합니다. 기본 포트 8000과 4100이 점유되어 있으면 각각 13800과 14100을, 그 포트도 사용 중이면 OS가 할당한 빈 포트를 사용합니다.

```bash
ports="$("${DL_PY[@]}" - "${DL_TRIED_PORTS:-}" <<'PY'
import socket
import sys

tried = {int(port) for port in sys.argv[1].split()}
with socket.socket() as web, socket.socket() as cube:
    for listener, candidates in ((web, (8000, 13800, 0)), (cube, (4100, 14100, 0))):
        for port in candidates:
            if port in tried:
                continue
            try:
                listener.bind(("127.0.0.1", port))
            except OSError:
                if port == 0:
                    raise
            else:
                break
    print(web.getsockname()[1], cube.getsockname()[1])
PY
)" && read -r DEMO_PORT CUBE_PORT <<< "$ports" &&
(umask 022; unset DL_LOCALE ANALYTICA_LOCALE; cd "$DEMO_DIR" &&
  "${DL[@]}" demo --port "$DEMO_PORT" --cube-port "$CUBE_PORT") >"$DEMO_LOG" 2>&1
```

기동 로그에 `Port … is unavailable`, `address already in use`, `port is already allocated`가 나오면 실행이 끝난 뒤 `DL_TRIED_PORTS="${DL_TRIED_PORTS:-} $DEMO_PORT $CUBE_PORT"`로 실패한 포트를 제외하고 같은 폴더에서 최대 두 번 다시 실행합니다. 기존 프로세스는 유지합니다.

## 3. 준비 상태 확인

- 기동 로그에 **웹**, **분석 기록**, **MCP 연결 명령**이 나올 때까지 확인합니다. 최초 기동에는 Docker 이미지와 샘플 데이터 다운로드가 포함됩니다. 실행이 종료되면 로그의 오류와 필요한 조치를 보고합니다.
- 실제 포트는 로그의 `MCP 연결 명령`에서 가져옵니다. 그 명령의 `DL_API_URL`, `DL_LOCAL_MCP_TOKEN_FILE`, 마지막 인수인 `decision-layer-mcp` 절대 경로를 추출하고 각각 `DL_API_URL`, `DL_LOCAL_MCP_TOKEN_FILE`, `DL_MCP_BIN`으로 사용합니다. 인용된 경로는 셸 문법으로 파싱하고 로그를 `eval`하지 않습니다. 토큰은 파일 경로만 사용합니다.
- 아래 명령의 JSON에서 `status`가 `ok`이고 `version`이 `0.1.4`인지 확인합니다.

```bash
curl -fsS --max-time 5 "$DL_API_URL/api/health"
```

## 4. 사용하는 MCP 클라이언트 하나 연결

현재 요청을 받은 클라이언트를 사용하고, 사용자가 다른 클라이언트를 지정했다면 그쪽에만 등록합니다. 활성 클라이언트를 알 수 없으면 **Claude Desktop / Claude Code / Cursor / Codex 중 무엇을 사용하는지** 한 번만 묻습니다.

서버 이름은 `MCP_NAME=decision-layer-demo`로 시작합니다. 같은 이름과 설정이 이미 있으면 재사용합니다. 그 이름이 다른 데모에 쓰이는 경우에는 `decision-layer-demo-<실제 웹 포트>`처럼 비어 있는 이름을 사용합니다.

- **Claude Code** · macOS 또는 WSL의 `claude` CLI에서 등록합니다. 등록 후 `claude mcp list`와 세션의 `/mcp`를 확인합니다. [Claude Code MCP](https://code.claude.com/docs/en/mcp)
- **Codex** · macOS 또는 WSL의 `codex` CLI에서 등록합니다. 등록 후 `codex mcp list`와 세션의 `/mcp`를 확인합니다. [Codex MCP](https://developers.openai.com/codex/mcp)

해당 클라이언트의 등록 명령 하나만 실행하세요.

```bash
# Claude Code인 경우
claude mcp add --scope user \
  --env "DL_API_URL=$DL_API_URL" --env "DL_LOCAL_MCP_TOKEN_FILE=$DL_LOCAL_MCP_TOKEN_FILE" \
  --transport stdio "$MCP_NAME" -- "$DL_MCP_BIN"

# Codex인 경우
codex mcp add "$MCP_NAME" \
  --env "DL_API_URL=$DL_API_URL" --env "DL_LOCAL_MCP_TOKEN_FILE=$DL_LOCAL_MCP_TOKEN_FILE" \
  -- "$DL_MCP_BIN"
```

- **Claude Desktop** · Settings → Developer → Edit Config가 여는 JSON 파일에 등록합니다. 기본 경로는 macOS의 `~/Library/Application Support/Claude/claude_desktop_config.json` 또는 Windows의 `%APPDATA%\Claude\claude_desktop_config.json`입니다. 저장 후 완전히 종료하고 다시 엽니다. [Claude Desktop 로컬 MCP](https://modelcontextprotocol.io/docs/develop/connect-local-servers)
- **Cursor** · 사용자가 데모에 쓸 워크스페이스의 `.cursor/mcp.json`에 등록합니다. Cursor에서 해당 워크스페이스를 열고 MCP 설정에서 서버를 확인합니다. [Cursor MCP 설정](https://cursor.com/guides/coding-agent-mcp)

두 JSON 클라이언트에서는 아래 형태에 서버 이름과 로그의 실제 값을 대입하고, 기존 파일의 `mcpServers`에 이 항목만 병합합니다. Windows에서 로컬 앱이 WSL 안의 데모에 연결하면 `command`는 `wsl.exe`, `args`는 `["--distribution", "<WSL 배포판>", "--exec", "/usr/bin/env", "DL_API_URL=<URL>", "DL_LOCAL_MCP_TOKEN_FILE=<WSL 경로>", "<WSL 실행 파일 경로>"]`를 사용합니다. Cursor가 이미 WSL 워크스페이스 안에서 MCP를 실행 중이면 아래처럼 Linux 절대 경로를 직접 사용합니다.

```json
{
  "mcpServers": {
    "decision-layer-demo": {
      "command": "<DL_MCP_BIN>",
      "args": [],
      "env": {
        "DL_API_URL": "<DL_API_URL>",
        "DL_LOCAL_MCP_TOKEN_FILE": "<DL_LOCAL_MCP_TOKEN_FILE>"
      }
    }
  }
}
```

기존 JSON을 파싱할 수 없으면 파일을 보존하고 수정에 필요한 조치를 보고합니다.

등록 후 아래 명령으로 방금 등록한 **같은 stdio 실행 파일과 환경 값**을 직접 시험합니다. 현재 채팅이 새 서버를 바로 읽지 못해도 MCP 연결과 도구 수를 확인할 수 있습니다.

```bash
"$(dirname "$DL_MCP_BIN")/python" - "$DL_MCP_BIN" "$DL_API_URL" "$DL_LOCAL_MCP_TOKEN_FILE" <<'PY'
import asyncio
import json
import sys

from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

async def check():
    command, url, token_path = sys.argv[1:]
    server = StdioServerParameters(command=command, env={
        "DL_API_URL": url, "DL_LOCAL_MCP_TOKEN_FILE": token_path,
    })
    async with stdio_client(server) as (reader, writer), ClientSession(reader, writer) as mcp:
        await mcp.initialize()
        tools = (await mcp.list_tools()).tools
        assert len(tools) == 22, f"Expected 22 tools, got {len(tools)}"
        assert any(tool.name == "query_cube" for tool in tools), "query_cube is missing"
        result = await mcp.call_tool("get_semantic_catalog", {})
        assert not result.is_error, "Semantic catalog request failed"
        catalog = result.structured_content or json.loads(result.content[0].text)
        assert catalog.get("objects"), "Semantic catalog returned no objects"
        print("MCP 정상 · 도구 22개 · 시맨틱 카탈로그 확인")

asyncio.run(asyncio.wait_for(check(), timeout=30))
PY
```

새 연결을 쓰기 위해 클라이언트 재시작이나 GUI 승인이 필요한 경우 그 단계만 안내합니다. 직접 연결 시험 결과와 클라이언트에서의 활성 상태를 구분해 보고합니다.

## 5. 완료 보고

Decision Layer 웹 콘솔 주소는 `DL_API_URL` + `/ui/recipes`를 사용합니다. Semantic Layer 링크는 새 데모의 `/api/sources/current`에서 `cube_studio_url`을 읽어 사용합니다. 두 주소는 실행 중인 데모에서 확인하므로 대체 포트를 선택한 경우에도 실제 포트가 표시됩니다.

```bash
DL_CUBE_URL="$(curl -fsS --max-time 5 "$DL_API_URL/api/sources/current" |
  "${DL_PY[@]}" -c 'import json, sys; print(json.load(sys.stdin).get("cube_studio_url") or "")')"
curl -fsS --max-time 5 "$DL_API_URL/ui/recipes" -o /dev/null
test -n "$DL_CUBE_URL" && curl -fsSL --max-time 5 "$DL_CUBE_URL" -o /dev/null
```

완료 응답 맨 위에 아래 두 항목을 순서대로 클릭 가능한 Markdown 링크로 표시합니다. 링크 대상에는 확인한 실제 URL을 넣습니다. 링크 확인이 실패하면 해당 항목에 확인한 오류를 표시합니다.

- **Decision Layer 웹 콘솔** (`DL_API_URL` + `/ui/recipes`)
- **Semantic Layer (Cube Playground)** (`DL_CUBE_URL`)

이어서 아래 연결 구조를 `text` 코드 블록으로 표시합니다. 한 줄씩 읽으면 질문이 어떤 경로로 데이터에 닿는지 설명할 수 있습니다.

```text
AI 에이전트
    ↕
MCP (도구 22개)
    ↕
Decision Layer
    ↕
Semantic Layer (Cube)
    ↕
Complete Journey DB (PostgreSQL)
```

다이어그램 아래에 `가구별 구매 내역 · 제품 · 거래일 · 캠페인 기간 · 타깃 가구`를 한 줄로 표시합니다. 이어서 health와 버전 확인 결과, MCP 클라이언트 연결 상태, 데모 폴더 절대 경로를 짧게 보고합니다. 데모를 실행 상태로 두고 아래 테스트 질문을 표시합니다.

> Decision Layer 도구로 Complete Journey의 2001년 1월 1일부터 6월 30일까지 소매 매출 합계를 조회해 줘. 사용한 지표와 기간도 보여줘.

기대값은 **2,279,905.04**입니다. 이 질문을 실행한 뒤 분석 응답에서 **Decision Layer Run 열기**와 **검증 내역**을 확인합니다.
