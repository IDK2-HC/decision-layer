---
title: 에이전트용 데모 설치
description: 사용자 노트북에서 Decision Layer 0.1.0 데모를 시작하고 로컬 MCP를 연결합니다.
---

# 에이전트용 데모 설치

사용자의 로컬 노트북에서 아래 순서로 **Decision Layer 0.1.0 Complete Journey 데모**를 설치하고 확인하세요. 로컬 터미널을 사용할 수 없는 세션이면 사용자가 로컬 에이전트에서 다시 열 때까지 대기하세요.

## 1. 운영체제와 설치 상태 확인

- **macOS**는 로컬 터미널을 사용합니다. **Windows**는 PowerShell에서 `wsl --list --verbose`로 Ubuntu의 VERSION이 2인지 확인하고, `wsl -d Ubuntu`로 들어갑니다. 배포판 이름이 다르면 목록의 이름을 사용합니다. 이후 명령은 같은 macOS 또는 WSL 홈 디렉터리에서 일반 사용자로 실행합니다. [Docker Desktop WSL 2 설정](https://docs.docker.com/desktop/features/wsl/)
- 아래 항목을 확인합니다. Docker Desktop의 **Server** 정보가 표시되고, 엔진 유형은 `linux`, 현재 엔드포인트는 `unix:///`여야 합니다. `docker compose version`도 성공해야 합니다.

```bash
uname -s
docker info --format '{{.OperatingSystem}} / {{.OSType}}'
docker context inspect "$(docker context show)" --format '{{.Endpoints.docker.Host}}'
docker compose version
uv --version
uvx --version
python3 --version
```

**Docker Desktop 미설치·미기동이면 중단하고 사용자 확인을 기다리세요.** macOS에서 “Docker Desktop을 설치하거나 `open -a Docker`로 실행해 주세요”라고 안내합니다. Windows에서 “Docker Desktop을 실행하고 WSL 2 백엔드와 Ubuntu WSL Integration을 켜 주세요”라고 안내합니다. WSL이 없으면 관리자 PowerShell에서 `wsl --install -d Ubuntu` 후 재부팅을 안내합니다. 사용자 확인 후 Docker 점검부터 재개하며, 대체 런타임이나 원격 Docker로 전환하지 않습니다. [macOS 설치](https://docs.docker.com/desktop/setup/install/mac-install/) · [Windows 설치](https://docs.docker.com/desktop/setup/install/windows-install/)

## 2. 새 폴더에서 데모 기동

아래 첫 블록에서 `uvx`가 있으면 관리 Python 3.12를 사용합니다. `uvx`가 없으면 Python 3.11 이상을 확인한 뒤 venv를 사용합니다. 둘 다 없으면 해당 터미널에 [공식 uv 사용자 설치](https://docs.astral.sh/uv/getting-started/installation/)를 적용한 뒤 다시 확인합니다.

```bash
DEMO_DIR="$(mktemp -d "$HOME/decision-layer-demo.XXXXXX")"
DEMO_LOG="${DEMO_DIR}.log"
if command -v uvx >/dev/null 2>&1; then
  DL=(uvx --python 3.12 --managed-python --from 'decision-layer==0.1.0' decision-layer)
else
  python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)' &&
    python3 -m venv "$DEMO_DIR/.venv" &&
    "$DEMO_DIR/.venv/bin/python" -m pip install 'decision-layer==0.1.0' &&
    DL=("$DEMO_DIR/.venv/bin/decision-layer")
fi
```

설치 성공 후 같은 셸에서 기동 블록을 **유지되는 로컬 터미널 또는 백그라운드 작업**으로 실행합니다. 기동 중에도 다른 터미널에서 로그와 HTTP 상태를 확인할 수 있어야 합니다.

```bash
DEMO_PORT="${DEMO_PORT:-8000}"
CUBE_PORT="${CUBE_PORT:-4100}"
(umask 022; unset DL_LOCALE ANALYTICA_LOCALE; cd "$DEMO_DIR" &&
  "${DL[@]}" demo --port "$DEMO_PORT" --cube-port "$CUBE_PORT") >"$DEMO_LOG" 2>&1
```

포트 충돌이 확인되면 데모 실행이 끝난 뒤 기존 프로세스를 유지하고, 같은 폴더에 `DEMO_PORT=13800`, `CUBE_PORT=14100`으로 바꿔 기동 블록을 다시 실행합니다. 이후 주소에는 실제 Web 포트를 사용합니다.

## 3. 준비 상태 확인

- 기동 로그에 **웹**, **분석 기록**, **MCP 연결 명령**이 나올 때까지 확인합니다. 최초 기동에는 Docker 이미지와 샘플 데이터 다운로드가 포함됩니다. 실행이 종료되면 로그의 오류와 필요한 조치를 보고합니다.
- 기본 포트는 아래와 같습니다. 포트를 바꿨으면 URL에도 반영합니다. JSON의 `status`가 `ok`이고 `version`이 `0.1.0`일 때 기동 성공으로 기록합니다.

```bash
curl -fsS --max-time 5 http://127.0.0.1:8000/api/health
```

## 4. 사용하는 MCP 클라이언트 하나 연결

현재 사용 중인 클라이언트가 확인되면 그 클라이언트만 설정합니다. 모르면 **Claude Desktop / Claude Code / Cursor / Codex 중 무엇을 사용하는지** 한 번 묻습니다.

기동 로그의 `MCP 연결 명령`에서 `DL_API_URL`, `DL_LOCAL_MCP_TOKEN_FILE`, 마지막 인수인 `decision-layer-mcp` 절대 경로를 추출합니다. 인용된 경로는 셸 문법으로 파싱하고 로그를 `eval`하지 않습니다. 아래에서는 그 세 값을 각각 `DL_API_URL`, `DL_LOCAL_MCP_TOKEN_FILE`, `DL_MCP_BIN`으로 사용합니다. 토큰은 파일 경로만 설정합니다.

- **Claude Code** · macOS 또는 WSL의 `claude` CLI에서 등록합니다. 등록 후 `claude mcp list`와 세션의 `/mcp`를 확인합니다. [Claude Code MCP](https://code.claude.com/docs/en/mcp)
- **Codex** · macOS 또는 WSL의 `codex` CLI에서 등록합니다. 등록 후 `codex mcp list`와 세션의 `/mcp`를 확인합니다. [Codex MCP](https://developers.openai.com/codex/mcp)

해당 클라이언트의 등록 명령 하나만 실행하세요.

```bash
# Claude Code인 경우
claude mcp add --scope user \
  --env "DL_API_URL=$DL_API_URL" --env "DL_LOCAL_MCP_TOKEN_FILE=$DL_LOCAL_MCP_TOKEN_FILE" \
  --transport stdio decision-layer-demo -- "$DL_MCP_BIN"

# Codex인 경우
codex mcp add decision-layer-demo \
  --env "DL_API_URL=$DL_API_URL" --env "DL_LOCAL_MCP_TOKEN_FILE=$DL_LOCAL_MCP_TOKEN_FILE" \
  -- "$DL_MCP_BIN"
```

- **Claude Desktop** · Settings → Developer → Edit Config가 여는 JSON 파일에 등록합니다. 기본 경로는 macOS의 `~/Library/Application Support/Claude/claude_desktop_config.json` 또는 Windows의 `%APPDATA%\Claude\claude_desktop_config.json`입니다. 저장 후 완전히 종료하고 다시 엽니다. [Claude Desktop 로컬 MCP](https://modelcontextprotocol.io/docs/develop/connect-local-servers)
- **Cursor** · 사용자가 데모에 쓸 워크스페이스의 `.cursor/mcp.json`에 등록합니다. Cursor에서 해당 워크스페이스를 열고 MCP 설정에서 서버를 확인합니다. [Cursor MCP 설정](https://cursor.com/guides/coding-agent-mcp)

두 JSON 클라이언트에서는 아래 형태에 로그의 실제 값을 대입하고, 기존 파일의 `mcpServers`에 이 항목만 병합합니다. Windows에서 로컬 앱이 WSL 안의 데모에 연결하면 `command`는 `wsl.exe`, `args`는 `["--distribution", "<WSL 배포판>", "--exec", "/usr/bin/env", "DL_API_URL=<URL>", "DL_LOCAL_MCP_TOKEN_FILE=<WSL 경로>", "<WSL 실행 파일 경로>"]`를 사용합니다. Cursor가 이미 WSL 워크스페이스 안에서 MCP를 실행 중이면 아래처럼 Linux 절대 경로를 직접 사용합니다.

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

같은 이름의 다른 서버나 잘못된 JSON이 있으면 기존 항목을 보존하고 사용자에게 확인합니다. 클라이언트가 연결되면 **도구 21개**와 카탈로그 응답을 확인합니다. 재시작이나 사용자 승인이 남아 있으면 설정 반영과 실제 연결 상태를 구분해서 보고합니다.

## 5. 완료 보고

웹 콘솔의 실제 주소(기본 `http://127.0.0.1:8000/ui/recipes`), 적용한 클라이언트와 연결 상태, 아래 테스트 질문을 사용자에게 표시합니다.

> Decision Layer 도구로 Complete Journey의 2001년 1월 1일부터 6월 30일까지 소매업체 수취액 합계를 조회해 줘. 사용한 지표와 기간도 보여줘.

기대값은 **2,279,905.04**입니다. 완료 응답에서 **Decision Layer Run 열기**와 **검증 내역**을 확인합니다.
