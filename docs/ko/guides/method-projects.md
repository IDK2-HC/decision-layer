# Method 프로젝트

프로젝트를 만들면 Method와 Recipe를 버전 관리할 수 있습니다.

```bash
decision-layer init my_team
cd my_team
decision-layer new python rank
decision-layer check
decision-layer test
```

Python Method 디렉터리에는 `SKILL.md`와 `method.py`가 들어갑니다.
Skill에는 `SKILL.md`를 사용합니다. `decision-layer.yaml`은 프로젝트를 식별하고,
`recipes/`에는 재사용할 절차가 있습니다.
[Python 예제](../tutorials/write-your-method.md)에서 시작해
[Recipe](authoring.md)로 실행을 구성하세요.

프로젝트 원본과 서버가 관리하는 Method 버전은 별도로 관리됩니다.
MCP로 서버 버전을 갱신하기 전에 변경할 원본을 검토하세요.
패키지를 업그레이드해도 기존 프로젝트 파일은 보존됩니다.
