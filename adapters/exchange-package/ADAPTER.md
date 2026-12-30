# Adapter Card：`exchange-package`

| 字段 | 内容 |
|---|---|
| id | `exchange-package` |
| level | L0 |
| system | 通用 PCB 交换文件包（Gerber + Excellon + BOM + 坐标） |
| version | 0.2.0 |
| status | experimental |
| transport | 本地文件目录或 ZIP |
| implementation | `src/pcba_workbench/adapters/exchange_package.py` |

## 职责

**Wave 2 · 0.2.0**　目录和 ZIP 均支持 preview_exchange_package 与 parse_package。前者返回文件、样例、表头、映射、板框与告警。后者接受按 bom、pnp 分组的标准字段到实际列名映射。拒绝不安全压缩路径、歧义文件和缺少位姿字段的输入。 旧版 0.1.0 已由本版替代。新增验收见 `tests/test_wave2_models_inputs.py`。

把通用交换包读取并规范化为 `DesignSnapshot`：板框、板厚、孔、器件实例（位号/层/XY/旋转/型号）、排除项与告警；不做取模、不决定状态/覆盖率。

## 输入要求

- `package.json`：必填 `board_thickness_mm`，可选 `name`。
- `gerber/board_outline.gbr`：Phase 1 仅支持单轮廓、线性、轴对齐矩形（RS-274X）。
- `drill/board.drl`：Excellon，带小数点的 X/Y，工具直径定义。
- `bom/bom.csv|tsv|xlsx`、`placement/placements.csv|tsv`：含 Designator、Mid X/Y、Layer、Rotation、Footprint、型号/料号等；BOM 读取 xlsx 时依赖 openpyxl。
- 单位 mm；输入坐标按板框外接矩形中心平移为工作台坐标。

## 能力

| 能力 | 入口 |
|---|---|
| 解析 Gerber 线性矩形板框 | `parse_gerber_outline` |
| 解析 Excellon 钻孔 | `parse_excellon` |
| 解析 BOM/坐标并生成快照 | `parse_package`（含 `finalize_revision`） |

## 不支持/失败策略

- 非矩形/含圆弧板框、Excellon 无小数点、X/Y 格式不同等直接 `InputError`，不猜测。
- DNP 与非器件元素（TP/FID/MH）写入 `excluded_instances`；有坐标无 BOM 时计入分母并由上层列为身份不完整/缺失。
- 通用包无法推导板厚，缺少 `board_thickness_mm` 直接报错。
- 生产级 Gerber/Excellon 解析（圆弧、复杂轮廓、ODB++ 等）仍需后续增强；本适配器当前为 Phase 1 子集。

## 验证

- `tests/test_exchange_parser.py`；样例 `evals/cases/phase1-demo/input_v1`、`input_v2`。
- Phase 0 同样例验证见 `docs/07-phase-0-report.md` §3。

## 变更记录

| 版本 | 日期 | 变更 |
|---|---|---|
| 0.1.0 | 2026-12-23 | 初版：Phase 1 通用交换包输入 |
