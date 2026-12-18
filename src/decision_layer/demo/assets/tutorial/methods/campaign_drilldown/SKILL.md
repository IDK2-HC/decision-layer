---
name: journey.check_campaign_groups
version: 1.0.2
label: 타깃·비타깃의 전후 매출 비교
description: 선택한 캠페인의 두 그룹에서 가구 수, 전후 30일 평균 매출, 시작 전 구매 빈도를 비교합니다.
query_execution: true
roles:
  campaign_id: {kind: dimension, label: 캠페인 번호}
  targeted: {kind: dimension, label: 타깃 명단 포함 여부}
  sample_count: {kind: measure, label: 분석 대상 가구 수}
  pre_sales_mean: {kind: measure, label: 시작 전 30일 매출}
  pre_frequency_mean: {kind: measure, label: 시작 전 30일 구매 건수}
  post_sales_mean: {kind: measure, label: 시작일부터 30일간 매출}
parameters:
  campaign_filters: {type: filters, required: true, semantic_role: campaign_id, label: 선택한 캠페인}
outputs:
  confirmed_campaign:
    label: 확인한 캠페인
    keys: {campaign_id: 캠페인 번호}
---
# 타깃·비타깃의 전후 매출 비교

1. 후보 목록에서 전달받은 캠페인을 사용합니다. Run의 기간과 전달받은 모든 필터를 유지합니다. 캠페인 번호와 타깃 명단 포함 여부로 그룹을 나눠 가구 수, 시작 전후 30일 가구당 평균 매출, 시작 전 구매 빈도를 조회합니다.
2. 조회 결과에 선택한 캠페인 번호와 두 그룹이 모두 있는지 확인합니다. 시작 후 매출의 차이를 해석하기 전에 가구 수와 시작 전 구매 이력을 비교합니다.
3. 조회에서 확인한 캠페인 번호와 연결된 차원을 근거로 `confirmed_campaign`에 한 행을 전달합니다. 전달 이유에는 기록된 조회를 인용합니다. 관측 범위가 부족하거나 한 그룹이라도 빠졌다면 이유를 설명하고 다음 단계로 진행하지 않습니다.

비교 단위는 캠페인별 가구입니다. 두 그룹은 해당 캠페인의 타깃 명단에 가구가 포함됐는지로 나뉩니다.
