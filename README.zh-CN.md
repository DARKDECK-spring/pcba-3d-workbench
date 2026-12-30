<div align="center">

# PCBA 3D Workbench

**面向结构配合、干涉检查与改版原地更新的本地优先、轻量化 PCBA 3D 重建桌面工作台**

[![Version](https://img.shields.io/badge/version-1.2.0-2563eb.svg)](CHANGELOG.md)
[![Python](https://img.shields.io/badge/python-3.11%2B-3776ab.svg)](pyproject.toml)
[![Core Deps](https://img.shields.io/badge/核心依赖-仅标准库-10b981.svg)](pyproject.toml)
[![License: MIT](https://img.shields.io/badge/license-MIT-f59e0b.svg)](LICENSE)
[![CI](https://img.shields.io/badge/CI-离线与跨平台检查-6366f1.svg)](.github/workflows/ci.yml)

**[English](README.md)** | **简体中文**

</div>

---

## 为什么做 PCBA 3D Workbench？

硬件与结构协同过程中，机械侧真正需要的是**尺寸可信、外形完整、轻量封闭、改版可追溯**的 PCBA 名义三维模型，用于外壳配合、端口对齐、安装孔核对与装配演示——而不是动辄几十 MB 的冗余导出、靠眼猜的器件高度，或者每次改板挪动电阻后都要在结构 CAD 里重做装配约束。

**PCBA 3D Workbench** 从 PCB 设计文件出发，以确定性几何与厂家数据为依据自动生成结构可用的 PCBA 3D 模型，忠实记录每个器件的来源与校验状态，并在 PCB 改版时**原地更新同一个模型路径**、保留未变对象身份并输出可视化差异报告。

| 本工作台专注解决 | 本工作台刻意不做（清晰边界） |
|---|---|
| 板框（矩形/圆角矩形）、板厚及设计原值安装孔 | 内部铜走线、过孔、焊盘与阻焊层的实体建模 |
| 顶/底层器件外形、插件伸出引脚、接口端口与可识别特征 | 焊锡斜坡/焊脚等工艺焊点形状与制造级公差叠加 |
| 可选的**二维丝印展示层元数据**（非实体、不参与结构校验） | 电路/信号完整性/热/结构 CAE 仿真 |
| 严格区分四态校验（`已校验`/`有来源待校验`/`自动近似`/`缺失`） | 静默把猜测尺寸或近似模型标成厂家精度已验证 |
| 改版后同路径原地重建、对象身份保留与可视化差异对比 | 绑定特定云端/私有 Agent 宿主或 Electron/Qt 重型框架 |

---

## 效果展示

> 以下展示图由仓库内置的公开合成演示样例（[`evals/cases/phase1-demo`](evals/cases/phase1-demo/)）实时生成。因合成样例全部使用参数化族规则且未关联厂家图纸，5 个实例均诚实标记为 `approx_unverified`（已校验覆盖 `0%`）。

<table>
  <tr>
    <td width="50%" align="center">
      <img src="docs/assets/demo-iso.png" alt="合成 PCBA 等轴测渲染图" width="100%" />
      <br /><sub><b>SolidCraft 等轴测渲染</b> — 板体、4×安装孔、QFN、USB-C 接口与贴片阻容</sub>
    </td>
    <td width="50%" align="center">
      <img src="docs/assets/demo-three-view.png" alt="第一角投影三视图自动拼版" width="100%" />
      <br /><sub><b>第一角投影三视图自动拼版</b> — 纯 Python 标准库 PNG 引擎同尺度拼版</sub>
    </td>
  </tr>
</table>

---

## 核心特性

### 轻量化原生桌面软件形态
- **零 Electron / 零 Qt / 零浏览器标签页**：Windows 下默认通过超轻量可选依赖 `pywebview` 直接复用系统内置 **Edge WebView2** 原生桌面窗口，集成 WinForms 原生文件/目录弹窗与窗口状态持久化；未安装 `pywebview` 时自动平滑降级为纯标准库 **Tkinter**（`--ui tk`）。
- **成熟 4 区可停靠 CAD 界面**：参考 Fusion 360 / SolidWorks / Altium / Bambu Studio 工程界面规范，提供 **Precision CAD Dark（默认）** 与 **Engineering Studio Light** 双主题、可拖拽调整宽高的停靠面板、42 px 紧凑命令栏、26 px 工程状态栏与 `Ctrl+K` 全局命令面板。
- **100% 离线自包含**：前端完全基于原生 HTML5 / CSS3 / WebGL / ES Modules，零外部 CDN、零在线字体、零前端打包依赖。

### 硬件加速 3D CAD 视口 2.0 与 2D 摆放编辑器
- **WebGL 3D 专业视口**：
  - 右上角交互式 **3D ViewCube** + **220 ms 缓动平滑相机动画**（`1–6` 视角快捷键、`F` 一键聚焦）。
  - **基于包络的机械预检**：按 `C` 同步切换 3D 和 2D 的红色干涉区、琥珀色孔安全环与橙色悬挑框。点击「预检告警」或「报告与校验 → 干涉与间隙」，可调整孔安全间隙、重算并按位号定位。重算只更新当前视图，缺失模型不参与，近似件未经厂家精度校验。
  - **真实 3D WebGL 透视毫米地板网格**（5/10 mm 分级 + 世界 X/Y 轴，适配双主题，`G` 键切换）。
  - **着色与投影模式**：实体着色、半透明透视（X-Ray）、线框模式、正交 / 透视投影切换。
  - **60fps GLSL 实时 XYZ 截面剖切**：滑块拖动实时剖开整板 PCBA，剖面边缘高亮标示（`X` 键开关）。
  - **3D 拾取、悬停尺寸浮标、孤立查看模式（`I`）、3D/2D 器件右键 CAD 菜单、双器件 3D 测距（`M`）与 BOM 双击直达聚焦**。
- **交互式 2D PCB 摆放与临时覆盖画布**：
  - 毫米网格、拖拽平移与滚轮缩放、顶/底层筛选、两点测距，支持**直接拖拽或 `+90°` 微调器件临时摆放**（同步显示原位虚线轮廓与琥珀色位移箭头；明确标识为临时覆盖，改版重建时自动丢弃并记入差异报告）。
- **高清渲染图与可视化版本差异**：
  - 内置 6 视角（`iso`/`top`/`bottom`/`front`/`left`/`three-view`）与在线触发 SolidCraft B-Rep 剖切渲染。
  - 支持历史任意两版快照对比，顶部直观呈现 **PCB 变更平面图**（新增/删除/移动/旋转/孔位变化/丢弃覆盖/图层忽略一目了然）。

### 多格式 PCB 输入适配
- **嘉立创EDA专业版一键桥接**（[`extensions/easyeda-pcba3d`](extensions/easyeda-pcba3d/)）：内嵌本机桥接服务（`127.0.0.1:8765`）与 `.eext` 扩展，在 PCB 编辑器中一键发送生成。
- **KiCad 6 / 7 / 8 原生适配器**（[`kicad_pcb.py`](src/pcba_workbench/adapters/kicad_pcb.py)）：纯标准库 S-expression 解析器，支持矩形与四圆角 `gr_arc` 板框、安装孔、顶/底层 Y 轴换算及 DNP/基准点/测试点自动排除。
- **Eagle / Fusion Electronics**：新建或重建时选择 `.brd (XML)`，可填默认板厚，预览板框、圆角、安装孔、排除项数量和前五个器件。
- **嘉立创EDA标准版离线适配器**（[`easyeda_std.py`](src/pcba_workbench/adapters/easyeda_std.py)）：支持标准版 PCB JSON 与导出 CSV/ZIP 包。
- **通用交换包**（[`exchange_package.py`](src/pcba_workbench/adapters/exchange_package.py)）：支持目录或 `.zip`（Gerber RS-274X + Excellon 钻孔 + CSV/XLSX BOM + 坐标 CSV），向导内置输入预览与自定义列映射。

### 诚实模型库、厂家 STEP 确定性校验与 B-09 参数化定制
- **厂家 STEP 绑定与确定性校验**：支持按工作区料号/封装或项目实例绑定本地 `.step`（初始状态 `sourced_unverified`）；仅在经 SolidCraft 测量全部体封闭、三轴外包络误差 `≤ 0.1 mm` 且用户显式确认后才升级为 `verified`。
- **B-09 参数化定制外形生成器**：内置 5 套工业实体模板（`box` 矩形壳体、`cylinder` 圆柱体、`board_module` 带双排针子板模块——适用于核心板/IMU/OLED 等缺失模块、`connector_port` 带插口连接器、`switch_actuator` 带拨柄开关），可在检查器一键建模入库并保留于后续重建。
- **版本化参数化族知识库（`v1.4.0`）**：覆盖 0402–2512 贴片阻容与 LED、QFN/DFN、QFP/LQFP、BGA、SOIC/SOP/TSSOP、SOT-23/89/223、TO-220/252/263、SMA/B/C 二极管、贴片电感/电解电容、晶振、轻触/滑动开关、单/双排排针、XH、XT30、接线端子与 USB-C。
- **引用保护缓存管理**：支持检索、查看、单项删除与一键清理未被任何项目/历史基线引用的参数化缓存。

### 原地重建、批量队列与多格式导出
- **改版原地重建**：保持 `model_project_id`、`model/model.sc` 路径、组件对象名与自定义 STEP 绑定不变；旧版自动留档 `history/`；临时覆盖自动清空并写入 `diff-latest.md`。
- **图层化选择与特征树开关**：按板体、顶/底层器件、插件引脚、接口端口、可选 2D 丝印灵活控制生成范围；支持 `closed_solid`（默认封闭实体）与可重放 `parametric_tree`（保存 `model_script.json` + `parameters.json`）。
- **交付物导出**：SolidCraft `.sc`、STEP、STL、可选 3MF / OBJ / GLB、可选 **SolidWorks COM 原生 `.SLDASM/.SLDPRT`**（强制校验 OLE2 二进制头 `D0 CF 11 E0 A1 B1 1A E1`，绝不以假后缀冒充）、正交渲染图及 Markdown/CSV/JSON 报告。
- **板级交付物**：按 `Esc` 返回板级检查器，快捷导出 GLB 3D 或生成单文件离线 HTML 工程审查册。两项也可用 `Ctrl+K` 搜索。审查册包含已发布的预检、双覆盖率、校验、差异、渲染图与 BOM，可直接打印。交付包可单独勾选两种文件。
- **批量队列与只读环境自检**：支持多项目串行批量重新生成；只读探测本机 SolidCraft / EasyEDA Pro / EasyEDA Std / SolidWorks 版本（绝不启动外部 GUI）并提供 SolidCraft 契约自检。

---

## 系统架构

```mermaid
flowchart LR
    subgraph Inputs["L0 输入适配器"]
        A1["嘉立创专业版<br/>一键桥接 / 快照"]
        A2["KiCad 6/7/8<br/>.kicad_pcb"]
        A5["Eagle / Fusion<br/>.brd XML"]
        A3["嘉立创标准版<br/>JSON / 交换包"]
        A4["通用交换包<br/>Gerber+钻孔+BOM+坐标"]
    end

    subgraph Core["确定性核心引擎（Python 3.11 标准库）"]
        N["规范化设计快照<br/>DesignSnapshot"]
        M["模型库与缓存<br/>STEP 校验 · B-09 · v1.4.0"]
        G["几何坐标与图层<br/>变换计算"]
        D["差异对比与<br/>确定性校验"]
    end

    subgraph CAD["CAD 建模内核"]
        SC["SolidCraft CLI<br/>.sc · STEP · STL · 3MF · PNG"]
        SW["SolidWorks COM<br/>可选 .SLDASM（B-11）"]
    end

    subgraph UI["开放交互入口"]
        DK["原生桌面工作台<br/>Edge WebView2 / Tkinter"]
        API["本机 REST API<br/>与串行任务队列"]
        CLI["开放命令行<br/>pcba-workbench"]
    end

    Inputs --> N --> M --> G --> SC
    SC --> D
    SC -.-> SW
    Core <--> API
    API <--> DK
    Core <--> CLI
```

### 开放 Skill 分层规范（`L0`–`L3`）
| 层级 | 定义 | 目录 |
|---|---|---|
| **L0 Adapter** | 对外部 CAD/EDA 工具与格式的薄封装 | [`adapters/`](adapters/README.md) |
| **L1 Atomic Skill** | 单一、确定性、可独立验收的原子能力 | [`skills/`](skills/README.md) |
| **L2 Composite Skill** | 组合 L1 完成子交付的流程能力 | [`skills/`](skills/README.md) |
| **L3 Workflow** | 端到端用户工作流（`generate-pcba`、`rebuild-pcba`） | [`workflows/`](workflows/README.md) |

---

## 快速开始

### 1. 安装环境

```powershell
git clone https://github.com/DARKDECK-spring/pcba-3d-workbench.git
cd pcba-3d-workbench

python -m venv .venv
.\.venv\Scripts\Activate.ps1

# 安装核心包（零第三方运行时硬依赖）
pip install -e .

# Windows 推荐：安装轻量 Edge WebView2 原生桌面窗口支持
pip install -e ".[desktop]"

# 可选：支持 .xlsx 格式 BOM 读取
pip install openpyxl
```

### 2. 环境与版本自检

```powershell
pcba-workbench doctor --smoke --json
```

### 3. 运行公开合成演示样例（首次生成 → 原地重建 → 查看摘要）

```powershell
# 从内置公开合成交换包生成 v1
pcba-workbench generate --project phase1-demo --input .\evals\cases\phase1-demo\input_v1

# 改版后在同一个 model/model.sc 上原地重建 v2 并写出差异报告
pcba-workbench rebuild --project phase1-demo --input .\evals\cases\phase1-demo\input_v2

# 查看当前覆盖率、校验与差异摘要
pcba-workbench show --project phase1-demo
```

### 4. 启动原生桌面工作台

直接双击根目录的 [`Start-PCBA-Desktop.cmd`](Start-PCBA-Desktop.cmd)，或在终端执行：

```powershell
# 自动选择最佳桌面后端（优先 Edge WebView2，无依赖时自动降级 Tkinter）
pcba-workbench desktop --port 8765

# 显式指定桌面后端
pcba-workbench desktop --ui webview --port 8765
pcba-workbench desktop --ui tk --port 8765

# 或独立运行本机 HTTP 服务（追加 --read-only 可禁用 UI 写接口）
pcba-workbench serve --host 127.0.0.1 --port 8765
```

---

## 常用 CLI 与 REST API 速查

### CLI 命令

```powershell
# 多格式输入与生成
pcba-workbench generate       --project demo --input .\pkg_or_zip --quality fine --feature-tree parametric_tree
pcba-workbench rebuild        --project demo --input .\pkg_v2_or_zip
pcba-workbench generate-kicad --project kicad-demo --input .\board.kicad_pcb
pcba-workbench generate-eagle --project eagle-demo --input .\board.brd --extra-export glb
pcba-workbench clearance --project demo --hole-keepout-mm 1.0 --json
pcba-workbench export-glb --project demo
pcba-workbench export-dossier --project demo --out .\review.html
pcba-workbench generate-std   --project std-demo   --input .\board.json

# 厂家 STEP 绑定、B-09 参数化定制与确定性校验
pcba-workbench model bind-step --step .\part.step --footprint R1206 --json
pcba-workbench model create-parametric --template board_module --params-json '{"length_mm":28,"width_mm":12}' --footprint "Module:Core" --json
pcba-workbench model verify --model-key <model_key> --nominal-size-mm 3.2 1.6 0.55 --confirm-verified --json

# 缓存管理、历史版本对比、批量任务与可选 SolidWorks 导出
pcba-workbench cache list --json
pcba-workbench cache purge --json
pcba-workbench revisions --project demo --json
pcba-workbench diff --project demo --from <revA> --to <revB>
pcba-workbench batch-regenerate --projects demo demo2 --quality fine --json
pcba-workbench export-sld --project demo --json
```

### 本机 REST API

所有写接口（除受 CORS 白名单保护的 EasyEDA Pro `POST /api/import` 外）均校验本机同源会话令牌 `X-Workbench-Token`（通过 `GET /api/bootstrap` 获取）。完整契约详见 [ADR-0007](docs/decisions/0007-wave3.md) 与 [ADR-0008](docs/decisions/0008-wave7.md)。

| 路由 | 用途 |
|---|---|
| `GET /api/bootstrap`、`/api/doctor`、`POST /api/doctor/smoke` | 启动初始化、工具版本探测与 SolidCraft 契约自检 |
| `GET /api/projects`、`/api/project/<id>`、`/api/project/<id>/scene` | 项目列表、详情与 3D/2D 场景清单 |
| `POST /api/projects/preview-input`、`/api/projects/generate`、`/api/project/<id>/rebuild` | 输入预览、异步生成与原地重建 |
| `GET/PUT/DELETE /api/project/<id>/overrides`、`POST /api/project/<id>/regenerate` | 临时手动摆放与图层/设置重新生成 |
| `GET /api/project/<id>/revisions`、`/api/project/<id>/diff`、`POST /api/project/<id>/section-render` | 历史修订、任意两版对比与 B-Rep 剖切渲染 |
| `GET /api/models/cache`、`/api/models/templates`、`POST /api/models/bind-step\|create-parametric\|verify` | 缓存管理、B-09 参数化建件与 STEP 校验 |
| `POST /api/projects/batch-regenerate`、`GET /api/batches`、`POST /api/project/<id>/export-sld` | 多项目批量队列与可选 SolidWorks COM 导出 |
| `GET /api/project/<id>/clearance?hole_keepout_mm=1.0` | 按已保存临时摆放和图层计算包络预警，`scene.clearance` 使用默认间隙 |
| `POST /api/project/<id>/export-glb`、`POST /api/project/<id>/export-dossier` | 发送空对象，返回文件信息与下载 URL。交付包可按 `glb` 和 `dossier` 选取已生成的文件 |

预览、生成与重建支持 `adapter="eagle_brd"`，输入为 Eagle 6+ 或 Fusion Electronics 的 XML 板文件。板框限 Dimension 层的闭合矩形或四等半径圆角矩形。板厚缺失时会提示核实，默认取 1.6 mm。

发布流程写出 `reports/clearance.md` 和 `reports/clearance.json`。预检只评估可见模型的轴对齐包络。三轴穿透和板边悬挑的默认容差为 0.05 mm，端口悬挑仅作提示。审查册按已发布版本汇总，重新发布后需再次导出。

---

## 校验状态与诚实口径

每个器件实例都持久化来源与四态校验状态，绝不混淆近似件与厂家校验件：

| 状态 | 含义 | 计入总覆盖（≥95% 门槛） | 计入已校验覆盖 |
|---|---|---|---|
| `verified` | 已关联厂家/定制 STEP，并通过封闭体检查、三轴 `≤ 0.1 mm` 名义尺寸核对与用户确认 | 是 | **是** |
| `sourced_unverified` | 已导入厂家 STEP 或参数化定制模型，尚未完成名义尺寸确认 | 是 | 否 |
| `approx_unverified` | 缺模型时按封装族规则自动生成的参数化近似体 | 是 | 否 |
| `missing` | 无可用几何或身份不完整，视口中仅以红色幽灵框提示 | **否** | 否 |

- **坐标系约定**：右手系、单位 mm、Z 轴向上；XY 原点位于板框外接矩形中心；PCB 顶面为 `Z = 0`（板体占 `[-thickness, 0]`，顶层器件向 `+Z`，底层器件向 `-Z`）。
- **验收指标**：关键尺寸误差 `≤ 0.1 mm`、旋转误差 `≤ 0.5°`（仅对 `verified` 实例作通过判定；近似件单独列出）。

---

## 目录结构与文档索引

```text
pcba-3d-workbench/
├── src/pcba_workbench/          # Python 3.11 核心引擎、适配器、API、桌面壳与 web_static 前端
├── extensions/easyeda-pcba3d/   # 嘉立创EDA专业版一键桥接扩展源码与打包脚本
├── knowledge/                   # 版本化参数化器件族规则 parametric_families.json (v1.4.0)
├── evals/cases/phase1-demo/     # 公开合成交换包测试样例（v1 / v2）
├── adapters/ skills/ workflows/ # 开放 L0–L3 能力卡与工作流定义
├── tests/                       # 103 项自动化单元测试、API、CAD 与 WebView2 集成测试
├── docs/                        # 需求基线、架构文档、ADR 决策记录与使用指南
├── Start-PCBA-Desktop.cmd       # Windows 无控制台桌面启动器
└── pyproject.toml               # 包配置（核心零依赖 + 可选 [desktop] 依赖）
```

- [需求基线](docs/01-requirements-baseline.md) · [ABCD 范围分档](docs/02-abcd-scope.md) · [Skill 分层规范](docs/03-skill-taxonomy.md)
- [MVP 规格](docs/05-mvp-spec.md) · [总体架构](docs/06-architecture.md) · [待确认与环境事项](docs/04-open-questions.md)
- [原生桌面工作台说明](docs/13-desktop-app.md) · [本地 Web 预览说明](docs/11-web-workbench.md) · [EasyEDA Pro 一键桥接说明](docs/12-easyeda-bridge.md)
- [架构决策记录（`docs/decisions/`）](docs/decisions/0008-wave7.md) · [变更记录](CHANGELOG.md) · [贡献指南](CONTRIBUTING.md)

---

## 运行测试

```powershell
# 全量回归测试（Windows + SolidCraft CLI + Edge WebView2，共 103 项）
python -m unittest discover -s tests -t . -v
```

---

## 开源协议

基于 [MIT License](LICENSE) 开源。Copyright (c) 2026 DARKDECK-spring.
