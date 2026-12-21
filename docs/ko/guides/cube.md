# Cube 연결

회사의 Cube를 로컬 Decision Layer 프로젝트에 연결합니다.
실행 중인 Cube REST API와 운영자가 승인한 인증 정보가 필요합니다.

## 1. 로컬 프로젝트 만들기

Decision Layer를 설치한 Python 가상환경을 활성화한 뒤 실행합니다.

```bash
decision-layer init my_team --with-example-methods
cd my_team
```

지표 조회·분해 Skill을 포함한 기본 Method가 프로젝트에 복사됩니다.
데모 디렉터리와 별도로 만드세요.

## 2. 연결 설정하기

아래는 **신뢰할 수 있는 운영자 한 명이 자신의 컴퓨터에서 사용하는 구성**입니다.
Cube API secret으로 서명한 서비스 계정을 사용합니다. URL·secret·그룹을 해당
Cube 운영자가 승인한 값으로 바꾸세요. 이 로컬 실행 환경을 함께 쓰면 같은
계정의 권한을 사용합니다. 사용자별 접근이 필요하면 애플리케이션 로그인과
[MCP OAuth](mcp.md)를 구성한 공유 배포를 사용합니다.

```bash
export CUBE_API_URL="https://your-cube.example/cubejs-api/v1"
export CUBE_API_SECRET="REPLACE_WITH_OPERATOR_APPROVED_SECRET"
export CUBE_SERVICE_GROUPS="REPLACE_WITH_APPROVED_GROUPS"
export CUBE_AUTH_METHOD="api_secret"
export DL_DEPLOYMENT_MODE="local"
export DL_ALLOW_SERVICE_CREDENTIALS="true"
```

이 설정은 현재 터미널에 적용됩니다. Decision Layer는 프로젝트의 `.env` 파일을
자동으로 읽지 않습니다. 실제 인증 정보는 Git에 넣지 마세요.

| Cube 위치 | API URL 예시 |
|---|---|
| 내 컴퓨터 | `http://127.0.0.1:4000/cubejs-api/v1` |
| 원격 서버 | `https://your-cube.example/cubejs-api/v1` |
| Decision Layer가 Docker 안에서 실행 중 | `http://host.docker.internal:4000/cubejs-api/v1` |

주소는 Decision Layer 서버에서 접근할 수 있어야 합니다.
이 예제는 Cube가 API secret으로 서명한 서비스 토큰을 허용하는 구성입니다.
별도 인증을 사용하는 Cube는 운영자가 해당 환경의 인증 흐름을 구성해야 합니다.

## 3. 로컬 MCP 접속 설정 후 실행하기

Agent 접속용 비공개 토큰 파일을 한 번 만듭니다.
아래 코드를 다시 실행해도 기존 토큰은 유지됩니다.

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

프로젝트 디렉터리에서 위 명령을 실행한 뒤, 같은 터미널에서 실행합니다.

```bash
export DL_LOCAL_MCP_TOKEN_FILE="$PWD/.decision-layer/mcp-token"
export DL_API_URL="http://127.0.0.1:8000"
export DL_WEB_URL="$DL_API_URL/ui"
decision-layer serve
```

`http://127.0.0.1:8000/ui/sources`에서 연결 정보를 살펴보고,
**지표**에서 조회 가능한 지표와 차원을 확인합니다.
연결은 서버 설정에서 읽으므로 입력란이 읽기 전용으로 표시됩니다.
화면에서 다시 저장할 필요는 없습니다.

서버를 켜 둔 상태에서 두 번째 터미널을 열고 같은 Python 가상환경을 활성화하세요.
위 API URL과 토큰 파일의 절대 경로로 [AI 도구를 연결](mcp.md)합니다.
조회 가능한 지표와 Method를 확인한 뒤, 기간을 지정해 지표를 물어보세요.

데모가 8000 포트를 사용 중이면 해당 데모를 `Ctrl+C`로 종료하거나,
`decision-layer serve --port 8001`을 사용하고 두 URL도 8001 포트로 바꾸세요.

## Python 계산과 공유 배포

`decision-layer test`로 로컬 계산을 검증할 때는 Cube와 worker가 필요하지 않습니다.
실제 데이터를 사용하는 Python Method 실행·등록에는 별도로 구성한 격리 worker와
`DL_ISOLATION_SOCKET` 설정이 필요합니다. `serve`는 worker를 시작하지 않습니다.
[패키지 데모](quickstart.md)에는 실습용 worker가 포함돼 있습니다.
조회 Skill은 worker 없이 위 Cube 연결로 사용할 수 있습니다.

공유 배포는 서버를 공개하기 전에 애플리케이션 로그인, 사용자별 Cube 권한,
격리 worker를 구성합니다. 여러 사용자가 접속하는 환경에는 위 로컬 서비스
계정 구성을 적용하지 않습니다.

`DL_CUBE_STUDIO_URL`에 브라우저에서 열 수 있는 Cube Playground 또는 Heartcube Studio 주소를 설정하면 **연결 설정**과 **지표 탐색**에서 **시맨틱 레이어 열기**를 사용할 수 있습니다. 로컬 배포에서는 루프백 HTTP 주소를 허용합니다. 공유 배포에서는 HTTPS 주소를 사용하며 로그인한 플랫폼 관리자에게 표시합니다. Studio 로그인은 대상 서비스에서 처리합니다.

## 연결되지 않을 때

- **접근 실패**: 서버에서 API URL·포트·네트워크를 확인합니다.
- **지표 조회 시 401 또는 403**: Cube secret, 승인된 그룹,
  `DL_ALLOW_SERVICE_CREDENTIALS` 설정을 확인합니다.
- **연결 설정이 잠김 / `SOURCE_ADMIN_REQUIRED`**: 서버에서 설정한 연결은
  Web에서 확인만 하면 됩니다. 화면에서 수정하려면 `DL_SOURCE_ADMIN_TOKEN`과
  `DL_SOURCE_ALLOWED_URLS`의 주소 승인이 필요합니다.
  secret 저장에는 유지되는 `DL_SOURCE_CONFIG_KEY`도 필요합니다.
  환경변수로 고정한 값은 계속 읽기 전용입니다.
- **MCP 접속 시 404**: 서버를 실행하는 터미널에 `DL_LOCAL_MCP_TOKEN_FILE`을
  설정한 뒤 `serve`를 시작합니다. 클라이언트도 같은 파일을 사용해야 합니다.
- **MCP 접속 시 401**: 토큰 파일 경로와 소유자만 접근할 수 있는 권한인지 확인합니다.
- **Python worker 사용 불가**: `DL_ISOLATION_SOCKET`을 구성하거나,
  Python 실행 실습에는 패키지 데모를 사용합니다.
- **지표가 없음**: Cube 모델 정의와 접근 정책을 확인합니다.

전체 설정 항목은 [.env.example](https://github.com/IDK2-HC/decision-layer/blob/main/.env.example)을
참고하세요. 연결을 마쳤다면 [Recipe를 구성](authoring.md)합니다.
