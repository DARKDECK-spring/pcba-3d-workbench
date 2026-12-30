# Skill Card：`validate.design-and-geometry`

| 字段 | 内容 |
|---|---|
| id | `validate.design-and-geometry` |
| level | L1 |
| version | 0.3.0 |
| status | experimental |
| implementation | `src/pcba_workbench/validation.py` → `evaluate` / `write_validation_reports` |
| depends_on | `geometry`、SolidCraft `eval`/`run --results` 读回、缓存 manifest |

## 目的

**Wave 2 · 0.3.0**　verified.dimensions_and_orientation 只计可见的已校验实例。逐件重算外包络证据，平移和旋转分别检查 0.1 mm 与 0.5°，超差或丢失证据失败。全隐藏时告警，设计无已校验件时未评估。 旧版 0.2.0 已由本版替代。新增验收见 `tests/test_wave2_models_inputs.py`。

对生成结果做确定性自洽性校验，并明确区分“几何/位置自洽”“已校验厂家模型精度”和“未评估项”，输出 `validation.json/.md`。

## 输入 → 输出

- 输入：图层与模式、项目 ID、设计快照、绑定、manifest、覆盖率、期望位姿、SolidCraft 装配结果、`eval_sc`、`eval_step`、交付文件列表、stage 目录、工具版本。
- 输出：`ValidationReport`，`overall ∈ {passed, passed_with_warnings, failed}` 及 checks 列表。

## 检查

1. **覆盖率**：总覆盖 ≥95%；已校验覆盖同时报告（<100% 为 WARN）；缺失计数（>0 为 WARN）。
2. **板**：SolidCraft `eval` 读回 Board 体 bbox：长/宽、厚度误差 ≤0.1 mm；板体积 vs `W×H×t − Σπ(d/2)²t`（验证孔数/孔径/板厚，容差 max(0.5 mm³, 0.2%)）。
3. **装配**：组件对象名集合等于计划；逐实例将 SolidCraft 实际变换与期望 R/t 比较：平移误差 ≤0.1 mm、旋转误差 ≤0.5°。
4. **体/STEP**：原生体数与封闭性；导出 STEP 重读后体数一致且全部封闭；交付文件存在且非空。
5. **厂家精度声明**：`verified` 模型为 0 时该检查为 `not_evaluated`（不通过也不失败），因为近似件不得作为精度门槛依据。

## 状态规则与诚实边界

- 任意检查 `fail` → overall=`failed`；否则有 warn/not_evaluated → `passed_with_warnings`；全 pass 才 `passed`。
- 当前 Phase 1 所有示例模型都是 `approx_unverified`，因此整体为 `passed_with_warnings`，`verified_coverage=0%`；报告不能解读为厂家精度已验证。
- 本轮未从 B-rep 独立测量孔心；孔心由设计快照确定写入脚本，报告已注明。

## 验收与测试

- `tests/test_end_to_end.py`：覆盖率、板长宽/厚度/孔体积、placement.R1/U1、STEP 重读、缺失失败路径等断言；v2 板厚 1.8 mm 通过。

## 失败策略

- overall=failed 时 pipeline 不发布新版本、保留 staging 与上一成功基线；抛出 `WorkbenchError` 列出失败检查。

## 2026-12-30 · 0.2.0

接收 layer_selection、has_board、feature_tree_mode。按可见实例和板体存在性校验，BOM 保持原分母，二维丝印不参与。 层级保持不变。旧版 0.1.0 已由本版替代，保留原调用方式。新增回归见 `tests/test_wave1_core.py`。
