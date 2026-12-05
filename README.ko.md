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

데모는 Complete Journey를 PostgreSQL에 적재하고 Cube, Web, Python 격리 워커를 시작합니다. 첫 실행에는 이미지와 데이터를 받는 시간이 필요합니다. 설치가 끝나면 Web의 Recipe 목록에서 네 단계 캠페인 튜토리얼을 열 수 있습니다.

`Ctrl+C`로 종료합니다. 같은 폴더에서 `decision-layer demo`를 다시 실행하면 기존 데이터와 실행 기록을 유지한 채 시작합니다.

[설치 가이드](https://github.com/IDK2-HC/decision-layer/blob/main/docs/ko/guides/quickstart.md) · [회사 Cube 연결하기](https://github.com/IDK2-HC/decision-layer/blob/main/docs/ko/guides/cube.md)

## AI Agent 연결하기

Claude Code, Codex 등 MCP 클라이언트를 연결하면 직접 질문할 수 있습니다. 모델 연결과 사용 권한은 AI 클라이언트에서 준비합니다.

데모의 터미널에 표시된 MCP 연결 명령을 사용하세요. Agent에게 **2001년 1~6월의 캠페인 8**을 대상으로 튜토리얼을 실행하고, 이전 구매 패턴을 반영한 두 가구 집단의 이후 수취액 차이를 비교해 달라고 합니다. 응답의 Run 링크에서 후보 선택, 전달 값, 조회 근거와 OLS 결과를 확인합니다.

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

`SKILL.md`에 절차와 결과를 적고, Python 계산에는 `method.py`에 `analyze(data)`를 작성합니다. Agent에서 검토한 파일을 `save_method`로 저장하고 Recipe에 연결합니다. Web은 저장 시 실행 계획을 검증합니다. 실행과 재개는 Agent에서 하며, Web에서 Run 근거를 확인할 수 있습니다.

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
