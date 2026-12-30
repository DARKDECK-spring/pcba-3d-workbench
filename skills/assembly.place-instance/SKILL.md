# Skill Card：`assembly.place-instance` 与 `board.generate`

| 字段 | 内容 |
|---|---|
| id | `assembly.place-instance`（含板脚本 L1 `board.generate-solid`） |
| level | L1 |
| version | 0.4.0 |
| status | experimental |
| implementation | `src/pcba_workbench/geometry.py`：`build_board_script`、`placement_matrix`、`object_name_for`、`build_assembly_commands`、`actual_transform_from_run_result`、`rotation_error_deg` |
| depends_on | 领域 `Board`/`Instance`、`solidcraft-cli` 矩阵/脚本命令约定 |

## 目的

**Wave 2 · 0.4.0**　双排针和端子归入端口层。负 Z 引脚按原图层规则过滤。外部 STEP 保留导入原点，装配矩阵仍取设计。 旧版 0.3.0 已由本版替代。新增验收见 `tests/test_wave2_models_inputs.py`。

把归一化设计快照变成确定性的 SolidCraft 建模计划：板体脚本、每个实例的稳定对象名、3×4 变换矩阵、装配命令；并提供把 SolidCraft 返回的 4×4 行向量变换还原为列向量 `R,t` 的数学工具。

## 输入 → 输出

- `build_board_script(Board)` → `{"commands":[...]}`：普通矩形用 `solid.box`，圆角矩形（`outline_kind=rounded_rectangle` + `corner_radius_mm`）用 `sketch.create` + `sketch.rectangle.rounded` + `sketch.finish` + 负向 `solid.extrude(direction="negative")`；板体 XY 居中，Z∈[−t,0]；各孔用 `solid.hole`（孔径/孔心取快照原值）；其他轮廓拒绝。
- `placement_matrix(Instance, thickness)` → `(R, t)`：top `R=Rz(rotation), t=(x,y,0)`；bottom `R=Rx(180)·Rz(rotation), t=(x,y,−thickness)`。
- `flat3x4(R,t)` → 12 数行主序矩阵（平移在最后一列），供 `file.insert_step.matrix` 输入。
- `build_assembly_commands` 输出命令、期望位姿，可选返回省略明细。`silkscreen_metadata` 生成可见包围框与位号投影。
- `actual_transform_from_run_result(raw4x4)` → 列向量 `(R,t)`；`rotation_error_deg` 做朝向误差计算。

## 确定性/边界

- 不使用 LLM 猜坐标；全部由数值代码计算。
- 底层旋转在通用包中仅为 Phase 1 约定（rot=0 时已验证 Rx(180)），其它角度仍需真实 EDA 样例校准。
- 对象名 `pcba_<sanitized instance_id>`，过长加短哈希；数字 component/occurrence ID 不稳定，不作契约。

## 验收与测试

- `tests/test_geometry.py`：顶/底矩阵、行/列变换还原、180° 错误旋转检测、对象名、板脚本、装配命令。
- v0.2.0 新增圆角矩形板脚本/体积公式单测（解析体积扣除四角面积）；SolidCraft 实测 80×80×1.6 R4 圆角板，体积 10169.72 mm³ 正确（`workspace/spikes/solidcraft_0_44_1/rounded_board_probe.*`）。
- `tests/test_end_to_end.py`：SolidCraft 实际对象位姿与期望误差 0；STEP 读回体数/封闭性通过。

## 已知限制

- 板框只支持轴对齐矩形；孔均为通孔，未区分 PTH/NPTH、槽或沉孔；这些属于后续版本。

## 2026-12-30 · 0.3.0

按实例层分类并过滤，临时平移与旋转不修改设计。显式传 layer_selection（含 None）后返回命令、期望位姿、图层省略三项。四参数旧调用仍返回两项。 层级保持不变。旧版 0.2.0 已由本版替代，保留原调用方式。新增回归见 `tests/test_wave1_core.py`。
