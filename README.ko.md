# HEARTCOUNT Decision Layer

**우리 팀의 분석 노하우를 AI Agent가 실행하도록.**

Decision Layer는 Semantic Layer 위에서 분석 방법과 절차를 재사용하는 오픈소스 프레임워크입니다. 업무 질문을 어떤 기준과 순서로 조사할지 정하고, AI Agent가 검토된 방법으로 새 데이터를 분석하게 합니다. 분석에 사용한 쿼리와 단계별 결과는 실행 기록에서 확인할 수 있습니다.

[![PyPI](https://img.shields.io/pypi/v/decision-layer)](https://pypi.org/project/decision-layer/)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue)](https://github.com/IDK2-HC/decision-layer/blob/main/pyproject.toml)
[![License: Apache 2.0](https://img.shields.io/badge/License-Apache_2.0-blue.svg)](https://github.com/IDK2-HC/decision-layer/blob/main/LICENSE)

[빠른 시작](#빠른-시작) · [AI Agent 연결](#ai-agent-연결하기) · [분석 방법 추가](#우리-팀의-분석-방법-추가하기) · [문서](https://decision-layer-docs.vercel.app/ko/) · [English](https://github.com/IDK2-HC/decision-layer/blob/main/README.md)

## 분석 예시

연결한 AI Agent에게 다음과 같이 질문해 보세요.

> 샘플의 2001년 2월 데이터를 기준으로 소매점 수취액이 가장 큰 상품 부문을 찾고, 해당 부문의 매장별 수취액을 보여줘.

분석은 재사용할 수 있는 절차로 이어집니다.

```text
상품 부문별 수취액 조회
    → 조회 결과에서 수취액이 가장 큰 부문 선택
    → 선택한 부문의 매장별 수취액 조회
    → Run에서 분석 결과와 근거 쿼리 확인
```

이 분석을 **Recipe**로 저장하면 다른 기간에도 같은 절차를 실행할 수 있습니다. 데이터를 다시 조회하고, 해당 기간의 결과에 따라 조사 대상을 선택합니다. 실행할 때마다 별도의 **Run(실행 기록)**이 생겨 무엇을 선택했고 어떻게 계산했는지 확인할 수 있습니다.

기본 데모는 공개 소매 데이터인 Complete Journey로 이 흐름을 보여줍니다. 분석 날짜는 예제용 달력을 적용한 값입니다. [샘플 데이터와 지표 정의 보기 →](https://github.com/IDK2-HC/decision-layer/blob/main/examples/complete-journey/README.ko.md)

## 빠른 시작

**Python 3.11 이상**과 **Compose v2를 사용할 수 있는 실행 중인 Docker**가 필요합니다. 빈 폴더에서 실행하세요.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install decision-layer
decision-layer demo
```

Windows PowerShell에서는 `.\.venv\Scripts\Activate.ps1`로 가상환경을 활성화합니다.

데모는 PostgreSQL, Cube, 샘플 데이터와 Decision Layer 관리자 화면을 준비합니다. 스크립트로 분석 절차를 실행하고 결과를 기록하므로 회사 데이터나 LLM API 키 없이 살펴볼 수 있습니다. 첫 실행은 이미지와 데이터를 내려받으므로 몇 분 이상 걸릴 수 있습니다.

- **[Recipe](http://127.0.0.1:8000/ui/recipes):** 저장된 분석 절차를 확인합니다.
- **[Run](http://127.0.0.1:8000/ui/runs):** 1월과 2월의 실행 기록을 열어 결과와 쿼리를 확인합니다.

`Ctrl+C`로 종료합니다. 같은 폴더에서 `decision-layer demo`를 다시 실행하면 기존 데이터와 실행 기록을 유지한 채 시작합니다.

[설치 가이드](https://github.com/IDK2-HC/decision-layer/blob/main/docs/ko/guides/quickstart.md) · [회사 Cube 연결하기](https://github.com/IDK2-HC/decision-layer/blob/main/docs/ko/guides/cube.md)

## AI Agent 연결하기

Claude Code, Codex 등 MCP 클라이언트를 연결하면 직접 질문할 수 있습니다. 모델 연결과 사용 권한은 AI 클라이언트에서 준비합니다.

데모 서버를 켜 둔 상태에서 새 터미널을 열고, **설치에 사용한 가상환경**을 활성화하세요. 사용하는 클라이언트에 MCP 어댑터를 등록합니다.

<details>
<summary><strong>Claude Code</strong></summary>

```bash
claude mcp add --scope user \
  --env DL_API_URL=http://127.0.0.1:8000 \
  --env DL_WEB_URL=http://127.0.0.1:8000/ui \
  --transport stdio decision-layer -- "$(command -v decision-layer-mcp)"
```

</details>

<details>
<summary><strong>Codex</strong></summary>

```bash
codex mcp add decision-layer \
  --env DL_API_URL=http://127.0.0.1:8000 \
  --env DL_WEB_URL=http://127.0.0.1:8000/ui \
  -- "$(command -v decision-layer-mcp)"
```

</details>

AI 클라이언트를 다시 시작하고, 사용할 수 있는 지표와 분석 방법을 보여 달라고 요청하세요. 이어서 위의 샘플 질문을 실행하고, 답변의 Run 링크에서 분석 과정을 확인합니다.

[Claude Desktop 연결·설정·문제 해결 →](https://github.com/IDK2-HC/decision-layer/blob/main/docs/ko/guides/mcp.md)

## 왜 Decision Layer인가요?

- **팀의 분석 노하우를 실행 가능한 절차로 만듭니다.** 함께 볼 지표, 비교 기간, 조사 순서와 다음 대상을 선택하는 기준을 정합니다.
- **검토한 Python 코드를 재사용합니다.** 기존 분석 코드나 모델 추론 코드를 Method로 등록하면, Agent가 입력을 선택하고 등록된 구현을 호출합니다.
- **분석 근거를 확인할 수 있습니다.** Run에 적용한 입력, Method·Recipe 버전, 쿼리 시도, 결과와 검증 내용을 남깁니다. 실패한 조회도 기록됩니다.
- **여러 인터페이스에서 같은 분석을 활용합니다.** Web·Python·REST·MCP가 같은 실행 모델을 사용하므로, 사람과 App·Agent를 위해 분석 구현을 각각 만들 필요가 줄어듭니다.

Semantic Layer는 지표의 의미와 조회 권한을 관리합니다. Decision Layer는 그 지표를 어떤 방법과 절차로 조사할지 관리합니다. 지표 계산식, 조인과 데이터 접근 규칙은 Semantic Layer에 둡니다.

## 작동 방식

```mermaid
flowchart LR
    A["AI Agent / App"] <-->|"MCP 또는 REST"| B["Decision Layer<br/>Methods · Recipes · Runs"]
    B <-->|"권한이 적용된 조회"| C["Semantic Layer<br/>Cube"]
    C <--> D["회사 DB / 데이터 웨어하우스"]
```

| 구성 요소 | 역할 |
| --- | --- |
| **Method** | 재사용할 수 있는 하나의 계산 또는 분석 Skill입니다. Python Method는 계산을 수행하고, Skill Method는 AI가 기록이 남는 조회를 수행하도록 안내합니다. |
| **Recipe** | Method, 분석 지침과 단계 간 입력 연결을 묶어 저장한 분석 절차입니다. |
| **Run** | 한 번의 실행에 사용한 질문, 입력, 분석 단계, 쿼리, 결과와 검증 내용을 확인하는 기록입니다. |

기본 라이브러리에는 지표 조회·항목별 분석 Skill과 OLS 회귀·매칭 Python 계산이 포함됩니다. 팀에 필요한 Method를 추가하고 Recipe로 조합할 수 있습니다. [Method 가이드 →](https://github.com/IDK2-HC/decision-layer/blob/main/docs/ko/guides/methods.md)

Skill로 분석 지침을 전달하고, Decision Layer에 저장한 Recipe를 실행 도구로 활용할 수 있습니다. 조회를 실행하는 Skill은 공통 실행 경로를 통해 범위와 권한을 확인하고, 실제 수행한 쿼리를 기록합니다.

## 우리 팀의 분석 방법 추가하기

새 터미널에서 같은 가상환경을 활성화하고 팀의 분석 정의를 관리할 프로젝트를 만듭니다. 데모는 켜둔 채 진행할 수 있습니다.

```bash
decision-layer init my_team
cd my_team
decision-layer new python rank_groups
```

`methods/rank_groups/method.py`에 계산 함수와 필요한 데이터 항목을 작성합니다.

```python
from decision_layer.methods import Column, DataInput, python_method


def rank_groups(data, descending=True):
    """Rank observed groups by a selected metric, retaining ties."""
    return data.assign(
        rank=data["value"].rank(method="min", ascending=not descending)
    )


METHOD = python_method(
    rank_groups,
    name="my_team.rank_groups",
    version="1.0.0",
    inputs={
        "data": DataInput(
            columns={
                "value": Column(source="measure"),
                "group": Column(source="dimension"),
            }
        )
    },
)
```

이 Method를 사용할 때 연결된 시멘틱 카탈로그에서 `value`에 사용할 지표와 `group`에 사용할 차원을 선택합니다. Decision Layer가 해당 정의와 권한으로 데이터를 조회하고, 함수를 호출한 뒤 실행 내용을 기록합니다.

```bash
decision-layer check
decision-layer list
```

새 프로젝트의 Method는 데모와 별도로 관리됩니다. 두 서버를 함께 실행하려면 새 프로젝트에 다른 포트를 지정하세요.

```bash
decision-layer serve --reload --port 8001
```

[새 프로젝트의 관리자 화면](http://127.0.0.1:8001/ui/)을 엽니다. MCP로 사용하려면 클라이언트 설정의 `DL_API_URL`을 `http://127.0.0.1:8001`, `DL_WEB_URL`을 `http://127.0.0.1:8001/ui`로 변경합니다. 기본 포트 8000을 사용하려면 데모를 종료한 뒤 `decision-layer serve --reload`로 실행하세요.

[Cube를 연결](https://github.com/IDK2-HC/decision-layer/blob/main/docs/ko/guides/cube.md)한 뒤 관리자 화면에서 Method를 선택하거나, 연결한 Agent에게 사용을 요청하세요. 반복 분석에 적용하기 전에 계산 함수의 변경 내용을 검토하고 테스트합니다.

프로젝트에서 수정할 수 있는 정의를 함께 관리합니다.

```text
my_team/
├── decision-layer.yaml
├── methods/
│   ├── metric_lookup/SKILL.md
│   ├── drilldown/SKILL.md
│   └── rank_groups/method.py
└── recipes/
```

이 파일들을 Git으로 관리하세요. 완료된 Run에서 **Recipe로 등록**을 선택하거나 관리자 화면에서 Recipe를 만들 수 있습니다. 이전 단계에서 선택한 결과가 다음 조회 대상을 정해야 한다면, 단계 간 입력을 명시적으로 연결합니다.

[프로젝트 가이드](https://github.com/IDK2-HC/decision-layer/blob/main/docs/ko/guides/method-projects.md) · [Recipe 만들기](https://github.com/IDK2-HC/decision-layer/blob/main/docs/ko/guides/recipes.md) · [Python 작성 예제](https://github.com/IDK2-HC/decision-layer/tree/main/examples/methods/authoring)

## 현재 지원 범위

**알파 버전입니다.** 현재 연결하는 시멘틱 공급자는 **Cube REST API**입니다. 패키지에는 관리자 화면, MCP 어댑터와 기본 Method가 포함됩니다. 로컬이나 격리된 평가 환경에서 사용하세요. 공유 서비스로 운영하려면 애플리케이션 인증, 사용자 식별과 실행 격리를 별도로 구성하고 검증해야 합니다.

분석 결과는 지표 정의, 데이터와 선택한 분석 방법에 따라 달라집니다. 실행 기록으로 이러한 선택을 확인할 수 있습니다. [아키텍처와 권한 경계](https://github.com/IDK2-HC/decision-layer/blob/main/docs/ko/ARCHITECTURE.md), [평가 계획](https://github.com/IDK2-HC/decision-layer/blob/main/docs/guides/evaluation.md), [파일럿 결과](https://github.com/IDK2-HC/decision-layer/blob/main/docs/guides/benchmark-pilot.md)를 참고하세요.

## 기여하기

재사용 가능한 Method, 업무별 Recipe, 작은 공개·합성 데이터 예제, 설치 경험과 문서 개선을 제안해 주세요.

- [문제 제보·활용 사례 제안](https://github.com/IDK2-HC/decision-layer/issues)
- [기여 안내](https://github.com/IDK2-HC/decision-layer/blob/main/CONTRIBUTING.md)
- [개발 환경과 검증 방법](https://github.com/IDK2-HC/decision-layer/blob/main/docs/ko/guides/development.md)

## 도입 지원·라이선스

데이터 연결, 분석 절차 작성이나 Agent 연동에 도움이 필요하면 [support@idk2.co.kr](mailto:support@idk2.co.kr)로 문의해 주세요.

[Apache 2.0](https://github.com/IDK2-HC/decision-layer/blob/main/LICENSE) · [HEARTCOUNT Decision Layer](https://www.heartcount.io/ko/technology/decision-layer)
