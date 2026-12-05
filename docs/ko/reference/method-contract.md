# Python Method 입력 계약

[단일 표 예제](../tutorials/write-your-method.md)는 기본 지표 `value`와 선택 차원
`group`을 사용합니다. 표나 열에 이름을 지정할 때만 Python Method의
`SKILL.md`에 `data_inputs`를 선언합니다.

```yaml
---
name: analysis.weekly_change
version: 1.0.0
description: 두 주의 매출 합계를 비교한다.
data_inputs:
  current:
    columns:
      revenue: {kind: measure, data_type: number}
    period_parameter: current_week
  previous:
    columns:
      revenue: {kind: measure, data_type: number}
    period_parameter: previous_week
---
```

```python
def analyze(current, previous):
    return {"value": float(current.revenue.sum() - previous.revenue.sum())}
```

표 이름은 Python 함수의 필수 인자와 일치해야 합니다. 선언한 열 이름은
DataFrame에서 그대로 사용합니다. 실제 Cube 멤버와 조회 기간은 Recipe에서 연결합니다.
선택 계산 인자에는 일반 Python 기본값을 사용합니다.

개체 단위 분석에는 열 하나를 `kind: entity`로 선언하고, 표의 `entity`에 그 이름을
지정합니다. 공급자가 개체 단위 조회를 지원해야 합니다. 최소 표본과 모든 조회
결과의 수신이 필요할 때는 각각 `minimum_rows`와 `require_complete`를 설정합니다.

함수는 DataFrame, JSON 행 또는 추정치를 반환합니다. JSON 객체의 숫자 `value`는
추정치로 표시되고 나머지 필드도 확인할 수 있습니다.
[기본 OLS·matching 구현](https://github.com/IDK2-HC/decision-layer/tree/main/src/decision_layer/starters/methods)에서 입력 선언과 데이터 검사를 볼 수 있습니다.
