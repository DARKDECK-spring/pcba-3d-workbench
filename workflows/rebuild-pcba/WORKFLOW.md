# Workflow Card：`rebuild-pcba`

| 字段 | 内容 |
|---|---|
| id | `rebuild-pcba` |
| level | L3 |
| version | 0.4.0 |
| status | experimental（Phase 1 CLI 已可运行） |
| trigger | CLI：`pcba-workbench rebuild --project <name> --input <new-package-dir>`；Python：`pipeline.rebuild_project` |
| inputs | 已有项目名；新版本输入包 |
| outputs | 更新后的同一项目/模型（`.sc`、STEP、STL、渲染、报告、baseline）；diff 报告；`history/<old_revision>/` 备份 |

## 目标与边界

Wave 7 的 0.4.0 替代 0.3.0。通过本机 API 传入 adapter=kicad_pcb 与新文件路径。复用稳定实例 ID 的定制件绑定，重新执行装配位姿校验。验收见 `tests/test_wave7_pro_features.py`。

**Wave 2 · 0.3.0**　重建可接受 ZIP，按 instance_id 保留 custom_bindings.json。新旧模型状态、包络和键变化写入 model_changes。临时位姿仍按原规则丢弃。 旧版 0.2.0 已由本版替代。新增验收见 `tests/test_wave2_models_inputs.py`。

PCB 改版后一键重建到原模型（同一项目、模型项目、主模型路径），输出对账差异；保持未变器件稳定对象名。工作台临时手动移动/旋转不保留，位姿一律取新设计。

## 前置条件

- 项目已有成功 `baseline.json` 与旧 `revisions/<rev>/design.json`。
- 新输入包可解析；对象 identity 以 `instance_id`（当前为位号）匹配；没有真正的 EDA 原生 identity 时，位号变更会被当作删除+新增。

## 阶段编排

| 阶段 | 调用 | 自动/人工 | 输出 | 失败处理 |
|---|---|---|---|---|
| 1 读取基线/旧快照 | pipeline 存储层 | 自动 | 旧 revision、model_project_id | 无基线抛 `ProjectError` |
| 2 解析新输入 | L0 `exchange-package` | 自动 | 新 `DesignSnapshot` | 解析失败，旧版本不变 |
| 3 差异对账 | L1 `diff.compare-revisions` | 自动 | diff 数据（待发布后写 reports） | — |
| 4 重建 staging | L2 `library.resolve-models`、`assembly.build-board`、`validate.design-and-geometry` | 自动 | staging 模型/导出/渲染/报告 | 失败/校验 fail：旧 baseline 与原模型不变，staging 保留 |
| 5 备份旧版本 | `history/<old_revision>/` | 自动 | 旧 model/exports/renders/reports/baseline/old design | — |
| 6 原子替换 + diff/基线更新 | L2 `assembly.rebuild-in-place` | 自动 | 新当前版本、diff 报告、更新 baseline/project（model_project_id 不变、previous_revision_id=旧） | — |
| 7 移入 runs | 存储层 | 自动 | `runs/<new_revision>/` 保留脚本与日志 | — |

## 输入身份与保真注意项

- 未变实例：使用同一 `pcba_<id>` 对象名；变化实例仍用自身稳定名；删除项移除；新增项新名。
- 数字 component/occurrence ID 不稳定，不作契约；SolidCraft 覆盖同路径时会自动生成 `.bak`，工作台另外用 staging + 历史备份管理。
- 差异比较的是设计快照；外部结构 CAD 中的 mating 关系是否保留需以真实结构 CAD 验证（工作台保证路径/名称稳定，不保证第三方 mate 全部不失效）。
- `discarded_overrides` 和 `layer_omissions` 与设计变更独立统计。

## 验收

- `tests/test_end_to_end.py`：v1→v2：新增 R2、删除 C2、移动并旋转 R1、板厚 1.6→1.8、孔移动 (0,−6) mm、3 个实例未变；同一 `model/model.sc` 路径；`model_project_id`、`project_id` 不变；旧版本在 `history/` 可读；新版本全部校验 PASS 且 overall=`passed_with_warnings`；缓存 5/5 命中。
- 示例命令：

```powershell
.\.venv\Scripts\pcba-workbench.exe rebuild --project phase1-demo --input .\evals\cases\phase1-demo\input_v2
.\.venv\Scripts\pcba-workbench.exe show --project phase1-demo
```

## 2026-12-30 · 0.2.0

重建沿用项目设置，成功后丢弃临时位姿并报告。设置重新生成不增加设计修订。 层级保持不变。旧版 0.1.0 已由本版替代，保留原调用方式。新增回归见 `tests/test_wave1_core.py`。
