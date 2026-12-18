# Python Method 만들기

`decision-layer init`으로 만든 프로젝트에서 `decision-layer new python rank`를
실행합니다. 생성된 디렉터리에 `SKILL.md`, `method.py`, `test_method.py`가 있습니다.
`python -m pip install -e '.[test]'`로 프로젝트의 테스트 의존성을 설치한 뒤
`decision-layer test`로 포함된 합성 데이터 검증을 실행합니다.

```yaml
---
name: my_team.rank
version: 1.0.0
description: 선택한 지표로 그룹의 순위를 매기고 동률을 유지한다.
---
```

선언 아래에 결과를 어떻게 확인하고 언제 분석을 멈출지 적습니다.
`method.py`에는 계산 함수를 작성합니다.

```python
def analyze(data, descending=True):
    return data.assign(
        rank=data["value"].rank(method="min", ascending=not descending)
    )
```

기본 표에는 `value`가 들어오고, `group`은 선택 항목입니다. 작은 DataFrame으로
함수를 직접 테스트하고 `decision-layer check`로 프로젝트 파일을 확인합니다.
실제 분석은 [MCP 클라이언트](../guides/mcp.md)를 연결하고, 검토한 소스를 저장한 뒤
[Recipe](../guides/authoring.md)에서 Method를 바인딩해 실행합니다.

다중 표, 개체 단위 데이터, 이름을 붙인 시멘틱 역할은
[입력 계약](../reference/method-contract.md)을 참고하세요.
