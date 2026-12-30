# Phase 1 核心竖切交付报告

- 日期：2026-12-23
- 状态：**Phase 1 核心竖切已跑通**（CLI，无 UI）；Phase 2/3 尚未开始。
- 决策记录：`decisions/0004-phase-1-core-slice.md`
- 演示项目：`workspace/projects/phase1-demo/`（输入为 `evals/cases/phase1-demo/input_v1` → `input_v2`，合成数据）

## 1. 交付内容

**一条可运行的核心链：**

```
通用交换包（Gerber 板框 + Excellon + BOM + 坐标 + 板厚）
  → 规范化设计快照 DesignSnapshot
  → 模型解析 / 参数化近似 / 轻量缓存（状态：approx_unverified 或 missing）
  → SolidCraft：板体 + 器件装配 → model.sc / STEP / STL / 三视角 PNG
  → 覆盖率报告 + 校验报告 + 缺失/未校验清单
  → 改版后：diff 对账 → 同一路径重建 → 备份旧版本 → 原子发布 → diff 报告
```

### 代码结构

| 路径 | 作用 |
|---|---|
| `src/pcba_workbench/domain.py` | 领域数据类：Board/Hole/Instance/DesignSnapshot/ModelBinding/Coverage/ValidationReport 等（JSON 可序列化） |
| `src/pcba_workbench/adapters/exchange_package.py` | L0：通用交换包解析（受限子集） |
| `src/pcba_workbench/adapters/solidcraft_cli.py` | L0：SolidCraft 0.44.1 CLI 最小封装（run/eval/snapshot/version、错误归一化、发现路径） |
| `src/pcba_workbench/model_library.py` | 参数化器件解析/配方、缓存、几何与配方一致性校验 |
| `src/pcba_workbench/geometry.py` | 板脚本、位姿数学、稳定对象名、装配命令、结果变换还原与旋转误差 |
| `src/pcba_workbench/reports.py` | 覆盖率/缺失未校验报告（JSON/MD/CSV） |
| `src/pcba_workbench/validation.py` | 覆盖率、板、装配、STEP、交付物自洽性校验与报告 |
| `src/pcba_workbench/diffing.py` | 设计快照对账与差异 Markdown |
| `src/pcba_workbench/pipeline.py` | `generate_project` / `rebuild_project` / `show_project`；staging、备份、原子发布、runs/history |
| `src/pcba_workbench/cli.py` | `pcba-workbench generate|rebuild|show|version` |
| `knowledge/parametric_families.json` | 参数化器件族知识 v1.0.0（0402/0603/0805 片式、QFN 默认高度、USB-C 通用外形） |
| `evals/cases/phase1-demo/` | 合成演示输入 v1/v2 |
| `tests/` | 12 个测试（解析、几何数学、真实 SolidCraft 端到端） |
| `skills/*/SKILL.md`、`workflows/*/WORKFLOW.md`、`adapters/*/ADAPTER.md` | 按分层规则建立的能力/流程卡（均为 experimental，绑定真实实现与测试） |

### 安装与运行

项目本地 `.venv`（Python 3.11）已安装 `openpyxl 3.1.5`、`wheel 0.45.1` 及本包 editable；核心运行不依赖第三方库。

```powershell
cd "E:\AI\PCBA 3D Workbench"
# 生成（新项目）
.\.venv\Scripts\pcba-workbench.exe generate --project phase1-demo --input .\evals\cases\phase1-demo\input_v1
# 原地重建（同项目/同模型路径）
.\.venv\Scripts\pcba-workbench.exe rebuild --project phase1-demo --input .\evals\cases\phase1-demo\input_v2
# 查看摘要（可加 --json）
.\.venv\Scripts\pcba-workbench.exe show --project phase1-demo
# 测试（实际调用本机 SolidCraft 0.44.1）
.\.venv\Scripts\python.exe -m unittest discover -s tests -t . -v
```

全局选项 `--workspace`、`--solidcraft`、`--knowledge` 需写在子命令前；也可用环境变量 `PCBA_WORKBENCH_WORKSPACE`、`PCBA_WORKBENCH_SOLIDCRAFT_CLI`、`PCBA_WORKBENCH_KNOWLEDGE`。也可直接 `python -m pcba_workbench ...`。

## 2. 演示项目实测（phase1-demo）

### 2.1 输入 v1 → 生成

- 合成板：100×100×1.6 mm，4×Ø3.1 mm 孔（±44, ±44）。
- 应建模实例 5 个：U1（LQFN-56 7×7，RP2040）、R1（R0402，顶层 90°）、C1（C0402）、C2（C0402，底层）、J1（USB-C-16P）。
- 排除：TP1（测试点）、R99（DNP，坐标有记录但无 BOM）。
- 首次生成输出（本机实测）：
  - revision `20261223T052349-e5067da3-32ba`；
  - 覆盖率：**总覆盖 100.00%（5/5，含 5 个自动近似）；已校验覆盖 0.00%**；missing 0；cache hit=1、created=4（两个 0402 电容复用同一模型）；
  - 校验：`passed_with_warnings`——通过 14、失败 0、警告/未评估 2（已校验覆盖 0% 为 WARN；厂家已校验模型精度检查为 N/A）；
  - 耗时：约 **4.88 s**（本机合成样例；其中解析 0.01 s，含 4 个新模型生成、装配、3 张渲染；不是性能承诺）；
  - 产出 13 个封闭体（板 1 + U1 1 + R1/C1/C2 各 3 + J1 2），STEP 重新读回体数与封闭性一致。

### 2.2 输入 v2 → 原地重建

v2 输入变化：R1 移到 (−24,12) 且旋转 270°；C2 删除；R2 新增；板厚 1.6→1.8 mm；安装孔 (44,44) 移到 (44,38)（Ø3.1 不变）；U1/C1/J1 不变；R99 从输入移除。

- 同一项目/同一模型路径 `workspace/projects/phase1-demo/model/model.sc`；`project_id=phase1-demo`、`model_project_id=mp_a0a460618dc4` 在两次输出中保持不变。
- revision `20261223T052355-291d0918-1496`；**cache hit=5、created=0**；覆盖率仍 100%（5/5 approx），已校验 0%；校验 `passed_with_warnings`（通过 14、失败 0、警告/未评估 2）；耗时约 **4.33 s**。
- 差异（`reports/diff-latest.md` / `.json`）：
  - 新增 1：R2；删除 1：C2；未变化 3：C1、J1、U1；
  - 移动 1：R1，(-30,10)→(-24,12) mm，Δ=(6,2)，距离 6.32456 mm；
  - 旋转 1：R1，90°→270°，Δ=180°；
  - 板参数变化 1：`thickness_mm` 1.6→1.8；
  - 孔移动 1：Ø3.1，(44,44)→(44,38) mm，Δ=(0,−6)；
  - 被丢弃手动覆盖 0（Phase 1 CLI 无手动覆盖入口），图层未生成 0。
- 稳定对象名：U1/C1/J1 的对象名与 v1 相同；R2 新增 `pcba_R2`；C2 移除。数字 component ID 会随导入顺序变化，已不作为契约。
- 旧版本完整备份在 `workspace/projects/phase1-demo/history/20261223T052349-e5067da3-32ba/`（model/、exports/、renders/、reports/、baseline.json、旧设计快照）；新版本 staging 脚本/日志保留在 `runs/20261223T052355-291d0918-1496/`。
- 重读校验：原生 `.sc` 13 个封闭体；重导出的 STEP 13 个封闭体；薄板厚度 1.8 mm 通过；5 个对象位姿（含底层 C2 在 v1、顶层旋转的 R1）与设计快照误差 0。

### 2.3 当前质量声明（必须如实理解）

- 这 5 个器件全部是 **`approx_unverified` 参数化近似**，包括 USB-C（通用外形，端口方向未经封装校准）与 RP2040（7×7×0.9 mm 单体外壳，高度为默认值）。当前模型的“器件外形精度”**尚未与任何厂家数据手册核对**。
- 校验通过表明：板框/板厚/孔体积、实例数量、对象名称、对象位置/朝向与设计快照和确定性生成一致，体封闭且 STEP 可读回；不表明近似器件的外形尺寸准确到 ±0.1 mm。
- 95% 总覆盖目标按约定口径本次“达标”，但 **已校验覆盖 0%** 也已醒目标出；`overall=passed_with_warnings` 而非 `passed`，`model.verified_dimensions=not_evaluated`。
- 本轮仅为合成输入，未使用用户真实工程，未接入嘉立创EDA、厂家 STEP/数据手册、联网检索、丝印、图层/特征树交互或 SLD。

## 3. 自动化测试

`python -m unittest discover -s tests -t .`：**12 tests OK**（最近一次约 14.5 s，实际调用本机 SolidCraft 0.44.1）。覆盖：

- 输入：v1/v2 解析、板厚必填拒绝、排除 TP/DNP、版本哈希不同；
- 几何数学：顶/底变换、行/列向量变换还原、错误旋转检测（180°）、对象名、板脚本、装配命令、孔体积；
- 端到端：生成 → 缓存 → 校验 → 重建；路径/项目/模型项目 ID 不变；备份/差异/稳定名称；覆盖率/校验/缺失；STEP 重读；未知封装导致总覆盖 80% 时失败且不发布、不写 baseline、staging 保留。
- 未发布失败路径也用真实 SolidCraft 运行，不只是 mock。

## 4. 本轮未实现 / 已知限制（按优先级）

1. **真实厂家模型与精度校验**：无 `verified`/`sourced_unverified` 来源；无厂家 STEP/PDF 解析或联网；无针对厂家数据的 ±0.1 mm/±0.5° 校验。所有 Phase 1 件为近似。
2. **真实 EDA 输入**：嘉立创EDA专业版正式适配器未实现（Phase 0 只验证了合成工程 API）；标准版未安装/未验证；`open --path`、真实安装孔/槽/板框圆弧、真实底层旋转约定未验证。
3. **输入能力子集**：通用包仅支持轴对齐矩形板框、单轮廓、线性、显式小数点 Excellon；无圆弧/异形板/槽/沉孔；BOM xlsx 已支持读取但样例主要 CSV；成熟 Gerber/Excellon 库未接入（gerbonara 安装解析在网络环境下超时，未列为依赖）。
4. **UI 与交互**：无本地 Web UI、3D 预览层、图层勾选、特征树开关、手动移动/旋转覆盖、差异页；baseline 已预留 `layer_selection`/`feature_tree_mode` 字段，目前固定为全部结构层开启、丝印关闭、`closed_solid`。`discarded_overrides`/`layer_omissions` 恒为空。
5. **原地更新的外部影响**：外部结构 CAD 的 mate 是否在重新导入后保留未验证；工作台仅保证项目/路径/稳定名称。SolidCraft 覆写产生的 `.bak` 由我们的 staging/history 方案绕过；原生 SLD 编辑后置。
6. **版本适配不完整**：目前只做 CLI 路径发现 + `--version` 记录；还没有自动版本档案、能力探测/契约冒烟、升级后诊断。Phase 0 的“以安装版本为准并随更新适配”仍需在 Phase 2 完成。
7. **性能数据仅合成样例**：约 4–5 秒是本机 5 个简单近似件的观测值，不是 100×100 真实复杂板 10 分钟目标的验证；真实厂家 STEP 的简化/缓存/耗时未测。
8. **视觉表现**：三种器件均为默认灰色、无颜色/材质区分或丝印；渲染仅默认视角，未做展示增强。
9. **其他**：未实现专用 `verified` 尺寸对比、复杂孔位独立测量、并行/批量/断点恢复/进度事件、FastAPI/Pydantic/Typer（Phase 1 采用标准库降低依赖风险）。Phase 0 遗留的嘉立创EDA测试工程仍需用户按 README 手动清理。

## 5. 建议下一步（Phase 2）

1. 接入嘉立创EDA专业版适配器（真实脱敏工程→结构化 DesignSnapshot；补测底层/安装孔/非矩形板框）；标准版等样例到位后验证。
2. 实现来源分层与缓存：厂家 STEP/嘉立创数据 → `sourced_unverified`；自动化尺寸对照/人工确认 → `verified`；补齐 `verified` 模型的关键尺寸/朝向对照校验，避免“总覆盖高、实际未校验”的误读。
3. 扩充参数化族/简化规则；真实复杂 STEP 的轻量化、装配性能和耗时实测；为版本探测/更新适配加 smoke 测试。
4. 再接本地 UI（图层/预览/临时摆放/差异页/导出）与真正可切换的模式；SLD 后置。

## 6. 关键产物索引

- 项目结果：`workspace/projects/phase1-demo/`
  - `model/model.sc`、`exports/pcba.step`、`exports/pcba.stl`、`renders/iso.png`、`renders/top.png`、`renders/bottom.png`
  - `reports/coverage.md/.csv/.json`、`validation.md/.json`、`missing-unvalidated.md/.json`、`diff-latest.md/.json`、`timing.json`
  - `baseline.json`、`project.json`、`history/<v1rev>/`、`runs/<rev>/`
- 模型缓存：`workspace/cache/models/approx-*/v1/`（manifest、part.json、part.sc、part.step 等）
- 测试：`tests/test_exchange_parser.py`、`tests/test_geometry.py`、`tests/test_end_to_end.py`
- 能力卡：`adapters/exchange-package/`、`adapters/solidcraft-cli/`、`skills/*/`、`workflows/generate-pcba/`、`workflows/rebuild-pcba/`
- 决策：`docs/decisions/0004-phase-1-core-slice.md`
