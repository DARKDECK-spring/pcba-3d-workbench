# Skill Card：`report.coverage-and-gaps`

| 字段 | 内容 |
|---|---|
| id | `report.coverage-and-gaps` |
| level | L1 |
| version | 0.1.0 |
| status | experimental |
| implementation | `src/pcba_workbench/reports.py`：`build_coverage`、`write_coverage_reports`、`write_missing_unvalidated_reports` |
| depends_on | 领域 `Coverage`/`ModelBinding`、ADR-0002 分母口径 |

## 目的

根据实例绑定统计模型覆盖率并输出可追溯、可对账的报告与缺失/未校验清单：

- `coverage.json`、`coverage.csv`（逐实例可追溯）、`coverage.md`
- `missing-unvalidated.json/.md`

## 口径（与需求基线一致）

- 分母：`snapshot.instances` 中应建模的器件实例（DNP、TP/FID/MH 等已由输入适配器排除）。
- 总覆盖 = `(verified + sourced_unverified + approx_unverified) / 分母`；成功门槛 95% 只按此口径。
- 已校验覆盖 = `verified / 分母`；不设 95% 硬门槛但必须同时显示；不得把近似件算入。
- 缺失 = `missing`；身份不完整、BOM/坐标不一致、解析告警单列。
- 逐实例行包含：status、model_key、family、label、source_kind、source、cache_hit、reason。

## 失败/边界

- 不负责判定“能否发布”（由 validation + pipeline 决定）；不修改模型绑定/状态。
- `sourced_unverified` 在 Phase 1 尚无生成路径，但报告与口径已预留。
- 总覆盖高但已校验覆盖为 0 时必须同时显示两项，不允许只展示较高项。

## 验收与测试

- `tests/test_end_to_end.py`：v1/v2 覆盖率=100%（5/5，全部 approx）、verified=0%；缺失输入时 missing=1 且 unvalidated=4，generation 不发布。
- 报告实际文件在 `workspace/projects/<id>/reports/`。

## 可迭代点

- 后续可把分母分解、来源置信度、随版本的变化趋势等纳入报告；PDF/图表后置。
