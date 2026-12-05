# 코드 구조

Cube가 지표 정의·조인·데이터 권한을 관리합니다. Decision Layer는 분석 절차를 컴파일하고, 실행 당시 적용한 조건과 근거를 보존합니다.

| 위치 | 책임 |
| --- | --- |
| `semantic/`, `sources/` | Cube 연결, 카탈로그, 인증과 쿼리 |
| `methods/`, `starters/` | Method 등록, 입력 검증, 격리 Python 실행과 기본 Method |
| `recipes/` | Recipe 컴파일, 바인딩과 버전 관리 |
| `runs/` | 실행 범위, 단계 진행, 근거, 권한과 저장 |
| `api/`, `mcp/`, `console.py` | 공통 API, 인증된 MCP 실행과 설치형 Web 콘솔 |
| `project.py`, `project_scaffold.py`, `demo/` | 프로젝트 로더, CLI 생성기와 설치형 데모 |

Python 경로는 `src/decision_layer/` 기준입니다. Web 원본은 `web/`에 있습니다.

## 작성과 실행

Web과 MCP는 같은 Recipe 컴파일러를 사용합니다. 저장 검증을 통과하면 새 버전이 즉시 활성화됩니다. Web의 계획 확인은 메타데이터로 검증하며, 데이터 조회를 시작하거나 이어서 진행할 권한은 인증된 MCP 호출에 있습니다.

Skill은 `SKILL.md`에 작성합니다. Python Method는 같은 문서와 `method.py`의 일반 `analyze(...)` 함수를 사용합니다. 입력 선언을 사용하는 경우 기존 Method 계약으로 컴파일하고, Cube 바인딩과 조회 조건을 검증한 후 격리 워커에 필요한 데이터만 전달합니다. 조회 Skill은 Agent가 호출한 도구와 그 쿼리 결과를 기록합니다.

## 버전과 근거

Run은 당시의 Method·Recipe 버전, 원본, 바인딩, 선택, 쿼리와 결과를 보존합니다. 현재 제공하지 않는 버전의 실행 기록도 열어 볼 수 있습니다. 결론을 수정해도 전에 실행한 근거는 그대로 유지됩니다.

조회 시도에는 성공과 실패가 모두 기록됩니다. 반환된 행을 모두 받았다는 사실만으로 원천 적재가 완전하거나 동일한 데이터 스냅샷을 사용했다고 판단할 수는 없습니다. 서버는 정형 근거와 연결을 검사하며, 작성자가 서술한 결론은 실행한 검증과 구분됩니다.

## 패키지

Wheel에는 Web 콘솔, API, MCP, 기본 Method와 데모 자산이 포함됩니다. `decision-layer demo`가 Docker Compose로 Cube·PostgreSQL·격리 워커를 시작하고 튜토리얼을 등록합니다. 첫 기동 시 Run은 비어 있습니다.

[개발 환경과 테스트](guides/development.md) · [영문 코드 구조](../ARCHITECTURE.md) · [공개 설계 결정](https://github.com/IDK2-HC/decision-layer/blob/main/docs/DECISIONS.md)
