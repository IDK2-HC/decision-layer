# AI 도구 연결

Decision Layer는 MCP 도구 22개를 제공합니다.

단일 집계에는 `query_cube`를 사용하세요. 질문 원문, 시맨틱 카탈로그의 지표와 명시된 날짜 범위를 전달합니다. 필요하면 차원과 필터를 추가할 수 있습니다. 반환된 Run 링크에서 요청, 결과, 컴파일 SQL을 확인합니다.

**공유 서버**는 HTTPS `/mcp` 주소에 OAuth로 연결합니다.

```bash
codex mcp add decision-layer-shared --url "https://YOUR-DL-DOMAIN/mcp"
codex mcp login decision-layer-shared
```

Claude 원격 커넥터 등 OAuth를 지원하는 MCP 클라이언트에도 같은 주소를 등록합니다.
인증 서버에서 로그인하고 Decision Layer에 표시된 클라이언트의 연결을 승인하면 됩니다.
수동 토큰 발급은 필요하지 않습니다. 운영자는 callback 호스트를
`DL_MCP_REDIRECT_HOSTS`에 허용해야 합니다.

접속 토큰은 기본 1시간입니다. 현재 버전은 refresh token을 발급하지 않으므로
만료되면 다시 연결·로그인합니다. 기존 토큰은 만료·폐기 전까지 발급 당시 역할을 유지합니다.
`/auth/tokens`에서 본인의 연결·토큰을 확인하고 폐기할 수 있습니다.
Bearer 헤더를 쓰는 클라이언트에는 개인 토큰을 보조 수단으로 사용할 수 있습니다.
MCP 접속 토큰과 Cube 조회 토큰은 별개입니다. 아래는 로컬 stdio 연결 방법입니다.

## 로컬 데모 또는 프로젝트

[`decision-layer demo`](quickstart.md)를 실행해 둔 상태에서 새 터미널을 열고,
설치에 사용한 가상환경을 활성화하세요. 데모 시작 시 출력한 `DL_API_URL`과
`DL_LOCAL_MCP_TOKEN_FILE` 값을 사용합니다. 두 번째 값은 접속 토큰 파일의
절대 경로입니다.

```bash
export DL_API_URL="http://127.0.0.1:8000"
export DL_LOCAL_MCP_TOKEN_FILE="/absolute/demo/project/.decision-layer/mcp-token"
```

예시를 실제 출력값으로 바꾸고 아래에서 원하는 클라이언트를 등록하세요.
Web에서 저장된 실행 계획과 완료된 Run의 근거를 확인하고, 분석 시작과
이어하기는 연결된 클라이언트에서 요청합니다.

회사 Cube 프로젝트는 [로컬 연결 설정](cube.md)을 적용하고
`decision-layer serve`를 실행해 둡니다. 아래 등록에는 해당 서버의 API URL과
비공개 토큰 파일 경로를 사용하세요. 데모 토큰으로 별도 프로젝트에 연결되지는 않습니다.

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

**Settings → Developer → Edit Config**에서 설정 파일을 엽니다.
먼저 실행 파일 경로를 확인하세요.

```bash
which decision-layer-mcp
```

아래 `command`를 출력된 경로로 바꾸고, 기존 `mcpServers`에 추가합니다.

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

저장 후 앱을 완전히 종료하고 다시 엽니다.

Bearer 인증을 지원하는 Streamable HTTP 클라이언트는 `$DL_API_URL/mcp`에
직접 연결할 수 있습니다. 토큰 파일의 값은 클라이언트의 자격 증명 설정에 보관하세요.

## 질문하기

먼저 연결을 확인합니다.

> 사용할 수 있는 지표와 분석 방법을 보여줘.

샘플 서버에서는 다음처럼 요청해 보세요.

> Complete Journey 튜토리얼로 캠페인 8을 분석하고, 관측된 차이의 근거를 보여줘.

AI가 Method와 데이터를 선택하고, Decision Layer가 조회와 계산을 수행합니다.
답변의 Run 링크에서 결과와 쿼리를 확인하세요.
호출과 응답은 [Python Method 만들기](../tutorials/write-your-method.md)에서 살펴볼 수 있습니다.

## 연결 설정

데모 포트나 프로젝트를 바꾸면 시작 메시지에 표시된 새 값을 사용하세요.

| 환경변수 | 용도 |
|---|---|
| `DL_API_URL` | stdio 클라이언트가 연결할 로컬 Decision Layer 주소 |
| `DL_LOCAL_MCP_TOKEN_FILE` | 데모 시작 시 생성한 접속 토큰 파일 |
| `DL_LOCALE` | 서버·MCP 메시지 언어. 기본값 `ko`, 영어는 `en` |

## 연결되지 않을 때

- **`ENOENT`**: 가상환경을 활성화하고 `which decision-layer-mcp`로 경로를 확인합니다. Claude Code의 잘못된 등록은 `claude mcp remove --scope user decision-layer`로 삭제한 뒤 다시 연결하세요.
- **API 연결 실패**: 데모 실행 상태를 확인하고 포트와 토큰 파일 경로를 시작 메시지와 맞춥니다.
- **권한 오류**: [Cube 연결](cube.md)의 인증 설정을 확인합니다.
- **도구가 보이지 않음**: AI 클라이언트를 다시 시작합니다.
