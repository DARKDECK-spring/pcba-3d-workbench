# Skill Card：`assembly.build-board`

| 字段 | 内容 |
|---|---|
| id | `assembly.build-board` |
| level | L2 |
| version | 0.3.0 |
| status | experimental |
| implementation | `src/pcba_workbench/pipeline.py` → `_run_and_publish` 中 board/assembly/eval/render/publish 阶段 |
| depends_on | `board.generate-solid`/`assembly.place-instance`（L1）、`solidcraft-cli`（L0）、`validate.design-and-geometry`（L1）、`report.coverage-and-gaps`（L1） |

## 目的

**Wave 2 · 0.3.0**　装配前复核外部 STEP 指纹。参数模式复制厂家 STEP 并保留导入特征，不生成虚构的厂家建模命令。 旧版 0.2.0 已由本版替代。新增验收见 `tests/test_wave2_models_inputs.py`。

把规范化设计 + 模型绑定组织成可交付的 PCBA 3D 模型项目：在 staging 生成板体、装配、`.sc`/STEP/STL、正交视图与拼版 PNG、校验与覆盖率报告，通过后发布到稳定项目路径。

## 步骤

1. 按图层选择生成板命令和装配命令，复制可见件 STEP 到 parts。
2. 使用统一的 model_script.json 建模并导出，参数模式额外发布脚本、配方和参数清单。
3. eval 原生模型和 STEP，渲染勾选视角，正交视图齐全时调用 L1 render.compose-three-view。
4. 输出报告并记录当前图层和特征树模式。
5. 校验无 `fail` 才发布；有失败则保留 staging、不写 baseline/不覆盖既有成功版本。

## 输入/输出契约

- 输入：`DesignSnapshot`、`bindings/manifests`、`ModelLibrary`、`SolidCraftCLI`、项目标识。
- 输出：已发布的 `model/model.sc`、`exports/pcba.step`、`exports/pcba.stl`、`renders/{iso,top,bottom,front,left,three-view}.png`、`reports/*`、`baseline.json`、`project.json`、`runs/<rev>/`；返回结果摘要。
- 默认开启结构层，关闭二维丝印，使用 closed_solid。

## 验收与测试

- `tests/test_end_to_end.py`：生成成功、13 个体全部封闭、STEP 重读一致、三张渲染图非空、baseline 完整、全部检查项无 `fail`。
- 在当前测试机上，首次生成约 5 秒（含 4 个模型首次缓存生成），缓存命中重建约 4–5 秒；该数字为合成样例观测值，不是性能承诺。

## 失败策略

- SolidCraft 工具错误/校验失败 → 抛异常，staging 保留给出失败检查；已存在的旧 `model/` 与 `baseline.json` 不被覆盖。
- 不把空文件、非封闭体、STEP 重读失败当成成功。

## 2026-12-30 · 0.2.0

支持图层、仅板、无板、导出质量、3MF/OBJ、二维丝印 JSON、参数脚本和五快照加三视图。 层级保持不变。旧版 0.1.0 已由本版替代，保留原调用方式。新增回归见 `tests/test_wave1_core.py`。
