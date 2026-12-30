# Adapter Card：`solidcraft-cli`

| 字段 | 内容 |
|---|---|
| id | `solidcraft-cli` |
| level | L0 |
| system | SolidCraft CLI |
| version | 0.2.0 |
| status | experimental |
| tested_against | solidcraft-cli 0.44.1（本机 `E:\SolidCraft\solidcraft-cli.exe`） |
| transport | 本地子进程 |
| implementation | `src/pcba_workbench/adapters/solidcraft_cli.py` |

## 职责

封装 Phase 0 已验证的 SolidCraft CLI 最小命令面：`--version`、`run`（JSON 脚本、`--in`、`--save`、`--out`、`--results`、`--json-out`、`--quiet`）、`eval`（`--json-out`）、`snapshot`（`--view iso|top|bottom` 等）。只做调用与错误归一化，不决定业务规则。

## 发现与版本

- 探测顺序：显式参数/`PCBA_WORKBENCH_SOLIDCRAFT_CLI`/`SOLIDCRAFT_CLI` → PATH 中 `solidcraft-cli` → 已知安装路径 `E:\SolidCraft\solidcraft-cli.exe`。
- 0.44.1 为已测试基线；其他版本仅通过当前最小契约的实测才可宣布兼容。
- 失败统一抛 `ToolError`（不存在、非零退出、超时、结果 JSON 缺失/无法解析、空渲染图）。

## 已用能力

- 零件：`run part.json --save part.sc --out part.step --results --json-out part.run.json --quiet`。
- 板/装配：`run ... --in board.sc --save model.sc --out pcba.step --out pcba.stl`。
- 量测：`eval model.sc --json-out ...`；导出 STEP 可再次 `eval` 读回。
- 渲染：`snapshot --in model.sc --out renders/iso.png --view iso --width 1600 --height 1200 --no-grid --no-axes`。

## 已知限制

- 使用的是本机已安装 CLI；不下载/替换/升级 SolidCraft。
- 未校验所有命令，仅上述已验证命令面；丝印二维展示等未实现。
- doctor --smoke 在临时目录验证 box、hole、保存、导出、eval 与 snapshot。

## 验证

- `tests/test_end_to_end.py` 真实调用本机 0.44.1；Phase 0 证据见 `docs/07-phase-0-report.md` §1。

## 2026-12-30 · 0.2.0

run 支持 quality，snapshot 支持 section、body_styles、camera 和 quality。相机与 view 互斥。 层级保持不变。旧版 0.1.0 已由本版替代，保留原调用方式。新增回归见 `tests/test_wave1_core.py`。
