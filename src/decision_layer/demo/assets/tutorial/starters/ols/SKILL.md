---
name: stats.regression_adjustment
version: 2.2.1
label: OLS 회귀분석
description: 다른 변수들을 보정한 뒤 관심 변수가 결과와 어떻게 연관되는지 OLS로 추정합니다.
kind: stats
outputs: [estimate]
requires_packages: {"statsmodels": ">=0.14,<0.16", "pandas": ">=2.2,<3"}
data_inputs:
  data:
    entity: entity_id
    minimum_rows: 60
    columns:
      entity_id: {kind: entity, description: 각 관측치를 구분하는 ID}
      outcome: {kind: measure, data_type: number, description: 비교할 결과 지표}
      treatment: {kind: measure, accepted_kinds: [measure, dimension], data_type: number, description: 연관성을 확인할 관심 변수}
      confounders: {kind: measure, accepted_kinds: [measure, dimension], data_type: number, multiple: true, description: 함께 보정할 변수}
---
# OLS 회귀분석

분석 단위마다 관측치 한 개를 사용합니다. 실행하기 전에 시맨틱 카탈로그에서 결과 지표, 관심 변수, 보정할 변수를 확인합니다. 관심 변수의 원래 단위에 맞춰 회귀계수, 관측치 수, 적합도 진단을 함께 설명합니다.

이 추정치는 관측 데이터에서 확인한 연관성입니다. 인과효과를 확정할 수 없으며 불확실성 구간은 보고하지 않습니다.
