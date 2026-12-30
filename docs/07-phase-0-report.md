# Phase 0 技术验证报告

- 日期：2026-12-23
- 范围：按 `06-architecture.md` §16 验证 SolidCraft 0.44.1 CLI、嘉立创EDA专业版 4.1.100 的 CLI/bridge、通用交换包。
- 结论：**三条验证链均得到可重复的实际结果**；可以进入 Phase 1 核心竖切实现。存在若干已定位的限制，见第 5 节。
- 证据目录：`workspace/spikes/solidcraft_0_44_1/`、`workspace/spikes/easyeda_4_1_100/`、`workspace/spikes/exchange_package/`。

## 1. SolidCraft 0.44.1 CLI

### 1.1 结果摘要

| 验证项 | 实测结果 | 证据 |
|---|---|---|
| 基本建模/保存/导出 | 参数脚本 `run` 成功生成 `.sc`、STEP、STL；`eval` 可读回 | `solidcraft_0_44_1/parts/`、`out/chip_0805.*`、`out/asym_connector.*`、`out/tht_pin.*` |
| 板框 + 精确孔 | 40×30×1.6 mm 板，2 个 Ø3.1 mm 孔：体积 1895.8474 mm³（理论 1920−2π·1.55²·1.6=1895.85），8 面、封闭；包围盒 `[-20,-15,-1.6]..[20,15,0]` | `board.json`、`out/board.sc`、`out/board.eval.json` |
| STEP 零件导入为组件 | `file.insert_step` + `name` 成功创建组件；`--results --json-out` 返回 component/occurrence ID、transform、warnings | `assembly_v1.json`、`out/assembly_v1.run.json` |
| 装配 | 在 `--in out/board.sc` 上叠加载入 3 个器件并保存 `assembly_v1.sc`，导出 STEP（约 71.8 KB）/STL（约 224 KB）成功 | `out/assembly_v1.*`、`out/assembly_v1.eval.json` |
| 稳定对象名 | `name: "pcba_U1"` → 组件名 `pcba_U1`、occurrence `pcba_U1:1`；`component.list` 可读回树结构 | `out/model_v1.components.json`、`out/model_v2.components.json` |
| 旋转符号 | 输入 3×4 矩阵 `[0,-1,0,tx; 1,0,0,ty; 0,0,1,0]` 产生**顶视逆时针 +90°**；非对称连接器标记/端口位置验证正确 | `rotation_probe.json`、`out/rotation_probe.eval.json` |
| 底层放置 | 绕 X 轴 180° + 平移 `z=-1.6`（板顶为 Z=0）后，底层芯片 z∈[−2.15,−1.6]、连接器 z∈[−3.6,−1.6]，位置正确 | `bottom_probe.json`、`out/bottom_probe.eval.json` |
| 原地重建（同路径覆盖） | v1：U1/U2/J1 → v2：U1 移动+旋转、U2 删除、U3 新增、J1 不变；两次都输出到同一 `out/model.sc`，退出码 0，根组件名保持 `model`；U1/J1 名称保留；STEP 产品名含 `pcba_U1`、`pcba_J1`、`pcba_U3`；STEP 重新读回 10 个封闭体 | `model_v1.json`、`model_v2.json`、`out/model.sc`、`out/model.sc.bak`、`out/model_v2.step`、`out/model_v2.step.eval.json` |
| 对象身份注意项 | 数字 component/occurrence ID 会随导入顺序重新分配（J1 从 10 变为 7）；必须以组件名/occurrence 名对账，不能依赖数字 ID | 同上 |
| 渲染 | `snapshot --in out/model.sc --view iso|top --width 1200 --height 800 --no-grid --no-axes` 成功，GPU 渲染 61 KB/25 KB PNG | `out/renders/model_v2_iso.png`、`model_v2_top.png` |
| 规模性能 | 100×100 mm 板 + 4 孔 + N 个 0805 形状器件（每个 3 bodies），`run` 同时保存 `.sc` 并导出 STEP+STL 并写结果 JSON：N=50 → 386 ms；100 → 402 ms；200 → 846 ms；300 → 1127 ms；300 时 901 个封闭体、300 个唯一组件名、输出合计 9.24 MB | `gen_perf.py`、`perf/assembly_*.json`、`perf/out_*/` |

### 1.2 操作层面的事实（实现时必须记住）

- `run` 语法实测可用：`solidcraft-cli.exe run <script> --in <base.sc> --save <out.sc> --out <out.step> --out <out.stl> --results --json-out <result.json>`。
- `file.insert_step` 的 `name` 实测决定组件名（`component_name` 传入值未成为组件名）；用 `name` 作为稳定对象名。
- `matrix` 参数按行主序 3×4 输入，平移在最后一列（第 4/8/12 项）；几何结果符合标准列向量旋转矩阵约定（顶视 +90° 为逆时针）。
- 覆盖保存时 CLI 自动生成 `.bak`；正式工作台会自己在 staging 目录生成后原子替换，并管理备份/历史。
- `eval` 不接受 `--quiet`；`run` 可加 `--quiet`，但需 `--results` 才能从 `--json-out` 得到命令返回数据。
- 300 个 0805 简单体约 1.1 s 只说明 CLI/装配开销可控；真实厂家 STEP 面数更高、加载更重，不能把此数字当作整板 10 分钟目标的保证。仍需用真实器件 STEP 和真实工程测。
- `component.list` 作为脚本在已有 `.sc` 上运行（`run list_components.json --in out/model.sc --results --json-out ...`），返回组件树、occurrences、features、bodies，可用于重建对账/验证。

## 2. 嘉立创EDA专业版 4.1.100

### 2.1 CLI/bridge 可用性结论

- CLI 版本：`JLCEDA Pro 4.1.100.53085c8e`。
- Windows PowerShell 直接管道可能拿不到 GUI 子系统的 stdout；**使用 `Start-Process -RedirectStandardOutput/-RedirectStandardError`** 可可靠捕获。帮助文档本身也提示了这一点。
- `open --headless true` 实测能在约 5 s 内启动隐藏的无头编辑器会话（不弹可见窗口），返回 `sessionId`；`invoke --session <id> --code-file <path> --timeout ...` 可执行 JS。`--code` 与 `--code-file` 互斥；路径含空格时必须加引号。
- `session list`、`session close --destroy`、`stop` 均可用；验证结束已关闭会话并停止后台服务器（无残留 `lceda-pro` 进程）。
- 独立脚本中 `eda.sys_FileSystem.saveFileToFileSystem` 被拒绝：**“未启用扩展和独立脚本的外部交互权限”**；`saveFile` 会弹保存对话框，不适合 CLI。当前验证通过导出 File 对象的 `arrayBuffer()` → base64 → 经 invoke stdout 写回工作区实现文件落地；生产适配器可采用此路径（大文件需分块/考虑内存），或未来启用合适的扩展权限/其他导出路径。

### 2.2 数据读取与导出结果

在无头会话中创建了临时测试工程并放置了 3 个来自系统库的真实器件，验证 API：

| 项 | 结果 |
|---|---|
| 工程/PCB | `open --headless` 得到空编辑器；通过 `dmt_Project.createProject` + `openProject` 创建并打开临时工程；打开后自带 PCB1。真实工程应直接用 `open --path <工程路径>`，需用户工程样例再验证 |
| 器件读取 | `pcb_PrimitiveComponent.getAll()` 返回器件对象；可读设计ator、footprint、layer、x、y、rotation、addIntoBom、model3D、manufacturer、manufacturerId、supplierId、otherProperty（含 datasheet/3D Model 字段）、pads 等 |
| 放置验证（mil） | C1523 电容 C1 @(4000,3000) rot 0；C25879 电阻 R1 @(5000,3000) rot 90；C2040 RP2040 U1 @(6000,4000) rot 180；均为顶层、`addIntoBom=true`，3D 模型名分别含 `C0402_L1.0-W0.5-H0.5`、`R0402_L1.0-W0.5-H0.4`、`LQFN-56...`；pads 数 2/2/57 |
| 坐标/单位 | API 的 x/y 为 **mil**；`pcb_Layer.getStackup()` 返回 `unit:"mil"`、`totalThickness: 62.993112`（=1.600025 mm）；导出 PnP mm 时 4000 mil → 101.6 mm，证明换算 x_mm = mil × 0.0254 |
| 板框 | `PCB_PrimitiveLine` 不适用于板框；必须用 `pcb_PrimitivePolyline.create("", 11, polygon, lineWidth, false)`，其中 `polygon = pcb_MathPolygon.createPolygon(["R", x, y, w, h, 0, 0])`。实测 layer 11（BOARD_OUTLINE）读回 `["R",2000,1500,6000,4000,0,0]`，即 6000×4000 mil = 152.4×101.6 mm；`pcb_PrimitivePolyline.getAll()` 可按 layer 11 过滤 |
| 元件稳定 ID | 自建系统库器件 `getState_UniqueId()` 为空字符串，`getState_PrimitiveId()` 非空；真实工程应优先用唯一 ID，缺失时用位号+层、并处理位号变化 |
| PnP 导出 | `pcb_ManufactureData.getPickAndPlaceFile("phase0_pnp","csv","mm")` 返回 File，1434 bytes；实际为 **UTF-16LE + TAB**，有 BOM，列含 Designator、Mid X/Y(mm)、Layer(T/B)、Rotation、Footprint、Device、Value、Supplier 等；已保存 `exports/pnp.csv` 并成功解析 3 个实例，坐标/旋转与 API 一致 |
| BOM 导出 | `getBomFile("phase0_bom","csv")` 返回 UTF-16LE TAB 格式，600 bytes；列含 Designator、Footprint、Value、Manufacturer Part、Manufacturer、Supplier Part；`xlsx` 同源 6930 bytes，openpyxl 可读（已装 openpyxl 3.1.5 于项目 venv）。已保存 `exports/bom.csv`、`bom.xlsx` |
| STEP 导出 | `get3DFile("phase0_step","step",["Component Model"],"Outfit",true)` 成功返回 STEP（约 4.19 MB；耗时约 5.1 s 首次、3.4 s 重导）；`exports/eda_phase0_with_outline.step` 可被 SolidCraft `eval` 读回 6 个封闭体；STEP 产品名含 C1、R1、U1 及板/工艺层产品。无板框时导出也有一个板体，有板框后板体尺寸变为 152.4×101.6 mm 左右 |
| IPC-2581C | `getIpc2581CFile(...)` 返回 `{}` 2 字节（有/无板框、保存前后均如此）；4.1.100 无头合成工程下不可用；不应作为首期主依赖 |
| 项目清理副作用 | 临时工程 **`PCBA3D-WB-Phase0-Spike-1798001455379`**（uuid `a266cefa13204327ae6f4a488d1a360b`）由 API 创建；删除其 PCB/Panel/Schematic 后 `deleteBoard`/`deleteProject` 仍返回 false，停止并重开服务后工程仍可查询到。若它出现在用户的嘉立创EDA工作区，请手动删除；这是验证产生的测试工程，不是用户项目。脚本中保留其 UUID 便于追踪 |

### 2.3 对专业版适配器的架构结论

1. **首期主路径可行且首选**：无头/已打开编辑器 → `invoke` 采集板框（layer 11 的 polyline/line/arc）、叠层厚度、器件实例与元数据；同时调用制造数据 API 导出 PnP/BOM/STEP 文件。
2. **不要依赖 IPC-2581C**（在本机 4.1.100 的测试中为空）。STEP 可作为几何参照或备选数据源，但最终工作台的简化结构模型/缓存/近似件仍由自己的 L0/L1/L2 流程生成；直接照搬 EDA STEP 会带入不需要的工艺层/复杂细节，并且缺失模型的处理需另做。
3. 坐标单位转换、底层旋转/镜像仍是核心风险；API 的 x/y 单位（mil）和 PnP 的 mm 已验证，但底层样例尚未做真实板级验证，Phase 2 用真实工程夹具验证。
4. 真实已有工程文件（`.eprj3` 目录）的 `open --path` 读取链尚未验证（本轮只用 API 创建了合成工程）；用户提供真实脱敏工程后优先补测。不得把合成工程结果等同于真实项目已验证。

## 3. 通用交换包

在 `workspace/spikes/exchange_package/` 编写了无依赖最小解析器与合成样例：

- `gerber/board_outline.gbr`：RS-274X，`%FSLAX46Y46*%`、`%MOMM*%`、100×100 mm 闭合矩形（线性线段）。
- `drill/board.drl`：Excellon，METRIC，4 个 Ø3.1 mm 孔，坐标 (−44,−44)…(44,44) mm。
- `bom/bom.csv`：5 个器件 + 1 个测试点（TP1）；`placement/placements.csv`：5 个器件 + TP1 + DNP 器件 R99。
- `parse_exchange.py` 实测输出（`parsed_exchange_report.json`）：
  - 板框 100.000×100.000 mm 闭合，包围盒中心为原点，4 个 Ø3.1 mm 孔；
  - 规范化后实例 5 个：U1 top (−10,−5) rot180；R1 top (−30,10) rot90；C1 top (−35,−20) rot0；C2 bottom (20,−30) rot0；J1 top (30,10) rot0；
  - 排除 TP1（测试点）与 R99（DNP）；无 BOM 缺位号告警（TP1/R99 有 BOM 行，实际通用包若缺行会单列 `placement_without_bom`）。
- 同一个解析器的 EasyEDA 导出兼容部分成功读取 `exports/pnp.csv` + `bom.csv`：解析 3 个实例（C1/R1/U1），坐标/旋转/料号与 PnP 一致——证明“EDA 导出包 → 通用规范化入口”在基础格式上可复用。
- 限制：当前解析器只支持线性板框和显式/模态坐标；**不支持 Gerber 圆弧/挖空/多轮廓/单位不统一/Excellon 无小数点省略格式/多工具文件之外的变体**；生产实现需引入成熟解析库或补全算法并加真实导出文件回归。曾尝试安装 gerbonara 1.5.0，pip 依赖解析在当前网络下长时间无响应，已终止并卸载；未把其纳入本轮结论。

## 4. 验证通过后的实现决定

1. **SolidCraft 装配以 STEP 组件导入为主**：`file.insert_step`（parts 来自参数化生成或厂家 STEP 简化后的缓存）→ `name` 稳定对象名 → `matrix` 放置 → 保存 `.sc`、导出 STEP/STL；不要依赖数字 component ID，要维护 `instance_id → 对象名` 的基线映射。
2. **原地重建采用“同一路径 staging + 原子替换”**：SolidCraft 本身可以覆盖同一 `.sc`；工作台先写 staging，校验通过后替换，旧版本保留备份。首期可基于设计快照重新计算整套几何，无需依赖 SolidCraft 修改旧文件的内部记录；稳定对象名已实测可行。
3. **专业版输入双轨**：API 结构化采集（器件、板框、叠层）为主；制造导出（PnP/BOM/STEP）为交叉校验和备选。`getPickAndPlaceFile`/`getBomFile` 返回文件内容需经 invoke 取回（base64 或后续更好途径）。
4. **通用交换解析**：首批采用 CSV/TSV（含 UTF-16 BOM）、Gerber 线性轮廓 + Excellon 基本钻孔；把 `gerbonara` 等成熟库作为 Phase 1 依赖选型项，先验证安装与真实导出文件支持，再替换/增强本轮的最小解析器。
5. **坐标系验证**：内部右手 mm，Z 上，板顶 Z=0；mil→mm ×0.0254；从 MIL 输入转换后孔位/高度取整误差要控制在 ≤0.1 mm 内（EDA mil 源精度本身为 0.0254 mm/单位，缩放符合预期）。
6. **版本基线**：本轮结果是 `solidcraft 0.44.1` / `lceda-pro 4.1.100` 的已测试档案；实现时通过运行时探测 + 契约自检，升级后重跑，不把 API 名称散落硬编码。

## 5. 未解决/需要在后续阶段继续验证

| 项 | 状态/影响 | 下一步 |
|---|---|---|
| 真实嘉立创EDA工程文件读取（`open --path` + 实际板框/孔/底层器件） | 仅用合成 API 工程验证；底层真实样例未测 | 用户提供脱敏工程 / Phase 2 真实样例；补测底层旋转、安装孔（不同孔类型）、板框含圆弧/槽 |
| 嘉立创EDA标准版 | 本机未安装，未验证 | 安装或提供导出样例后实现/契约测试 |
| 安装孔/槽读取 | 本轮仅验证板框 polyline、叠层、器件；未验证实际安装孔图元如何读取（pad/hole/via 具体类型与单位） | 真实工程样例中确认；合成 fixture 的钻孔仅用于通用包 |
| 封装/STEP 轻量化与真实厂家模型 | 本轮用 0805 方块等简单体；未验证真实 STEP 简化、面数/性能 | Phase 1/2 用真实厂家 STEP（约 48 脚/QFN/RP2040 等）测装配/导出与简化效果 |
| 丝印二维层在 SolidCraft 的展示/导出可行性 | 未验证 | 首期先作为 UI 展示层/渲染可选，报告明示不进入 STEP/STL 实体，或 Phase 1 小型 spike |
| 特征树保留模式的真实语义 | 只验证了脚本生成/`.sc` 保存与重新读取；未验证厂家 STEP 的编辑特征 | 首期对近似件保留参数脚本；厂家 STEP 如实说明只有导入特征 |
| SLD 输出 | 已安装 SOLIDWORKS 2024 SP0.1，尚未集成 | B-11 阶段单独 spike（COM 自动化/版本探测/许可）；不阻塞首期 |
| 临时测试工程残留 | 专业版 API `deleteProject` 返回 false，可能留在 EDA 工作区 | 若可见请手动删除 `PCBA3D-WB-Phase0-Spike-1798001455379`；后续避免在用户真实账号中随意建工程 |

## 6. 下一步（Phase 1 核心竖切）

按 `06-architecture.md` §16，建议在 Phase 1 先交付一条**不依赖 UI 的端到端命令**：

1. 建立 `src/pcba_workbench` 项目骨架与领域模型（Pydantic）、项目/工作区管理；
2. 通用交换包输入（至少覆盖本轮合成包与 EasyEDA PnP/BOM 导出）→ 规范化设计快照；
3. 模型解析/缓存接口 + 基础参数化器件族（0402/0603/0805 片式、SOT/SOIC/QFP 类、常见排针等起步）+ 缺件近似/状态；
4. `assembly.build-board` 用已验证的 SolidCraft 命令生成 `.sc`、STEP、STL，并输出覆盖率/校验/缺失清单 + 渲染图；
5. 用同一基线实现 `rebuild-pcba` 的差异与原地更新，随后接入 UI。

本轮未开始实现代码；Phase 0 已完成，下一步的代码与测试属于 Phase 1。

## 7. 关键证据文件索引

**SolidCraft**（`workspace/spikes/solidcraft_0_44_1/`）
- `board.json`、`out/board.sc`、`out/board.eval.json`
- `out/chip_0805.sc/.step/.stl`、`out/asym_connector.*`、`out/tht_pin.*`
- `assembly_v1.json`、`out/assembly_v1.sc/.step/.stl`、`out/assembly_v1.run.json`、`out/assembly_v1.eval.json`
- `rotation_probe.json`、`out/rotation_probe.eval.json`、`bottom_probe.json`、`out/bottom_probe.eval.json`
- `model_v1.json`、`model_v2.json`、`out/model.sc`、`out/model_v1.step`、`out/model_v2.step`、`out/model_v2.step.eval.json`、`out/model_v1.components.json`、`out/model_v2.components.json`
- `out/renders/model_v2_iso.png`、`out/renders/model_v2_top.png`
- `perf/assembly_50.json…assembly_300.json`、`perf/out_50/…out_300/`、`gen_perf.py`

**嘉立创EDA专业版**（`workspace/spikes/easyeda_4_1_100/`）
- `exports/pnp.csv`、`exports/bom.csv`、`exports/bom.xlsx`、`exports/eda_phase0.step`、`exports/eda_phase0_with_outline.step`、`exports/eda_phase0_with_outline.step.eval.json`、`exports/ipc2581.xml`
- `help.out.txt`、`open_headless_bare.out.txt`、`open_test_project.out.txt`、`open_pcb_doc.out.txt`
- `place_probe_components.out.txt`、`place_probe_components.js`、`create_outline.out.txt`、`export_small_after_outline.out.txt`、`export_step_after_outline.out.txt`
- `docs_api/`、`docs_methods/`（从已安装 4.1.100 现场读取的 API 参考，供适配器实现用）
- 清理记录：`cleanup_test_project.out.txt`、`cleanup_retry.out.txt`、`cleanup_deep.out.txt`、`stop_server_final.out.txt`

**通用交换包**（`workspace/spikes/exchange_package/`）
- `gerber/board_outline.gbr`、`drill/board.drl`、`bom/bom.csv`、`placement/placements.csv`
- `parse_exchange.py`、`parsed_exchange_report.json`
