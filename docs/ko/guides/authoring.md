# Method에서 Recipe까지

[Cube](cube.md)가 연결된 팀에서 Method를 만듭니다. 조회와 해석에는 Skill Method를, 계산을 코드로 고정할 때는 Python Method를 선택합니다. 두 종류 모두 `SKILL.md`에 절차와 근거를 설명합니다. Python은 `method.py`의 일반 `analyze(data)`로 계산합니다. 새 단일 표의 열은 지표 `value`와 선택 차원 `group`입니다. 여러 표를 받는 함수는 [입력 계약](../reference/method-contract.md)에 표와 열의 역할을 선언합니다. 등록 전에는 Python 소스를 검토합니다.

1. Recipe에 Method를 순서대로 넣고 **이 단계에서 할 일**을 적습니다. `@` 메뉴에서 정확한 Cube 멤버를 선택하고 앞 결과를 어떻게 쓰는지 설명합니다.
2. **저장**을 누르면 서버가 계획을 검사하고 새 버전을 활성화합니다. 문제가 표시되면 해당 단계의 지침을 수정합니다.
3. Web에서 **실행 계획 확인**으로 바인딩과 전달을 확인합니다. 실제 데이터를 확인할 때는 [연결된 Codex](mcp.md)에서 기간과 저장 버전을 지정해 실행합니다. [실행 기록과 근거](runs.md)에서 실제 쿼리와 전달값을 확인합니다.

Codex에서는 `save_method`로 검사와 버전 활성화를 한 번에 요청합니다. Python은 `method.py`와 `SKILL.md`를 함께 제출합니다. Recipe는 `save_recipe`로 저장하며, 업데이트할 때 활성 `base_version`을 전달합니다. 확인이 필요하면 `preview_recipe`에 저장 버전과 기간을 전달해 별도 Run을 실행합니다.
