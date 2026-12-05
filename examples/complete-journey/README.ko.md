# Complete Journey 캠페인 튜토리얼

[English](README.md)

`decision-layer demo`로 로컬 PostgreSQL·Cube·Decision Layer를 기동한 뒤 Agent를
연결합니다. 데모는 `complete-journey-campaign-review@1.0.0`을 등록합니다.
[설치 가이드](../../docs/ko/guides/quickstart.md)

2001년 1월부터 6월까지 시작한 캠페인을 대상으로, 캠페인 8의 대상 가구와 비대상 가구의
이후 수취액을 비교합니다. Run에는 후보 순위, 선택한 캠페인, 두 집단의 확인 결과, OLS와
요약이 남습니다. 관측치는 2,008개이고 보정 연관성은 약 +32.47입니다.

샘플은 [dunnhumby Complete Journey](https://www.dunnhumby.com/source-files/)를 사용합니다.
모델의 한 행은 캠페인과 가구의 조합입니다. 원천의 상대 날짜에는 예제 달력을 적용합니다.
대상 명단은 실제 캠페인 노출이나 무작위 배정을 뜻하지 않습니다.
[출처와 데이터 정의](../../src/decision_layer/demo/assets/journey/NOTICE.md)에서
라이선스, 날짜 변환과 분석 모집단을 확인할 수 있습니다.
