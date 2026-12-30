# Skill Card：`diff.compare-revisions`

| 字段 | 内容 |
|---|---|
| id | `diff.compare-revisions` |
| level | L1 |
| version | 0.3.0 |
| status | experimental |
| implementation | `src/pcba_workbench/diffing.py` → `diff_snapshots` / `render_diff_markdown` |
| depends_on | 领域 `DesignSnapshot`、`Instance`、`Hole` |

## 目的

**Wave 2 · 0.3.0**　Markdown 支持显示重建流水线传入的 model_changes 中的模型键与状态。历史设计对比仍只使用设计快照。 旧版 0.2.0 已由本版替代。新增验收见 `tests/test_wave2_models_inputs.py`。

比较旧、新两个规范化设计快照，生成重建差异数据（可机读 JSON）和可读 Markdown。确定性、无外部工具调用。

## 输入 → 输出

- 输入：`old_snapshot`、`new_snapshot`。
- 输出：diff dict：`added/removed/moved/rotated/side_changed/part_changed/footprint_changed/other_field_changes/board_changed/holes_changed/excluded_changes/layer_omissions/discarded_overrides`、`summary`、`unchanged_instances`、内容哈希/版本标识、`identical`。

## 规则

- 器件按稳定 `instance_id`（当前通用包即位号）匹配；新增/删除分别记录简报；共有项检查 XY（>1e-6 mm 记移动）、旋转（归一化到 (−180,180]，>1e-6° 记旋转）、层、封装、manufacturer_part/supplier_part，以及 manufacturer/value/identity_complete。
- 板参数比较 width/height/thickness/outline_kind/corner_radius_mm。
- 孔按同直径最近邻贪心配对（距离 ≤25 mm 视为移动，否则删除+新增）；同位置同直径视为未变化。
- 排除项 DNP/非器件元素的变化单列，不计作器件变更。
- 设计比较只计算 PCB 变化。发布重建时单独填充 `discarded_overrides` 与 `layer_omissions`，均不影响 identical。
- 差异比较设计快照，不比较近似模型文件本身；若同一设计重复重建，`identical=true` 且无设计项差异。

## 验收与测试

- `tests/test_end_to_end.py`：v1→v2 diff 断言新增 R2、删除 C2、移动 R1（Δ=(6,2), 距离 6.32456）、旋转 R1 90°→270°（Δ=180°）、板厚 1.6→1.8、孔移动 (0,−6)、3 个实例未变。
- 输出 `reports/diff-<rev>.json/.md` 与 `reports/diff-latest.json/.md`。

## 已知限制

- 泛化孔匹配在密集孔/大改动时可能需要更稳健的匹配策略；当前仅适用于普通改版与样例。
- 尚未检测“模型来源/校验状态变化”在 diff summary 内的独立类别；覆盖/状态报告会反映新版本状态，后续可扩展。

## 2026-12-30 · 0.2.0

compare_revisions 只读比较任意两份设计。重建时单列图层省略与被丢弃的临时覆盖。先匹配同位置孔，再计算最近邻。 层级保持不变。旧版 0.1.0 已由本版替代，保留原调用方式。新增回归见 `tests/test_wave1_core.py`。
