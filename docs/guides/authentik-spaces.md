# authentik 그룹 조회와 DL 팀 권한

DL의 **팀 및 권한** 화면(`/ui/access`)에서 authentik 그룹·사용자를 조회하고,
그룹명으로 팀 사용자·관리자를 지정합니다. 그룹과 사용자는 authentik에서 생성·관리합니다.
DL은 authentik에 쓰지 않습니다. 팀 ID는 자동 생성되며 운영자는 이름만 입력합니다.

## 1. authentik 설정

1. 실제 그룹을 만듭니다. 예: `example-admins`, `marketing-members`, `marketing-managers`, `sales-managers`.
   운영 계정을 `example-admins`에, 분석 계정을 각 팀 그룹에 추가합니다.
   **사용자 속성 `cube_groups`만 지정한 기존 PoC 계정은 실제 그룹에도 가입해야 합니다.**
2. DL 애플리케이션의 접근 바인딩/정책이 이 계정의 로그인을 허용하도록 설정합니다.
   기존 정책이 사용자 속성의 두 값만 허용한다면 함께 변경합니다.
   authentik의 앱 접근 허용과 DL 팀 접근 허용은 각각 필요합니다.
3. 조회용 서비스 계정과 API Token을 만들고 `authentik_core.view_user`,
   `authentik_core.view_group` 권한만 부여합니다. 관리자/수정/사용자 전환 권한은 필요 없습니다.
   조회 대상으로 삼을 사용자·그룹을 볼 수 있는지 확인합니다.
4. Customization → Property Mappings에서 **Scope Mapping**을 추가합니다.
   Scope name: `dl_identity`. Expression:

   ```python
   return {"dl_user_id": request.user.pk}
   ```

   DL의 OAuth2/OIDC Provider에 이 매핑을 선택하고 **Include claims in id_token**을 켭니다.
   `DL_OIDC_SCOPES`에 `dl_identity`를 추가합니다. `dl_user_id`는 정수여야 합니다.
   DL은 이 검증된 claim으로 디렉터리의 동일 사용자를 조회합니다.
   OIDC `sub`를 사용자 PK로 추측하거나 이름/이메일로 계정을 연결하지 않습니다.
   사람마다 이 ID를 입력할 필요는 없습니다.

공식 문서: [서비스 계정과 API Token](https://docs.goauthentik.io/users-sources/user/account-types/service-accounts/),
[Scope 매핑](https://docs.goauthentik.io/add-secure-apps/providers/property-mappings/),
[그룹 조회](https://api.goauthentik.io/reference/core-groups-list/),
[사용자 조회](https://api.goauthentik.io/reference/core-users-list/).

## 2. DL 서버와 Cube 설정

기존 OIDC/세션/Cube 서명 키 설정에 다음을 추가합니다. 토큰은 서버 환경변수/시크릿에만 둡니다.

```dotenv
DL_AUTHENTIK_URL=https://auth.example.com
DL_AUTHENTIK_API_TOKEN=<조회용 서비스 계정의 API Token>
DL_AUTHENTIK_USER_ID_CLAIM=dl_user_id
DL_OIDC_SCOPES=openid profile email cube_groups dl_identity
DL_ADMIN_GROUPS=example-admins
DL_CUBE_GROUPS_MODE=identity
```

`DL_AUTHENTIK_URL`은 `/application/o/...` issuer 경로가 없는 authentik의 HTTPS origin입니다.
그룹·사용자 조회는 고정된 `/api/v3/core/groups/`, `/api/v3/core/users/` 아래로만 나갑니다.
페이지를 넘겨 조회하며 리다이렉트에 API Token을 전달하지 않습니다.

먼저 **Cube access_policy의 그룹명을 실제 authentik 그룹명과 맞춥니다.**
예를 들어 `marketing-members`, `marketing-managers` 각각에 필요한 모델·행 권한을 부여합니다.
DL이 서명한 Cube JWT의 `cube_groups`/`cubeGroups`에는 현재 실제 그룹명이 그대로 들어갑니다.
DL 팀 관리자 지정만으로 Cube 데이터 권한이 추가되지는 않습니다. 기존 `admin`/`guest`
정책만 남겨두면 identity 모드에서 쿼리가 거절될 수 있습니다.

기존 PoC는 기본 `legacy` 모드로 유지됩니다. 디렉터리 연동은 `identity` 모드와 함께만
활성화할 수 있습니다. 설정 후 서버를 새 소스로 재시작하고 기존 사용자는 다시 로그인합니다.
이전 세션·토큰에는 `dl_user_id`가 없으므로 연동 후 재발급이 필요합니다.
PoC 이미지/실행 컨테이너는 소스 수정으로 자동 갱신되지 않습니다.
Cube WebApp의 별도 OIDC 흐름은 이 DL 설정으로 변경되지 않습니다.

## 3. 팀 만들기와 실제 사용

운영 관리자 계정으로 로그인 → **팀 및 권한** → **팀 만들기**.
기존 팀은 자동 선택되며 **권한 편집 → 그룹 연결**에서 그룹을 검색합니다.
연결할 그룹의 역할을 선택한 뒤 **변경 사항 저장**을 누릅니다:

| 팀 이름 | authentik 그룹 | DL 역할 |
|---|---|---|
| 마케팅 | marketing-members | 팀 사용자 |
| 마케팅 | marketing-managers | 팀 관리자 |
| 영업 | sales-managers | 팀 관리자 |

팀 사용자: 해당 팀의 Recipe 조회·실행.
팀 관리자: 해당 팀의 Recipe 수정·게시·보관/복원, 등록 그룹의 구성원·권한 변경 이력 조회.
운영 관리자: 팀 생성·그룹 역할 지정, 전체 디렉터리 조회·계정별 권한 미리보기.
팀 관리자는 자기 권한 경계를 변경하거나 다른 팀 사용자를 조회할 수 없습니다.
여러 그룹이 일치하면 관리자 역할이 우선합니다. 직접 그룹 소속을 사용하며 부모 그룹
역할을 DL에서 별도로 추론하지 않습니다.

새 Recipe의 편집 화면에서 **팀**을 선택하고 저장합니다.
팀이 없는 기존 Recipe는 배포 공통이며, 기존 전역 편집/게시 권한을 따릅니다.
저장한 Recipe의 팀은 버전 사이에서 바꿀 수 없습니다. 다른 팀으로 가져오려면
새 이름의 복사본으로 저장합니다. 동일 Recipe의 이전 버전을 통한 권한 우회를 막습니다.
팀·그룹 바인딩·변경 이력은 `DL_DATABASE_URL` DB에, Recipe 본문과 `space` 참조는
기존 `DL_RECIPES_DIR`의 버전별 YAML에 저장됩니다. SQLite/PostgreSQL을 지원합니다.
관리 UI가 발급받은 Token이나 authentik 사용자 속성 원본을 DB에 복사하지 않습니다.

설치된 Python Method·Skill은 배포 공통 자산입니다. 팀별 Markdown Skill의 등록·게시는
아래 공통·팀 분석 도구 절차를 사용합니다. 공유 모드에서 Python 코드 업로드는 허용하지 않습니다.
Run은 개인 소유를 유지하며 팀 관리자도 다른 사람의 비공개 Run을 읽을 수 없습니다.
Run의 caller에는 실행 당시 원래 IdP 그룹과 DL 팀 역할, Cube 전달 그룹이 남습니다.
권한 설정 변경 이력에는 변경 전후 값과 변경한 계정·그룹이 저장됩니다.

## 4. 계정별 테스트

**미리보기:** 운영 관리자가 **팀 및 권한 → 사용자 권한**에서 사용자 검색 → 선택.
현재 그룹, 팀별 조회·관리 허용 여부, Cube로 전달될 그룹을 보여 줍니다.
해당 사용자로 쿼리하거나 사용자를 전환하지 않습니다.

**실제 계정:** 다른 브라우저 프로필/시크릿 창에서 해당 계정으로 로그인 → 같은 화면에서
**내 계정 → 데이터 접근 확인** 실행. 팀 관리 화면에서 본인의 팀 역할을 확인하고,
팀 지식에서 가이드 조회·게시와 메모 제안·검토 기능을 직접 사용합니다.
Cube 테스트는 그 계정의 토큰으로 `/meta`를 조회하며 모델 접근을 확인합니다.
행 제한까지 확인하려면 계정별로 동일한 Recipe를 실행하고 실제 결과를 비교합니다.

| 실제 로그인 계정 | 마케팅 조회·실행 | 마케팅 수정·게시 | 전체 디렉터리 |
|---|---|---|---|
| marketing-members 소속 | 허용 | 거부 | 거부 |
| marketing-managers 소속 | 허용 | 허용 | 거부 |
| sales-managers 소속 | 거부 | 거부 | 거부 |
| 비활성/허용 그룹 없음 | 로그인 거부 | 거부 | 거부 |

REST/PAT에서도 동일하게 확인할 수 있습니다. Token은 본인 `/auth/tokens`에서 발급합니다.

```sh
curl -H "Authorization: Bearer $DL_PERSONAL_TOKEN" "$DL_URL/me/permissions"
curl -X POST -H "Authorization: Bearer $DL_PERSONAL_TOKEN" \
  -H 'Content-Type: application/json' -d '{"action":"manage"}' \
  "$DL_URL/spaces/$SPACE_ID/permissions:check"
```

MCP에서는 `get_my_permissions`로 본인 팀·역할을 확인합니다.
`get_recipe(from_run=run_id)`에서 편집할 후보를 가져오고, `save_recipe(recipe=...)`로 저장합니다. 저장에는 해당 팀 관리자 권한이 필요합니다.
실행과 Recipe 조회/게시도 공통 REST·RunEngine 검사를 통과해야 합니다.

연동 모드에서는 Web·REST·MCP 요청마다 authentik에서 활성 상태·현재 그룹을 다시 확인하고
DL 역할을 재계산합니다. 그룹 제거·역할 바인딩 변경은 다음 요청에 반영됩니다.
조회 장애 시 이전 값으로 허용하지 않습니다. 이미 시작한 실행/발급된 짧은 Cube JWT를
회수하는 기능은 아닙니다. 디렉터리를 연결하지 않은 기존 모드는 로그인 시점의 그룹과
기존 세션·Token 수명을 따릅니다.

자동 검증은 `tests/unit/test_authentik_spaces.py`에서 서명된 OIDC 로그인부터 쿠키/PAT,
디렉터리 조회, 역할 변경·비활성화, Recipe 실행·수정 제한, 비공개 Run까지 확인합니다.
이 테스트의 authentik 응답은 격리된 모형이며 운영 계정 검증을 대신하지 않습니다.

## Git에서 관리하는 공통·팀 분석 도구

`/ui/methods`는 배포된 분석 지침(SKILL.md)과 Python 함수를 조회·실행하는 화면입니다.
도구 등록·개선 제안·승인·반려·게시 기능은 제공하지 않습니다. 파일을 Git에서 수정하고
프로젝트 검사를 거친 뒤 배포합니다. 팀의 Git 운영 방식에 DL의 별도 검토 단계를 더하지 않습니다.

공통 도구는 일반 프로젝트 등록을 사용합니다. 팀 도구는 `decision-layer.yaml`에
기존 authentik 그룹명을 지정합니다. 내부 팀 ID를 직접 작성할 필요가 없습니다.

```yaml
config_version: 2
name: example
include_builtin_methods: false
method_groups:
  marketing.receipts_review: marketing-members
```

`marketing-members`가 DL 팀 설정에 연결된 팀 하나를 찾습니다. 그 팀의 사용자·관리자가
해당 도구를 사용할 수 있으며, 실제 데이터는 각각의 Cube 정책을 따릅니다. 그룹이 없거나
여러 팀에 연결되어 모호하면 시작을 거부합니다. 그룹 설정을 바꾼 배포에는 다시 확인합니다.

기존 DB Skill은 원문·이름·버전을 유지한 파일로 옮기고 팀 그룹을 연결합니다. 기존
DB 행·Note·감사 이력과 Run은 보존하며, DB 게시본이 파일 대신 활성화되지는 않습니다.
같은 버전의 원문이나 팀 범위가 충돌하면 시작을 거부하므로, 새 변경은 새 버전으로 작성합니다.
과거 Run은 당시의 지침·코드·질의 근거를 유지합니다. 이전 Note를 새 실행에 주입하지 않습니다.
이전 팀 지식 URL은 도구 목록으로 이동합니다. 제거된 팀·도구 쓰기 경로로 요청하면 404가 반환됩니다.

기본 MCP에서는 `list_methods`와 `get_method`로 도구를 확인하고, 권한이 있을 때 `save_method`로 원본을 등록합니다. 질문과 시각화는 연결한 AI에서 진행합니다. DL이 Git을 자동으로 가져오거나 원격 저장소에 푸시하는
기능은 없습니다. 운영자가 검증한 파일과 버전을 별도로 배포합니다.

For Google and email/password sign-in together, use an app-specific Identification
→ Password (InbuiltBackend) → User Login flow. Keep email/username fields selected
and add the existing Google source in the Identification stage's source settings.
Enable source labels so the Google button is recognizable. Do not replace the
credential fields with source-only sign-in, or assume another stage's source list
contains Google. Assign this flow to the DL OAuth provider and verify its anonymous
challenge contains both the credential fields and Google source. Keep provider
scope mappings and the signed `dl_user_id` claim. Google users authenticate through
their linked authentik account; internal PoC users use their assigned password.
Both paths resolve the resulting authentik account's current groups. A Google-only
account needs its own configured password to also use the password path.
The read-only directory service account needs `authentik_core.view_user` and
`authentik_core.view_group`, no login group or administrator role. Persist only its
API credential in the server secret configuration. authentik 2025.12 expiring API
tokens rotate automatically; a durable directory credential must be managed
accordingly, rather than using a short-lived setup token. Revoke temporary admin
credentials immediately after provisioning.
