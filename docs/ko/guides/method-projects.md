# 프로젝트와 SDK 호환성

새 Web·Codex 작성은 [Method에서 Recipe까지](authoring.md)를 따라 진행합니다.

```bash
decision-layer init my_team
cd my_team
python -m pip install -e '.[test]'
decision-layer check
decision-layer test
decision-layer serve --reload
```

기존 Python 프로젝트와 스타터는 [Method API](../reference/method-contract.md)의 등록 방식을 계속 사용할 수 있습니다. 일반 Python 형식을 파일로 배포할 때는 검사한 릴리스 메타데이터를 작성 파일과 함께 배포합니다. Web 편집은 서버의 별도 버전을 만들며, 설치된 Git 파일은 별도 관리합니다.

## Skill 작성

[통합 작성 가이드](authoring.md)를 확인하세요.

## Recipe 작성

[통합 작성 가이드](authoring.md)를 확인하세요.
