# ADR-0004：Phase 1 核心竖切实现决策

- 日期：2026-12-23
- 状态：已实施（Phase 1 CLI 已跑通，见 `../08-phase-1-report.md`）

## 背景

Phase 0 已验证 SolidCraft 0.44.1、嘉立创EDA专业版 4.1.100 合成工程与通用交换包最小链。Phase 1 目标是在无 UI 条件下，用通用交换包 + 参数化近似 + SolidCraft 完成“生成 → 报告 → 原地重建”的核心竖切。

## 决策

1. **Phase 1 核心零第三方运行时依赖**：使用 Python 3.11 标准库（dataclasses、argparse、subprocess、json/csv 等）。原架构中的 FastAPI/Pydantic/Typer 推迟到本地 API/UI 阶段；这样避免当前 pip 依赖解析不稳定影响核心验证。后续加 API/UI 时通过稳定领域/应用服务接入，不重写确定性核心。
2. **包与入口**：`pyproject.toml` + `src/pcba_workbench/`；`pcba-workbench generate|rebuild|show|version` CLI。项目本地 `.venv` 已安装 editable；同时支持 `python -m pcba_workbench`。运行时需要本机 SolidCraft CLI。
3. **工作区与项目**：`workspace/projects/<slug>/` 为项目；`project_id=slug`，`model_project_id=mp_<12 hex>` 持久且重建不变；主模型固定 `model/model.sc`；每次成功版本存 `baseline.json`、`revisions/<rev>/design.json`、`sources/<rev>/`、`runs/<rev>/`；当前交付物在 `model/`、`exports/`、`renders/`、`reports/`；重建前旧版本备份至 `history/<old_rev>/`。
4. **状态与报告诚实性**：Phase 1 只产生 `approx_unverified` 与 `missing`，没有任何 `verified` 或 `sourced_unverified` 的生产路径。总覆盖按 ADR-0002 口径；已校验覆盖同时显示为 0%；`model.verified_dimensions` 为 `not_evaluated`，因此正常样例的 overall 为 `passed_with_warnings`，不是“精度已验证”。
5. **发布门槛**：校验包含任何 `fail` 即不发布：抛 `WorkbenchError`（CLI 退出码 1），不写 baseline/不覆盖旧版本，保留 staging 供诊断。`warn`/`not_evaluated`（如近似件未校验、存在缺失但覆盖率仍 ≥95%）可发布并明确标注。当前失败路径单测覆盖“缺失使总覆盖 80%”。
6. **输入范围**：Phase 1 只实现通用交换包子集（轴对齐矩形线性板框、显式小数点 Excellon、CSV/TSV BOM/坐标，xlsx 可选）。输入不满足直接 `InputError`。嘉立创EDA专业版/标准版接入留 Phase 2。
7. **参数化知识独立**：`knowledge/parametric_families.json` v1.0.0 保存 0402/0603/0805 片式、QFN 默认高度、USB-C 通用尺寸；模型 key 为 `approx-<family>-<slug>-<参数+配方哈希8位>`；缓存 `workspace/cache/models/<key>/v1/`。所有结果 `approx_unverified`。
8. **验证边界**：板长/宽/厚度与孔体积来自 SolidCraft `eval` 读回；器件位置/朝向来自 SolidCraft `run --results` 对象变换与设计快照/确定性变换对照；近似件自身只验证与配方一致（bbox/体数/封闭），未对照厂家数据。孔心未从 B-rep 独立测量，已在报告中注明。
9. **文件发布**：staging 内完成全部生成与校验；旧版本备份后原子复制替换稳定路径；当前 `reports/` 清理旧文件后写当前版本，diff 报告另行追加；成功后将 staging 移动到 `runs/<rev>/` 以保留脚本/日志。
10. **未实现/明确后置**：图层筛选与特征树切换在 baseline 中预留字段（全部结构层、closed_solid），CLI 尚未提供切换；手动覆盖与真实 PPT/UI 不存在；SLD、厂家模型联网、专业版/标准版、带圆弧/非矩形板框、完整 Gerber 库均后置。

## 后果

- Phase 1 可在当前机器离线运行并通过 12 个自动化测试；所有生成样例只能视为几何自洽的近似模型。
- Phase 2 首先应接入嘉立创EDA专业版真实/脱敏工程（含底层器件与安装孔），并引入 `verified`/`sourced_unverified` 厂家模型来源；届时需要补齐 `verified` 模型的尺寸/朝向对照校验，不能沿用 Phase 1 的 `passed_with_warnings` 作为厂家精度结论。
- FastAPI/Pydantic/Typer/前端框架引入前应先解决依赖安装稳定性并锁版本；核心的数据契约保持 JSON 可序列化，减少未来迁移成本。
