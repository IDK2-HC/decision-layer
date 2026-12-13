# Method에서 Recipe까지

[Cube](cube.md)가 연결된 팀에서 Method를 만듭니다. 조회와 해석에는 Skill Method를, 계산을 코드로 고정할 때는 Python Method를 선택합니다. 두 종류 모두 `SKILL.md`에 절차와 근거를 설명합니다. Python은 `method.py`의 일반 `analyze(data)`로 계산합니다. 새 단일 표의 열은 지표 `value`와 선택 차원 `group`입니다. 여러 표를 받는 함수는 [입력 계약](../reference/method-contract.md)에 표와 열의 역할을 선언합니다. 등록 전에는 Python 소스를 검토합니다.

1. Recipe에 Method를 순서대로 넣고 **이 단계에서 할 일**을 적습니다. `@` 메뉴에서 정확한 Cube 멤버를 선택하고 앞 결과를 어떻게 쓰는지 설명합니다.
2. **저장**을 누르면 서버가 계획을 검사하고 새 버전을 활성화합니다. 문제가 표시되면 해당 단계의 지침을 수정합니다.
3. Web에서 **실행 계획 확인**으로 바인딩과 전달을 확인합니다. 실제 데이터를 확인할 때는 [연결된 Codex](mcp.md)에서 기간과 저장 버전을 지정해 실행합니다. [실행 기록과 근거](runs.md)에서 실제 쿼리와 전달값을 확인합니다.

Codex에서는 `save_method`로 검사와 버전 활성화를 한 번에 요청합니다. Python은 `method.py`와 `SKILL.md`를 함께 제출합니다. Recipe는 `save_recipe`로 저장하며, 업데이트할 때 활성 `base_version`을 전달합니다. 확인이 필요하면 `preview_recipe`에 저장 버전과 기간을 전달해 별도 Run을 실행합니다.

## 게시 전 작성 사전검사

MCP에서 `check_authoring`이 보이면 미등록 Method 원문 전체와 Recipe, 현재 활성 버전을 함께 보냅니다. 현재 권한으로 보이는 데이터 정의와 단계 연결을 확인합니다. Python 로딩, 업무 데이터 조회, 실행 이력 생성과 저장은 하지 않습니다.

반환된 흐름도, 단계별 표, 마지막 질문을 한 번만 표시합니다. Mermaid를 지원하지 않으면 `format: text`를 사용합니다. 확인 필요나 보류 상태에서는 해당 문제만 확인합니다.

흐름이 맞다는 답을 받으면 정확한 사본에 `phase: before_save`를 사용합니다. 원문을 요청받으면 `source`와 `expected_review_sha256`을 전달합니다. 저장 동의를 받은 뒤 `publication_order` 순서대로 정의·데이터 지문과 함께 `save_method`를 호출합니다. 정확한 Recipe, 활성 버전, `expected_plan_fingerprint` 및 반환된 `catalog_review`와 함께 `save_recipe`를 호출합니다. Python은 승인한 원문에만 `reviewed: true`를 사용합니다. 일부만 게시됐다면 같은 묶음을 다시 검사해 남은 버전부터 재개합니다. 지문이 달라졌다면 바뀐 사본을 다시 검토합니다. 샘플 실행은 별도로 승인받습니다.

이 도구가 없는 기존 연결에서는 게시된 Method로 Web 실행 계획을 확인하거나, 승인 뒤 기존 MCP 저장 도구를 사용합니다.
