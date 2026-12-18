---
name: stats.binary_matching
version: 2.2.1
label: 매칭 분석
description: 관측된 특성이 비슷한 두 그룹을 짝지은 뒤 결과 차이를 비교합니다.
kind: stats
outputs: [estimate]
requires_packages: {"scikit-learn": ">=1.6,<2", "pandas": ">=2.2,<3"}
provides: [matched_comparison]
data_inputs:
  data:
    entity: entity_id
    minimum_rows: 60
    columns:
      entity_id: {kind: entity, description: 각 관측치를 구분하는 ID}
      outcome: {kind: measure, data_type: number, description: 비교할 결과 지표}
      treatment: {kind: dimension, data_type: number, description: 비교 그룹을 구분하는 값(0 또는 1)}
      confounders: {kind: measure, accepted_kinds: [measure, dimension], data_type: number, multiple: true, description: 유사한 관측치를 짝짓는 데 사용할 변수}
---
# 매칭 분석

분석 단위마다 관측치 한 개를 사용합니다. 실행하기 전에 시맨틱 카탈로그에서 결과 지표, 비교 그룹, 매칭에 사용할 변수를 확인합니다. 매칭한 두 그룹의 결과 차이, 짝지은 비교 대상, 매칭 후 특성이 균형을 이루는지를 설명합니다. 그룹 규모, 특성 분포가 겹치는 범위 또는 균형이 부족하면 비교를 중단합니다.

이 추정치는 관측 데이터에서 확인한 차이입니다. 인과효과를 확정할 수 없으며 불확실성 구간은 보고하지 않습니다.
