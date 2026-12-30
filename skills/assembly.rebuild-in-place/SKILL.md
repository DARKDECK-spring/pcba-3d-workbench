# Skill Card：`assembly.rebuild-in-place`

| 字段 | 内容 |
|---|---|
| id | `assembly.rebuild-in-place` |
| level | L2 |
| version | 0.2.0 |
| status | experimental |
| implementation | `src/pcba_workbench/pipeline.py` → `rebuild_project` + `_run_and_publish(mode="rebuild")`；`diffing.py` |
| depends_on | `diff.compare-revisions`、`library.resolve-models`、`assembly.build-board`、`validate.design-and-geometry` |

## 目的

在已有项目/同一 `model/model.sc` 上应用新版本 PCB 输入：对账并输出差异，备份旧版本，通过 staging 重建并原子替换主交付物；保持项目 ID、模型项目 ID、模型路径不变，未变器件的稳定对象名不变。

## 输入 → 输出

- 输入：`project`（已有 baseline 与 revisions/design.json）、新版本 `input_dir`、工具箱。
- 输出：同 generate 的结果 + `diff`、`diff_reports`、`previous_revision_id`；项目 baseline 的 `revision_id` 更新，`model_project_id` 不变。

## 步骤

1. 读取 baseline/project/旧 `design.json`；解析新输入并 `finalize_revision`。
2. `diff_snapshots(old,new)` 得差异；保留为待写入的 diff 报告。
3. 与 generate 相同的自动取模/近似 + staging 构建 + 校验 + 渲染；整个过程仍在 staging。
4. 校验通过后，将旧 `model/exports/renders/reports/baseline.json` 备份到 `history/<old_rev>/`，再原子替换新交付物。
5. 写入 `diff-<newrev>.json/.md` 与 `diff-latest.*`；更新 `baseline.json`（含 `previous_revision_id`、`content_hash_changed`）和 `project.json`（`active_revision_id` 更新，`model_project_id` 保持）。
6. 生成失败/校验失败时：旧 baseline、旧 `model/model.sc`、旧导出与报告保持不变；staging 保留用于排查。

## 不保留/边界

- 实例位姿一律以新设计为准；工作台内的临时手动覆盖不保留，报告记录增量与新位姿。
- 未变对象名保留是工作台层契约；外部结构 CAD 导入 STEP 后的装配 mate 是否保持需在真实结构 CAD 中另验。
- 数字 component/occurrence ID 不作为身份依据；测试已记录 SolidCraft 会因导入顺序重排数字 ID。

## 验收与测试

- `tests/test_end_to_end.py`：model_path/project_id/model_project_id 不变；新 rev 不同于旧 rev；R1 移动+旋转、R2 新增、C2 删除、板厚 1.6→1.8、孔移动 6 mm、3 个实例未变；U1/C1/J1 对象名保持；旧版本在 history 中可找到；baseline 报 `previous_revision_id`；缓存 5/5 命中、0 新建。

## 2026-12-30 · 0.2.0

设置重新生成保持修订和来源，设计重建成功才丢弃覆盖。锁定导出文件触发回滚。 层级保持不变。旧版 0.1.0 已由本版替代，保留原调用方式。新增回归见 `tests/test_wave1_core.py`。
