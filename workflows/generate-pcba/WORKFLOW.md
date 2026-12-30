# Workflow Card：`generate-pcba`

| 字段 | 内容 |
|---|---|
| id | `generate-pcba` |
| level | L3 |
| version | 0.4.0 |
| status | experimental（Phase 1 CLI 已可运行） |
| trigger | CLI：`pcba-workbench generate --project <name> --input <package-dir>`；Python：`pipeline.generate_project` |
| inputs | 项目名（slug）；通用交换包目录（Gerber 板框、Excellon、BOM、坐标、`package.json` 板厚） |
| outputs | `model/model.sc`、`exports/pcba.step`、`exports/pcba.stl`、`renders/{iso,top,bottom,front,left,three-view}.png`、`reports/*`、`baseline.json`、`project.json`、`runs/<rev>/` |

## 目标与边界

Wave 7 的 0.4.0 替代 0.3.0。新增 generate-kicad 和 kicad_pcb 适配器输入。定制件按实例或工作区身份解析，保留来源与校验状态。批次由同修订重新生成任务组成。验收见 `tests/test_wave7_pro_features.py`。

**Wave 2 · 0.3.0**　generate 接受目录或 ZIP，generate-std 通过 easyeda-std 接受标准版 JSON 或交换包。保留源文件。优先复用实例和工作区 STEP，验证失败不发布。 旧版 0.2.0 已由本版替代。新增验收见 `tests/test_wave2_models_inputs.py`。

从通用交换包生成一个结构用途的 PCBA 近似模型与完整报告。支持通用包与规范化快照。近似件保持 approx_unverified。

## 前置条件

- 本机已安装 SolidCraft CLI 0.44.1（默认 `E:\SolidCraft\solidcraft-cli.exe`，可用 `--solidcraft`/环境变量指定）。
- 输入包通过通用交换包子集要求；项目名尚未存在成功基线（已存在请用 `rebuild-pcba`）。
- 项目虚拟环境已安装包（`pip install -e . --no-deps --no-build-isolation`）。

## 阶段编排

| 阶段 | 调用 | 自动/人工 | 输出 | 失败处理 |
|---|---|---|---|---|
| 1 解析输入 | L0 `exchange-package` | 自动 | `DesignSnapshot`、`source_fingerprint`、`revision_id` | 抛 `InputError`，不发布 |
| 2 模型解析/近似/缓存 | L2 `library.resolve-models`（L1 `part.resolve-model`、`part.generate-parametric`） | 自动 | `bindings`、`manifests`、缓存条目 | missing 单列；近似失败转 missing；覆盖率/校验失败不发布 |
| 3 板+装配+导出+渲染 | L2 `assembly.build-board`（L1 board/place + L0 SolidCraft） | 自动 | staging `.sc`/STEP/STL/PNG | 工具/几何失败抛错，保留 staging |
| 4 校验/报告 | L1 `validate.design-and-geometry`、`report.coverage-and-gaps` | 自动 | coverage/validation/missing/timing 报告 | overall=failed 不发布 |
| 5 发布 | staging → 稳定路径；写 baseline/project；stage 移入 runs | 自动 | 项目交付物 | 失败保留旧成功版本（本流程为新项目则无成功基线） |

**人工检查点**：Phase 1 暂无交互式界面/审批；用户通过查看报告与模型渲染进行审核并反馈迭代。

## 验收门槛（当前 Phase 1 判定）

- 总覆盖 ≥95%；缺失项若存在只 WARN（不直接判失败，但覆盖率与 geometry 检查会反映）。
- 板长宽/厚度误差 ≤0.1 mm；板体积与解析值一致；SolidCraft 对象位姿误差 ≤0.1 mm/≤0.5°；对象名集合一致；原生与 STEP 体数一致且全部封闭；交付文件非空。
- `verified_coverage` 同时报告，不设硬门槛；`model.verified_dimensions` 在无 verified 模型时 `not_evaluated`，overall 为 `passed_with_warnings` 而非“精度已验证”。
- 覆盖率不足（如 80%）或其他硬校验失败 → 抛错、不写 baseline，返回码 1。

## 运行示例

```powershell
cd "E:\AI\PCBA 3D Workbench"
.\.venv\Scripts\pcba-workbench.exe generate --project phase1-demo --input .\evals\cases\phase1-demo\input_v1
.\.venv\Scripts\pcba-workbench.exe show --project phase1-demo
```

## 评测

- `tests/test_end_to_end.py::test_generate_then_rebuild_in_place`（无 UI 全链路）、`test_missing_below_target_does_not_publish`。
- 样例：`evals/cases/phase1-demo/input_v1`（合成数据；非厂家验证）。
- Phase 0 工具链证据：`docs/07-phase-0-report.md`。

## 2026-12-30 · 0.2.0

通用包或规范化快照生成，支持结构图层、二维丝印、脚本、渲染与导出质量。 层级保持不变。旧版 0.1.0 已由本版替代，保留原调用方式。新增回归见 `tests/test_wave1_core.py`。
