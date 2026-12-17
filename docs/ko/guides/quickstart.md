---
title: 설치하고 시작하기
description: 내장 샘플을 시작하고 AI Agent에서 실행합니다.
---

# 설치하고 시작하기

**Python 3.11 이상**과 **Docker Engine·Compose v2**가 필요합니다. 빈 폴더에서 실행하세요.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install decision-layer
decision-layer demo
```

데모 시작 안내와 서버·MCP 메시지는 기본으로 한국어를 사용합니다. 영어로 전환하려면 `DL_LOCALE=en decision-layer demo`로 시작하고 MCP 클라이언트 설정에도 `DL_LOCALE=en`을 넣으세요. 웹 화면의 언어는 화면에서 선택할 수 있습니다.

Complete Journey를 내려받아 PostgreSQL에 적재하고 Cube와 Python 격리 워커를 기동합니다. 터미널에 로컬 Web 주소와 MCP 연결 방법이 표시됩니다. 처음 시작하면 튜토리얼 Recipe가 준비되고 분석 기록은 비어 있습니다.

## 캠페인 튜토리얼 실행하기

터미널에 표시된 로컬 MCP에 Agent를 연결하세요. 튜토리얼 Recipe로 **캠페인 8의 대상·비대상 가구의 이후 수취액 차이**를 이전 수취액과 구매 빈도로 조정해 달라고 요청합니다. 기간은 **2001년 1~6월**입니다.

1. Python이 후보 캠페인을 순위로 정리합니다. Agent는 선택한 캠페인과 이유를 기록합니다.
2. Skill이 같은 캠페인을 Cube에서 확인하고 조회 근거를 남깁니다.
3. 격리된 Python이 확인된 캠페인으로 OLS를 계산합니다.
4. Skill이 결과와 한계, 다음 확인 사항을 기존 근거에 연결합니다.

Agent가 알려준 Run을 Web에서 열어 후보, 두 전달, 조회 근거와 **2,008개 관측치**, **약 +32.4658의 조정된 연관성**을 확인합니다. 관측 자료의 비교입니다. 선택 실습에서 매칭을 적용하면 겹침이 부족한 경우도 확인할 수 있습니다.

## 내 Method 저장하고 실행하기

`SKILL.md`와 `analyze(data)`를 담은 `method.py`를 작성합니다. Agent에 검토한 소스를 `save_method`로 저장해 달라고 요청합니다. Recipe에 추가해 저장한 뒤 Agent로 실행하고 Web에서 근거를 확인합니다. Web의 실행 계획 확인은 메타데이터로 검증합니다.

`Ctrl+C`로 종료합니다. 같은 폴더에서 `decision-layer demo`를 실행하면 기존 데이터와 Run을 이어서 확인할 수 있습니다.

데이터 출처는 [Complete Journey 안내](https://github.com/IDK2-HC/decision-layer/blob/main/examples/complete-journey/README.ko.md)를 참고하세요.
