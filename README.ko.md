# HEARTCOUNT Decision Layer

**우리 팀의 분석 노하우를 AI Agent가 실행하도록.**

Decision Layer는 Semantic Layer 위에서 분석 방법과 절차를 재사용하는 오픈소스 프레임워크입니다. 업무 질문을 어떤 기준과 순서로 조사할지 정하고, AI Agent가 검토된 방법으로 새 데이터를 분석하게 합니다. 분석에 사용한 쿼리와 단계별 결과는 실행 기록에서 확인할 수 있습니다.

[![PyPI](https://img.shields.io/pypi/v/decision-layer)](https://pypi.org/project/decision-layer/)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue)](https://github.com/IDK2-HC/decision-layer/blob/main/pyproject.toml)
[![License: Apache 2.0](https://img.shields.io/badge/License-Apache_2.0-blue.svg)](https://github.com/IDK2-HC/decision-layer/blob/main/LICENSE)

[빠른 시작](#빠른-시작) · [AI Agent 연결](#ai-agent-연결하기) · [분석 방법 추가](#우리-팀의-분석-방법-추가하기) · [문서](https://decision-layer-docs.vercel.app/ko/) · [English](https://github.com/IDK2-HC/decision-layer/blob/main/README.md)

## 분석 예시

연결한 AI Agent에게 다음과 같이 질문해 보세요.

> Complete Journey 캠페인 튜토리얼로 캠페인 8의 대상 가구와 비대상 가구의 이후 30일 수취액을 비교해줘. 2001년 1월부터 6월까지 시작한 캠페인 데이터를 사용하고, 이전 수취액과 구매 빈도를 보정한 뒤 다음에 확인할 항목을 알려줘.

Recipe는 네 단계로 진행됩니다.

```text
Python이 캠페인 후보의 순위를 매김
    → Skill이 선택한 캠페인의 두 집단을 확인
    → Python이 이전 구매 활동을 보정한 OLS 비교를 수행
    → Skill이 근거와 다음 확인 항목을 요약
```

**Run(실행 기록)**에서 캠페인 8의 선정 이유, 실제 쿼리와 단계 사이에 전달된 값을 확인할 수 있습니다. 예제의 관측치는 2,008건이며, 이후 수취액의 보정 연관성은 약 +32.47입니다. 데이터에는 캠페인 대상 지정 여부가 기록돼 있으므로 관찰 자료에 기반한 비교입니다.

튜토리얼은 공개 소매 데이터인 Complete Journey를 사용합니다. 분석 날짜는 예제용 달력을 적용한 값입니다. [샘플 데이터와 지표 정의 보기 →](https://github.com/IDK2-HC/decision-layer/blob/main/examples/complete-journey/README.ko.md)

## 빠른 시작

**Python 3.11 이상**과 **Compose v2를 사용할 수 있는 로컬 Docker 엔진**이 필요합니다. Docker를 실행한 상태에서 빈 폴더에 다음 명령을 입력하세요.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install decision-layer
decision-layer demo
```

Windows에서는 [Docker Desktop의 WSL 2 엔진](https://docs.docker.com/desktop/features/wsl/)을 사용하세요. Linux 배포판의 WSL 통합을 켜고, 해당 배포판 터미널에서 Linux용 Python과 Docker Unix 소켓으로 위 명령을 실행합니다.

데모는 Complete Journey를 PostgreSQL에 적재하고 Cube, Web 콘솔과 격리된 Python 워커를 시작합니다. 4단계 튜토리얼도 자동으로 등록합니다. 첫 기동에는 이미지와 데이터 다운로드 시간이 필요합니다.

- **[Recipe](http://127.0.0.1:8000/ui/recipes):** 저장된 캠페인 절차와 실행 계획을 확인합니다.
- **[Run](http://127.0.0.1:8000/ui/runs):** 처음에는 비어 있습니다. Agent를 연결해 위 예시 질문을 실행하면 첫 기록이 생깁니다.

`Ctrl+C`로 종료합니다. 같은 폴더에서 `decision-layer demo`를 다시 실행하면 기존 데이터와 실행 기록이 유지됩니다.

[설치 가이드](https://github.com/IDK2-HC/decision-layer/blob/main/docs/ko/guides/quickstart.md) · [회사 Cube 연결하기](https://github.com/IDK2-HC/decision-layer/blob/main/docs/ko/guides/cube.md)

## AI Agent 연결하기

Claude Code, Codex 등 MCP 클라이언트로 분석을 요청할 수 있습니다. 모델 연결과 사용 권한은 AI 클라이언트에서 설정합니다.

데모를 켜 둔 채 새 터미널에서 **설치에 사용한 가상환경**을 활성화하세요. 아래 두 변수에 데모가 출력한 값을 사용합니다. `DL_LOCAL_MCP_TOKEN_FILE`에는 토큰 파일의 경로를 넣습니다.

```bash
export DL_API_URL="http://127.0.0.1:8000"
export DL_LOCAL_MCP_TOKEN_FILE="/absolute/path/to/demo/.decision-layer/mcp-token"
```

<details>
<summary><strong>Claude Code</strong></summary>

```bash
claude mcp add --scope user --transport stdio decision-layer \
  --env DL_API_URL="$DL_API_URL" \
  --env DL_LOCAL_MCP_TOKEN_FILE="$DL_LOCAL_MCP_TOKEN_FILE" \
  -- "$(command -v decision-layer-mcp)"
claude mcp list
```

</details>

<details>
<summary><strong>Codex</strong></summary>

```bash
codex mcp add decision-layer \
  --env DL_API_URL="$DL_API_URL" \
  --env DL_LOCAL_MCP_TOKEN_FILE="$DL_LOCAL_MCP_TOKEN_FILE" \
  -- "$(command -v decision-layer-mcp)"
codex mcp list
```

</details>

새 세션에서 사용할 수 있는 Method를 보여 달라고 요청한 다음 위 캠페인 질문을 실행하세요. 답변의 Run 링크에서 분석 과정을 확인할 수 있습니다.

[Claude Desktop 연결·설정·문제 해결 →](https://github.com/IDK2-HC/decision-layer/blob/main/docs/ko/guides/mcp.md)

## 왜 Decision Layer인가요?

- **팀의 분석 노하우를 실행 가능한 절차로 만듭니다.** 함께 볼 지표, 비교 기간, 조사 순서와 다음 대상을 선택하는 기준을 정합니다.
- **검토한 Python 코드를 재사용합니다.** 기존 분석 코드나 모델 추론 코드를 Method로 등록하면, Agent가 입력을 선택하고 등록된 구현을 호출합니다.
- **분석 근거를 확인할 수 있습니다.** Run에 적용한 입력, Method·Recipe 버전, 쿼리 시도, 결과와 검증 내용을 남깁니다. 실패한 조회도 기록됩니다.
- **Web에서 절차를 작성하고 Agent로 실행합니다.** Web에서 Recipe를 작성·검증하고 Run 근거를 살펴볼 수 있습니다. 실제 분석의 시작과 이어서 진행은 연결한 Agent가 MCP로 수행합니다.

Semantic Layer는 지표의 의미와 조회 권한을 관리합니다. Decision Layer는 그 지표를 어떤 방법과 절차로 조사할지 관리합니다. 지표 계산식, 조인과 데이터 접근 규칙은 Semantic Layer에 둡니다.

## 작동 방식

```mermaid
flowchart LR
    A["AI Agent"] <-->|"MCP · 실행"| B["Decision Layer<br/>Methods · Recipes · Runs"]
    W["Web"] <-->|"작성 · 검증 · 근거 확인"| B
    B <-->|"권한이 적용된 조회"| C["Semantic Layer<br/>Cube"]
    C <--> D["회사 DB / 데이터 웨어하우스"]
```

| 구성 요소 | 역할 |
| --- | --- |
| **Python Method** | `SKILL.md`에 분석 절차를 설명하고 `method.py`의 `analyze(...)` 함수로 계산합니다. |
| **Skill Method** | `SKILL.md`만으로 작성합니다. Agent가 근거가 남는 조회나 결과 요약을 수행하도록 안내합니다. |
| **Recipe** | Method, 분석 지침과 단계 간 결과 연결을 묶어 저장한 절차입니다. |
| **Run** | 한 번의 분석에 사용한 질문, 입력, 쿼리, 결과와 검증을 살펴보는 기록입니다. |

데모에는 지표 조회·드릴다운·OLS·매칭용 기본 Method 4개가 들어 있습니다. 캠페인 전용 Method 4개와 `complete-journey-campaign-review` Recipe도 자동 등록됩니다. 팀에 필요한 Method를 추가해 Recipe로 조합할 수 있습니다. [Method 가이드 →](https://github.com/IDK2-HC/decision-layer/blob/main/docs/ko/guides/methods.md)

조회 Skill은 공통 실행 경로에서 범위와 권한을 확인하고 실제 수행한 쿼리를 기록합니다.

## 우리 팀의 분석 방법 추가하기

팀의 Method와 Recipe 원본을 함께 관리합니다. 예를 들어 다음처럼 파일을 배치할 수 있습니다.

```text
my_team/
├── methods/
│   └── rank_groups/
│       ├── SKILL.md
│       └── method.py
└── recipes/
```

`SKILL.md`에 계산이 하는 일을 적습니다.

```markdown
---
name: my_team.rank_groups
version: 1.0.0
description: 지표로 그룹별 순위를 매기고 동률을 유지합니다.
---

그룹, 지표 값과 순위를 반환합니다.
```

`method.py`에는 일반 Python 함수를 작성합니다.

```python
def analyze(data):
    return data.assign(rank=data["value"].rank(method="min", ascending=False))
```

연결한 Agent에게 두 파일을 보여 달라고 요청하고, 소스를 검토한 다음 MCP `save_method`로 저장합니다. 기본 단일 표 입력이라면 Recipe에서 지표는 `value`, 차원은 `group`에 연결합니다. Web 또는 MCP에서 Recipe를 저장하면 계획을 검증하고 통과한 버전을 즉시 활성화합니다. Agent에서 해당 버전을 실행하고 Web에서 근거를 확인하세요.

[작성 가이드](https://github.com/IDK2-HC/decision-layer/blob/main/docs/ko/guides/authoring.md) · [프로젝트 가이드](https://github.com/IDK2-HC/decision-layer/blob/main/docs/ko/guides/method-projects.md) · [Recipe 만들기](https://github.com/IDK2-HC/decision-layer/blob/main/docs/ko/guides/recipes.md) · [Python 작성 예제](https://github.com/IDK2-HC/decision-layer/tree/main/examples/methods/authoring)

## 현재 지원 범위

**알파 버전입니다.** 현재 연결하는 시멘틱 공급자는 **Cube REST API**입니다. 패키지에는 Web, MCP 어댑터와 예제 자산이 포함됩니다. 로컬 Docker 데모에 Python 격리 워커가 기본으로 포함됩니다. 공유 서비스에서는 애플리케이션 인증, 사용자 식별과 실행 격리를 별도로 구성해야 합니다.

분석 결과는 지표 정의, 데이터와 선택한 분석 방법에 따라 달라집니다. 실행 기록으로 이러한 선택을 확인할 수 있습니다. [아키텍처와 권한 경계](https://github.com/IDK2-HC/decision-layer/blob/main/docs/ko/ARCHITECTURE.md), [평가 계획](https://github.com/IDK2-HC/decision-layer/blob/main/docs/guides/evaluation.md), [파일럿 결과](https://github.com/IDK2-HC/decision-layer/blob/main/docs/guides/benchmark-pilot.md)를 참고하세요.

## 기여하기

재사용 가능한 Method, 업무별 Recipe, 작은 공개·합성 데이터 예제, 설치 경험과 문서 개선을 제안해 주세요.

- [문제 제보·활용 사례 제안](https://github.com/IDK2-HC/decision-layer/issues)
- [기여 안내](https://github.com/IDK2-HC/decision-layer/blob/main/CONTRIBUTING.md)
- [개발 환경과 검증 방법](https://github.com/IDK2-HC/decision-layer/blob/main/docs/ko/guides/development.md)

## 도입 지원·라이선스

데이터 연결, 분석 절차 작성이나 Agent 연동에 도움이 필요하면 [support@idk2.co.kr](mailto:support@idk2.co.kr)로 문의해 주세요.

[Apache 2.0](https://github.com/IDK2-HC/decision-layer/blob/main/LICENSE) · [HEARTCOUNT Decision Layer](https://www.heartcount.io/ko/technology/decision-layer)
