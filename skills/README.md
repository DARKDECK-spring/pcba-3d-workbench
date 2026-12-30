# skills/ — L1 原子 Skill 与 L2 组合 Skill

每个能力一个子目录，含 `SKILL.md` 能力卡；实现位于 `src/pcba_workbench/` 对应模块，卡片中给出真实路径。

## 当前已实现（Phase 1，均为 experimental）

| 层级 | Skill | 实现位置 |
|---|---|---|
| L1 | [part.create-parametric-custom](part.create-parametric-custom/SKILL.md) | `src/pcba_workbench/custom_models.py` |
| L1 | `part.resolve-model` | `src/pcba_workbench/model_library.py` → `ModelLibrary.resolve_instance` |
| L1 | `part.generate-parametric` | `src/pcba_workbench/model_library.py` → `part_script`/`expected_bbox`/`get_or_create`（含模型缓存） |
| L1 | `assembly.place-instance`（含板 L1 `board.generate-solid`） | `src/pcba_workbench/geometry.py` |
| L1 | `validate.design-and-geometry` | `src/pcba_workbench/validation.py` |
| L1 | `diff.compare-revisions` | `src/pcba_workbench/diffing.py` |
| L1 | `report.coverage-and-gaps` | `src/pcba_workbench/reports.py` |
| L2 | `library.resolve-models` | `src/pcba_workbench/pipeline.py`（models 阶段） |
| L2 | `assembly.build-board` | `src/pcba_workbench/pipeline.py`（staging 构建/校验/发布） |
| L2 | `assembly.rebuild-in-place` | `src/pcba_workbench/pipeline.py` → `rebuild_project` |

规则：

- 命名使用 `域.动作-对象`（小写 kebab-case）。
- L1 做单一确定性操作；L2 组合 L1/L0 完成子交付；L3 Workflow 在 `workflows/`。
- 没有输入/输出定义、验收检查、测试样例的，不得标 `stable`；当前均为 `experimental`，随真实工程验证再升级。
- 层级、契约或行为变化必须升版本并记 `../CHANGELOG.md`。后续计划加入 `verified` 厂家模型解析等能力，但不推翻现有卡片的输出契约。
