# Skill Card：`part.resolve-model`

| 字段 | 内容 |
|---|---|
| id | `part.resolve-model` |
| level | L1 |
| version | 0.6.0 |
| status | experimental |
| implementation | `src/pcba_workbench/model_library.py` → `ModelLibrary.resolve_instance` |
| depends_on | `knowledge/parametric_families.json@1.4.0`、本地 STEP 索引 |

## 目的

**Wave 2 · 0.5.0**　输入可带 project_custom_bindings。优先按实例绑定，其次按工作区的型号或料号与封装、精确封装，最后按知识库解析。冲突或无效的显式绑定报错。仅自动生成的分支固定返回 approx_unverified。 旧版 0.4.0 已由本版替代。新增验收见 `tests/test_wave2_models_inputs.py`。

把一个器件实例（主要是 footprint + 型号身份）解析成模型来源决策：命中哪个参数化器件族/参数，或明确返回 `missing` 及原因。Phase 1 不访问网络、不生成几何、不声称厂家验证。

**不做什么：** 不下载 STEP、不读取数据手册、不写磁盘、不生成模型。

## 输入 → 输出

- 输入：`Instance`（refdes、footprint、manufacturer_part、supplier_part、side、x/y/rotation）。
- 输出：`Resolution`（status、model_key、family、label、params、reason、source_kind、source、port_direction）。

## 规则

- 0.6.0 替代 0.5.0，保留项目和工作区绑定优先级。先按含库名的完整封装匹配自定义件，再按封装短名查知识库。KiCad 片式 R/C/LED 的英制代码映射到现有规则，仍为自动近似。见 `tests/test_wave7_pro_features.py`。

- 片式：`^(R|C)(0402|0603|0805)$` → `chip`，名义长宽/端头/高度取自知识库。
- QFN/DFN/LQFN 等：从 footprint 的 `_L…_W…` 解析尺寸，`_H…` 可选，缺省高度取知识库默认（当前 0.9 mm，并标注为默认）。
- 片式 LED：`LED0402|0603|0805…` → 与片式 R/C 共用三体生成器（`family=chip`, `kind=led`），高度取 LED 片式表。
- 长方体封装族（v0.2.0 新增）：`soic`（SOIC/SOP/TSSOP/MSOP 默认高 1.55）、`sot223`（SOT-223/89/23 默认 1.6）、`smd_diode`（SMA/SMB/SMC 默认 2.3）、`inductor_smd`（IND-SMD 默认 4.0）；均需 footprint 中有 L/W，缺 L/W 则 missing；默认高度在 reason 中注明。
- `smd_cap`：`CAP-SMD_BD5.0-…` 解析 BD 直径，默认高 5.4 mm；生成圆柱近似。
- 排针 `pin_header`（v0.3.0；v0.4.0 校准）：`HDR-TH_…` 解析针数/间距，端余量 0.5 mm、宽 2.50 mm；`-F/-L` 女性塑高 8.5 mm 且为 1.6×0.4 扁针，`-M` 男性 2.54 mm 且为 0.64×0.64 方针；引脚向下伸出 3 mm。
- `xh_connector`：`CONN-TH_7P-P2.50…` / `CONN-TH_4P-P2.50…` → 长度=针数×间距+2.5 mm 端余量、宽 5.71、高 7.0 mm。
- `xt30`：`CONN-TH_XT30…` → 10×8×10 mm 名义块，端口细节未建模。
- `slide_switch`（v0.4.0）：仅 `SW-TH_SHOU-HAN_SS12D10G4` → 按 EDA STEP 真实模型包络生成的近似（浮置壳体 12.7×6.7×5.2、拨柄、3 引脚）。
- USB-C/TYPE-C：`usb_c` 通用近似，端口方向 `+X` 未经封装校准。
- 不命中或尺寸不足 → `status="missing"`，原因明确；**不猜。**

## 失败策略

- 知识文件缺失/非法 JSON → `KnowledgeError`。
- 未命中/规则缺项 → 返回 `missing`（不抛异常，由上层决定覆盖率与报告）。

## 验收与测试

- `tests/test_end_to_end.py`：R0402、C0402、LQFN-56、USB-C 均解析为 `approx_unverified`；未知封装列 `missing`（缺件测试用例）。
- 自动近似输出必须携带 `source_kind="parametric_approximation"` 与 `status="approx_unverified"`，不得标 `verified`。

## 已知限制

- 厂家模型限本地手动导入。知识库中的所有封装均为名义近似。
- v0.4.0 后真实 PCB3：60/62 可近似（均为 `approx_unverified`），仍缺 U11 STM32F407 核心板模块、U23 JY61P；不可臆测的仍返回 `missing`。
