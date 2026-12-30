# Changelog

## 2026-12-30 — v1.2.0 Wave 9A 与 Wave 9B

### Wave 9B 桌面与本地 Web 界面

- `C` 切换 3D / 2D 干涉、孔安全环和板边悬挑高亮。点击「预检告警」进入「干涉与间隙」，可调整孔安全间隙、重算并按位号聚焦。包络预检与已发布报告分别显示。
- 板级生成设置支持 GLB，交付物支持快捷导出 GLB、生成离线 HTML 审查册。交付包和 `Ctrl+K` 同步增加入口。
- 新建及重建向导支持 Eagle / Fusion XML 板文件、默认板厚与样例预览。
- [新增测试](tests/test_wave9b_ui_clearance_exports.py) 覆盖便携检查和 Windows Edge WebView2 交互，含两种主题、五组视口尺寸、真实预检与导出。[桌面指南](docs/13-desktop-app.md) · [全量回归](docs/20-wave9b-unittest.txt)

### Wave 9A 后端与引擎

- 生成、重建和重新生成时写出干涉、安装孔间隙与板边悬挑预检。场景与 `clearance` 接口按当前保存的位姿计算。包络预警不改变校验结果或厂家精度状态。
- `export-glb` 将二进制 STL 转为 glTF 2.0，按三角面位置和法线赋予示意材质。`export-dossier` 汇总已发布修订的双覆盖率、预检、校验、差异、渲染和 BOM，可离线打印。
- B-01 增加 Eagle 6+ / Fusion Electronics XML 板文件的预览、生成与重建。只接受闭合矩形与四等半径圆角矩形，缺少板厚时提示核实。
- [新增用例](tests/test_wave9a_clearance_glb_eagle.py) 覆盖 15 项便携测试和 1 项 SolidCraft 端到端测试。[全量回归](docs/19-wave9a-unittest.txt)

## 2026-12-30 — v1.1.0 Wave 7 与 Wave 8

### Wave 8 桌面与本地 Web 界面

- 3D 视口加入随相机投影的毫米网格与 X/Y 轴、约 220 ms 的视角和聚焦过渡、器件悬浮提示。工具栏、ViewCube 和剖切条分别预留空间。
- 3D 与 2D 共享孤立查看、器件菜单、BOM 定位和双击聚焦。新增 `G`、`I`，更新 `Ctrl+K` 与快捷键表。
- 接入 Wave 7 四项能力。检查器与模型库支持参数化定制，新建与重建支持 KiCad，顶部批量任务关联批次进度，交付物支持可选 SolidWorks 导出。
- 修复嘉立创标准版缺省板厚在预览、生成和重建间的传递。批次包含超过 30 个子任务时，补查批次内的完成状态。
- 新增[离线资源、JS、几何动画和 WebView2 集成测试](tests/test_wave8_ui_integration.py)。[操作说明](docs/13-desktop-app.md) · [全量回归](docs/18-wave8-unittest.txt)

### Wave 7 核心、CLI 与本机 HTTP API

- B-09 新增五种参数化定制件及来源、显式确认、封闭体和名义包络校验，沿用项目与工作区绑定。
- B-01 新增 KiCad 6–8 原生文件解析、预览、生成与重建，支持矩形和四圆角板框、安装孔及顶底层实例。
- B-10 新增可查询的持久化串行批次，失败项目不阻止后续项目。
- B-11 新增可选 SolidWorks COM 导出、OLE2 文件头检查和项目下载。只完成模拟契约测试，实机复核待完成。见 [ADR-0008](docs/decisions/0008-wave7.md)。

## 2026-12-30 — v1.0.0 Wave 4–5 成熟 CAD 桌面 UI、3D/2D 专业视口与视觉终验

- **成熟 CAD 4 区可停靠桌面界面**（纯原生 HTML5/CSS3/ES Modules，零 CDN/零框架）：实现 Precision CAD Dark / Engineering Studio Light 双主题、可拖拽 4 区停靠与状态持久化、顶部紧凑命令栏、左侧项目浏览器/装配图层树/实时任务条、右侧上下文属性检查器（含临时手动摆放编辑器、厂家 STEP 绑定与 `≤0.1 mm` 校验、生成配置与耗时瀑布条）、底部 BOM/报告与校验/模型库与缓存/控制台与环境探测抽屉、`Ctrl+K` 命令面板及新建/原地重建/导出交付包引导向导。
- **硬件加速 WebGL 3D CAD 视口升级**：新增交互式右上角 **3D ViewCube**、实体/透视(X-Ray)/线框三种着色模式、正交/透视投影切换、60fps **GLSL 实时 XYZ 截面剖切滑块**（含剖面高亮边）、3D 拾取与状态包围盒/缺失红框、双器件 3D 测距、聚焦选中器件（`F`）及视图快捷键（`1-6/F/M/X`）。
- **交互式 2D PCB 摆放视口与可视化差异升级**：2D 视口支持毫米网格、板面筛选、平移缩放、**拖拽临时移动覆盖**（虚线原位轮廓 + 琥珀位移箭头）、`+90°` 旋转微调与两点测距；版本差异页新增 **PCB 变更平面图** 直观展示新增/删除/移动/孔位变更。
- **实机视觉巡检与修复**：在 1440×900 暗/亮双主题下逐屏实机截图巡检（0 控制台错误、0 失败请求），修复命令面板搜索栏对齐、剖切条位置与单行排版、ViewCube 右上角锚定、BOM/检查器浮点噪点（`-90°`）、差异表不合理换行、检查器长说明排版及浅色主题图标对比度。
- 版本号升至 `1.0.0`，保留 `workspace/projects/pcb3-real` 等真实项目未改，全量单元测试 + JS 语法校验 + 强制 WebView2 与 Tkinter 双后端冒烟全部通过。

## 2026-12-30 — v0.7.0 Wave 3 本地交互 API 与桌面壳

- 五类后台任务共用串行队列，持久化阶段进度。保留 EasyEDA 导入契约，新增本机同源令牌和只读开关。
- 增加含缺失器件的场景、位姿、修订、预览、导出、STEP 管理、设置与诊断接口。模型成功更新后清除旧剖切预览。
- 桌面模式优先使用可选的 pywebview 与 Edge WebView2，保留 Tkinter。见 [ADR-0007](docs/decisions/0007-wave3.md)。

## 2026-12-30 — v0.6.0 Wave 2 模型库与离线导入

- 支持厂家 STEP 工作区匹配及项目实例绑定。保存 SolidCraft 测量、文件指纹和用户确认的包络证据，重建报告列出模型和状态变化。
- 增加模型检查、删除和引用保护清理。参数化知识库升至 1.4.0，扩充片式尺寸和七类封装，所有自动近似保持未校验。
- 交换包可直接读 ZIP、预览和映射列。新增标准版离线导入，客户端与真实厂家件仍待实测。新增 CLI 和测试见 README、ADR-0006。

## 2026-12-30 — v0.5.0 Wave 1 核心引擎

- 增加工作区设置、只读工具探测与 SolidCraft 契约自检。专业版、标准版、SOLIDWORKS 探测均不启动应用。
- 生成和重建支持实例图层、仅板或无板、二维丝印 JSON、可重放参数脚本、导出质量、3MF/OBJ、五张快照和第一角三视图拼版。核心仍仅依赖 Python 3.11 标准库。
- 增加同修订重新生成、临时位姿、成功重建后丢弃覆盖及报告、修订列表和历史设计对比。稳定名称保留到隐藏实例。修正相邻未移动孔误匹配。
- Web 去除不可达代码，回归夹具使用临时目录。新接口与限制见 README 及 ADR-0005。

本项目的工作台产物、需求基线与 Skill 规则均在此记录变更。格式按可读的日期 + 版本记录；具体发布后再采用语义化版本标签。

## 2026-12-23 — EasyEDA 扩展 v0.1.1（首次真实点击 500 兼容修复）

- 用户真实 EDA 首次点击扩展菜单弹窗：`工作台拒绝导入：{"success":false,"code":500,"message":"Internal Server Error"}`。该 JSON 来自 EDA 网关（非本工作台响应），当时无新 job/inbox；未能直接获取 EDA 侧详情。
- 扩展 v0.1.1 兼容修复：去掉自定义 Content-Type 头改用 text/plain 简单 CORS POST（避免预检）；自动探测 `http://localhost:8765` → `http://127.0.0.1:8765`；带钻孔 zip POST 失败时自动重试 raw-only（摘要提示可能缺安装孔）；`检查连接` 展示探测结果。
- 工作台新增 `workspace/jobs/bridge-http.log` 访问/导入异常日志（`web.py`、`desktop.py`）；POST /api/import 记录 origin/content-length/UA/异常堆栈，便于用户复测定位。
- 重新打包 `pcba3d-workbench-bridge_v0.1.1.eext`（12,024 B），同步 `交付物/02-EasyEDA扩展`、README、docs/12 排查说明；旧 v0.1.0 包已移除。
- 仍待用户重新导入 v0.1.1 并复测；如仍失败，请发 `workspace/jobs/bridge-http.log` 末尾与弹窗文本。工作台当前桌面进程已用带日志的新代码重启。

## 2026-12-23 — 桌面项目侧栏：右键重命名

- 用户要求项目列表支持右键重命名：`desktop.py` 为项目 Listbox 绑定 `<Button-3>`/`<Button-2>` 原生右键菜单（`重命名项目…`、`打开项目目录`）及选中后 F2；菜单弹出前自动选中/打开所点项目。
- `web.rename_project(workspace, project_id, new_name)`：只改显示名称，校验非空/≤80 字符/无控制字符；原子写入 `project.json.name` 与 `baseline.json.project_name`；**保持内部 project_id、文件夹、修订/历史/链接及 EasyEDA 桥接确定性 ID 不变**，后续重建通过 `project_meta['name']` 保留新名称。
- 全量 **29 tests OK（15.05 s）**（新增 `test_rename_project_changes_display_name_only`：正常重命名、ID/目录/修订不变、非法名称拒绝）；桌面控件 smoke 增加右键绑定检查与重命名回调演练（用同名回写，不改真实项目显示名）；105 md 链接无断链。
- 桌面窗口已用新代码重新启动。说明：重命名不会改 `workspace/projects` 下文件夹名/项目 ID（为了保护链接、历史与 EDA 重建映射）；若需要改物理文件夹，另行导出/新建项目更安全。

## 2026-12-23 — 文件整理与分类（交付物/目录导航）

- 清理 `E:\AI` 下 20 个 `pip-*` 临时目录（其中多数空，少数仅含 pip 元数据/解包碎片，共约 20 KB）；`E:\AI` 现在只保留 `PCBA 3D Workbench` 文件夹。
- 清理工作台内部临时内容：`workspace\tmp\`、`workspace\test_runs\`（mock 运行保存的 4.66 MB 副本）、3 个 `__pycache__`；测试/运行时会自动重建。
- 新增用户成品快照目录 `交付物\`：`01-桌面软件\`（相对路径启动器 + 使用说明）、`02-EasyEDA扩展\`（.eext + 安装说明）、`03-真实PCB3模型\`（当前 v2 的 pcba.step/model.sc/pcba.stl/三视图/iso/覆盖率/校验/缺失报告 + README）、`04-文档与报告\`（10–13 文档快照）。均标注为快照副本，权威源仍在原目录。
- 新增根目录 `00-目录导航.md`、`workspace\README.md`、`docs\README.md`，按“直接使用/源码/测试/知识库/扩展/技术文档/运行时数据与证据”分类并说明保留策略；README 顶部增加整理入口。
- 未移动 `.venv`、`src`、`workspace`、`docs`、`extensions` 等权威目录，保证可编辑安装、启动器、测试与文档链接不破坏；整理后全量 **28 tests OK（18.39 s）**，文档链接检查通过。

## 2026-12-23 — 原生桌面工作台（v0.4.0，主入口）

- 用户反馈“工作台不要用网页，要有软件界面那种”：新增 `src/pcba_workbench/desktop.py`（Tkinter，Tk 8.6，纯标准库），`pcba-workbench desktop [--port 8765]` 与双击启动器 `Start-PCBA-Desktop.cmd`（pythonw 无控制台）。主入口改为原生窗口；`serve`/Web 预览降为可选。
- 窗口：深色项目侧栏（名称/总覆盖/缺失数）、KPI 卡、状态提醒、EasyEDA 导入任务条（内嵌 JobManager 轮询、完成后自动切到新项目）、模型预览标签（等轴测/三视图/俯/主/左/底视渲染图按窗口缩放 + “用系统看图器打开” + 模型信息/缺失/差异）、逐实例 Treeview（实时筛选/状态着色）、报告原文查看、文件与导出页（文件清单、打开目录/STEP、复制 STEP 路径）、底部桥接状态栏。无浏览器/无外部依赖。
- 桌面窗口内嵌 EasyEDA 桥接 HTTP（默认 `127.0.0.1:8765`，同一 `/api/import` + `JobManager`），EasyEDA 扩展无需修改；只需启动桌面软件，不必打开网页。
- 版本 0.4.0；`docs/13-desktop-app.md` 新增；README 更新主入口与文档索引。
- 验证：compileall 通过；`PCBA_WORKBENCH_DESKTOP_SMOKE=1 pcba-workbench desktop` 成功输出 `{"projects":3,"selected":"eda-...-3637da","tabs":4}` 并退出 0；`workspace/spikes/desktop_smoke.py` 隐藏窗口控件级验证通过（3 项目、4 标签页、KPI 96.77/0/2、62 实例、筛选 missing=2、报告读取、渲染三视图切换、切 pcb3-real/phase1-demo 均正常）。
- 说明：桌面模型预览是静态渲染图，不是 Tk 内嵌交互 3D（交互 WebGL 仍在可选 Web 页）；真实可见窗口外观未通过 CUA 截图自动化（授权此前超时）；新 EDA 项目仅有 iso/top/bottom 渲染图；SolidWorks 原生 SLD 等未完成项同 docs/12。

## 2026-12-23 — EasyEDA Pro 一键桥接首片（v0.3.0）

- 新增 `src/pcba_workbench/bridge.py`：`JobManager` 单后台线程队列 + `workspace/jobs`/`inbox` 持久化；`POST /api/import`（schema `pcba-workbench/easyeda-import/1`，从 Gerber zip 提取 `Drill_PTH_Through.DRL`，normalize → generate/rebuild 自动选择）与 `GET /api/jobs`、`GET /api/job/<id>`。项目 ID 稳定派生 `eda-<friendly>-<pcb>-<hash6>`。
- `web.py` 增加 CORS/OPTIONS（仅 `*.lceda.cn`、`*.easyeda.com`、localhost、`null`），`POST /api/import` 校验/队列；Web UI 侧栏新增 `EasyEDA 导入` 任务条（运行中轮询、完成后刷新项目列表并可点击打开）。修复 `_read_text` 被误删的读取逻辑（报告路由回归通过）。
- 新增 EasyEDA Pro 扩展包 `extensions/easyeda-pcba3d/`：`extension.json`（pcb headerMenus）、`src/index.js`（IIFE，`edaEsbuildExportName`）、logo、`build_eext.py`、README 与 mock 测试。菜单 **PCBA 3D 工作台 → 发送当前 PCB 并生成 STEP + SC…**：`sys_ClientUrl` 采集并 POST → 轮询任务 → `saveFileToFileSystem` 保存 `pcba.step/pcba.sc/pcba.stl` 到 `文档\PCBA3D-Workbench\<project>\`（失败回退 `saveFile` 另存为）→ 摘要弹窗；另有“检查本地工作台连接”。
- 扩展包：`extensions/easyeda-pcba3d/build/dist/pcba3d-workbench-bridge_v0.1.0.eext`（约 10.9 KB，含 extension.json/dist/index.js/logo/README）。
- 实测：真实 PCB3 raw + 真实 `pcb3-gerber.zip` POST `/api/import` 成功，6.1 s 完成，生成 `eda-pcba3d-2027-test-20261223-pcb3-3637da`（60/62=96.77%、已校验 0%、缺失 2、passed_with_warnings）；Node `--check` 通过；Node 模拟 EDA API 的 `mock_run.mjs` 使用真实数据走通采集→POST→轮询→保存，重建同一项目并保存 `.sc` 468,869 B / `.step` 922,219 B / `.stl` 3,495,284 B。
- 测试：`test_workbench_web.py` 扩为 5 项（jobs 列表、非法导入 400、CORS 预检仅允许 EDA 来源等）；全量 **28 tests OK（18.47 s）**。新增 `docs/12-easyeda-bridge.md`，更新 README、docs/11、版本 0.3.0。
- **未完成/未实测**：真实 EDA 窗口内导入 .eext 并点击菜单未验证（CUA 对 lceda-pro 访问授权超时，未绕过；需要用户手动导入后反馈）；**SolidWorks 原生 `.sldasm/.sldprt` 未做**，STEP 可直接用 SW 打开但不是原生 SLD；其余工作台高级功能/厂家 verified 模型仍未做。

## 2026-12-23 — 本地只读 Web 工作台首片（v0.2.0）

- 新增 `src/pcba_workbench/web.py`：纯标准库 `ThreadingHTTPServer` 只读服务；`GET /`、`/static/*`、`/api/health`、`/api/projects`、`/api/project/<id>`、`/api/project/<id>/report/<name>`（固定四个 Markdown）、`/media/<id>/<path>`（限制根目录/后缀/项目内解析，reports 只开放 `.md`）。无任何写接口。
- 新增 `web_static/index.html`、`app.css`、`app.js`：深色侧栏项目切换、状态提醒、4 KPI 卡、交互式 3D 查看器（原生 WebGL 解析二进制 STL，69,904 三角面；左键旋转/滚轮缩放/右键或 Shift 平移/双击复位；等轴测/俯/主/左/底五视图按钮）、模型信息/缺失实例/最新差异卡、渲染图画廊、逐实例搜索筛选表、报告 Markdown 只读渲染（长报告前 320 行截取 + 原始 Markdown 链接），`.sc/STEP/STL` 下载；所有数据经转义，无 CDN/外部网络依赖。
- CLI 新增 `serve [--host 127.0.0.1] [--port 8765] [--open]`；包版本 `0.2.0`，CLI 描述更新。
- 新增 `tests/test_workbench_web.py`（3 项：真实项目摘要/结构、HTTP API/静态/首页、媒体/报告路由及白名单越权 404）；全量 **26 tests OK（15.03 s）**。
- 实际用 Chromium 在 1280×800 验证：`pcb3-real` 首屏正常、STL 3.33 MB/69,904 三角面加载成功、俯视按钮生效；切换 `phase1-demo` 正常且重新加载模型；“逐实例”62 行表格与“报告”coverage.md 渲染正常；控制台无错误。测试期间本地预览服务运行在 `http://127.0.0.1:8765/`。
- 新增 `docs/11-web-workbench.md`；更新 README 状态、启动方式、文档索引与测试计数。当前 UI 为只读预览（无编辑/重建/高亮拾取/鉴权），是后续工作台交互的壳层基础。

## 2026-12-23 — 优化与完善（知识库 v1.3.0、真实板原地重建）

- 知识库 v1.3.0 用 EDA 导出 STEP 的真实库模型校准参数化族：排针端余量 0.5 mm、宽 2.50 mm、F/L 扁针 1.6×0.4、M 方针 0.64×0.64；XH 端余量 2.5 mm、宽 5.71 mm；新增 `slide_switch`（U4，按 EDA STEP 真实包络 12.7×6.7×17.5 mm 建 Housing/Actuator/3 引脚共 5 体）。
- 排针引脚由圆柱改方盒体（更贴近真实扁针/方针），同时将整板 STL 从 43.5 MB 降到 **3.50 MB（约 −92%）**；总耗时 14.74 s→7.35 s；STEP 922 KB、`.sc` 469 KB。
- 新增 `pipeline.rebuild_project_from_snapshot` 与 CLI `rebuild-snapshot --project --snapshot --source-dir`；真实 `pcb3-real` 已原地重建（同一 `mp_be0bd2478753`、同一路径；旧版在 history；设计快照未变，diff 0 变化/62 未变化）。
- 真实 PCB3 当前：总覆盖 **60/62=96.77%**（60 个 `approx_unverified`）；已校验覆盖 0%；缺失 **2（U11 核心板、U23 JY61P）**；校验 `passed_with_warnings`（68 通过/0 失败/2 警告+1 未评估，共 71 项）；237 个封闭体。仍是不完整、未与厂家数据核对的近似模型。
- 新增/更新 `slide_switch`、排针/ XH 测试；全量 **23 tests OK（15.39 秒）**。更新 docs/09、docs/10、README、知识库 README、skills、参数化覆盖预览；`docs/10` 记录 EDA STEP 真实尺寸线索及落地情况。
- v1 产物仍保留在 `workspace/projects/pcb3-real/history/20261223T103437-5460a733-6b7c/`。

## 2026-12-23 — 真实 PCB3 部分装配生成（Phase 2 继续）

- 知识库 v1.2.0 新增 `pin_header`（HDR-TH 单排 1×N，按针数/间距/塑高；含向下伸出 3 mm 的圆柱引脚）、`xh_connector`（XH 类直插）、`xt30`（XT30 名义块）近似族；参数化覆盖真实 PCB3 提升至 **59/62=95.16%**，仍缺 U4 拨动开关、U11 STM32F407 核心板、U23 JY61P。
- 新增 `pipeline.generate_project_from_snapshot` 与 CLI `generate-snapshot --project --snapshot --source-dir`，可从规范化 DesignSnapshot（如 EDA 输出）生成项目。
- 真实 `workspace/projects/pcb3-real/` 已生成（14.74 s）：80×80 R4 圆角板、4×Ø3.1 孔、59 个近似器件（含 12 个排针/3 个 XH/1 个 XT30 等）；总覆盖 59/62、已校验覆盖 0%；校验 `passed_with_warnings`，67 通过/0 失败/3 警告或未评估；模型/STEP/STL/三视角渲染/覆盖率/校验/缺失清单齐全。`.sc` 约 402 KB、STEP 约 657 KB、STL 约 43.5 MB。
- **限制**：缺失的 U4/U11/U23 没有几何（底层核心板 U11 缺失），59 个模型全部未与厂家数据核对（0% verified）；该真实板模型只能作为结构近似草稿/演示，不能当作完整 PCBA 装配干涉检查依据。STL 43.5 MB 偏大，后续需优化网格/质量选项。
- `tests/test_model_families.py` 增加排针/XH/XT30 测试；全量 **22 tests OK（19.48 秒）**。docs/09、README、CHANGELOG、参数化覆盖预览同步更新。

## 2026-12-23 — Phase 2 首片：专业版适配器、圆角板框、更多参数化族

- 新增 `src/pcba_workbench/adapters/easyeda_pro.py` 与 `easyeda_pro_collect.js`：专业版 API 采集/规范化首片。`normalize_raw` 处理 mil→mm、板框、叠层、器件实例、安装孔启发式（≥2.5 mm 钻孔）、身份缺口告警；校准真实 PCB3 的坐标约定：`R,0,0,80,80` 物理板框占 x∈[0,80]、y∈[−80,0] mm，中心 (40,−40) mm，居中后安装孔在 (±36,±36) mm，CN1 为 (−25.649,+31.872) mm。
- CLI 新增 `collect-eda --raw-file ... --drill-file ... --output-dir ...`（已验证）与 `--session ...` 入口；由 Python 直接启动的 headless 自动编排在真实 EDA 4.1.100 上仍不稳定，改为需要已准备的专用会话/原始采集文件，避免拿用户编辑会话试错。
- 真实 PCB3 规范化设计快照：`workspace/test_inputs/2027-backup/pcb3-eda-collected/design.json`（80×80 圆角 R4、厚 1.600048 mm、4×Ø3.1 孔、62 实例 = 61 顶 + 1 底、4 条告警）。随后验证过程中用户 EDA 窗口已不在运行会话列表中；未自动重开原工程，原工程与备份不受影响。
- `Board` 增加 `corner_radius_mm`；`geometry.build_board_script` 对圆角矩形使用 `sketch.rectangle.rounded` + 负向 `solid.extrude`，体积公式扣除四角缺失面积；实测圆角板 80×80×1.6 R4 体积 10169.72 mm³ 与解析值一致（`workspace/spikes/solidcraft_0_44_1/rounded_board_probe.*`）。
- 知识库升级 v1.1.0：新增 LED 片式、SOIC/SOP、SOT-223/SOT-23、SMA/SMB/SMC、贴片电感、SMD 电解电容（圆柱）参数化近似族。真实 PCB3 覆盖预览从 27/62 提升到 **43/62（69.35%）**，仍缺 19 个（排针 12、XH 7P 2、XT30 1、4P 连接器 1、拨动开关 1、核心板模块 1、JY61P 1），未达 95%，未把 PCB3 送入生成/发布。
- 新增 `tests/test_easyeda_adapter.py`、`tests/test_model_families.py`、圆角板用例；`parse_excellon` 增加可选 `ignore_slots`。全量 **20 tests OK**（约 43–50 秒）。
- 更新 `docs/09-real-board-test-kit.md`、`pcb3-exports/README.md`、`README.md`；所有生成模型仍为 `approx_unverified`，尚无厂家模型 `verified` 路径。

## 2026-12-23 — 真实工程备份、隔离测试副本与 PCB3 数据采集

- 在运行中的专业版 4.1.100 会话只读调用 `sys_FileManager.getProjectFile(..., 'epro2')`，导出本地隔离备份（原工程未修改，私有备份不进入公开仓库）。
- 已验证归档 CRC/项目清单及多板结构。
- 将备份作为 **New Project** 导入为本地隔离测试副本（UUID 已脱敏），未覆盖原工程；headless 测试会话已关闭。
- 从测试副本只读采集真实 **PCB3** 数据：62 个器件（61 顶 / 1 底，U11 底层模块旋转 270°）、18 种封装、329 焊盘/109 过孔；板框为 80×80 mm 圆角矩形（R4 mm），叠层总厚 62.994 mil≈1.600048 mm；4 个 Ø3.1 mm 孔；62 个实例均有 3D 模型元数据名称；H2/H3/U23 有身份字段缺口。详见 `docs/09-real-board-test-kit.md` 与 `workspace/test_inputs/2027-backup/pcb3-exports/README.md`。
- 已保存测试副本导出物：`pcb3-api-snapshot.json`、`pcb3-pnp.csv`、`pcb3-bom.csv/.xlsx`、`pcb3-gerber.zip`（解包检查，真实板框含 G02 圆弧）、`pcb3-eda-export.step`（17,822,512 字节）。证据与调用记录在 `workspace/spikes/easyeda_4_1_100/`。
- 发现：真实 BOM 为 39 组、位号集合逗号分隔；PnP 坐标未居中、API 为 mil；Phase 1 通用包解析器（直线矩形）和 3 类参数化族尚不能覆盖 PCB3。未修改 `src/` Phase 1 代码，下一步实现 Phase 2 真实专业版适配与器件族/圆角板框。

## 2026-12-23 — Phase 1 核心竖切完成（CLI）

- 新增 `pyproject.toml`、`src/pcba_workbench/`：domain（JSON 数据类）、exchange-package/SolidCraft 适配器、参数化模型库与缓存、geometry、validation、reports、diffing、pipeline、CLI。Phase 1 核心零第三方运行时依赖（Python 3.11 标准库）；`openpyxl 3.1.5` 仅用于可选 xlsx BOM 读取；本地 `.venv` 可编辑安装。
- CLI：`pcba-workbench generate|rebuild|show|version`；支持 `--workspace/--solidcraft/--knowledge`。
- 新增知识 `knowledge/parametric_families.json` v1.0.0（0402/0603/0805 片式、QFN 默认高度、USB-C 通用近似）；所有生成件 `approx_unverified`，无任何 verified 生成路径。
- 新增演示样例 `evals/cases/phase1-demo/input_v1`、`input_v2`（合成通用交换包）与 12 个自动化测试（真实调用 SolidCraft 0.44.1）。最新一轮测试全过（约 14.5 s）。
- 实测 `workspace/projects/phase1-demo/`：
  - v1 生成：总覆盖 100%（5/5，全部 approx）、已校验覆盖 0%；overall=passed_with_warnings（14 通过 / 0 失败 / 2 警告或未评估）；约 4.88 s；缓存命中 1、新建 4；13 个封闭体，STEP 重读一致。
  - v2 原地重建：同项目/同 `model/model.sc` 路径；约 4.33 s；缓存 5/5 命中；差异=新增 R2、删除 C2、移动并旋转 R1、板厚 1.6→1.8、孔移动 6 mm、3 个实例未变；U1/C1/J1 对象名保持；旧版本在 history 备份；outputs/reports 更新。
- 新增能力卡：2 个 Adapter Card、6 个 L1 Skill Card、3 个 L2 Skill Card、2 个 L3 Workflow Card（均 experimental，指向真实实现与测试）。
- 新增 `docs/08-phase-1-report.md`、`docs/decisions/0004-phase-1-core-slice.md`；更新 README、AGENTS、架构 v0.3、各目录 README、CHANGELOG。
- 已知限制/下一步：仍只有通用包子集 + 参数化近似；未接入嘉立创EDA专业版/标准版、真实厂家 STEP/PDF/联网、UI、图层/特征树交互、SLD；已校验覆盖 0% 必须如实展示。下一步 Phase 2。

## 2026-12-23 — Phase 0 技术验证完成

- **SolidCraft 0.44.1 实测通过**：生成/保存 `.sc`、STEP、STL、PNG；板框+Ø3.1 孔体积/包围盒正确；`file.insert_step` + `name` + `matrix` 完成多器件装配；旋转符号与底层 Rx(180) 放置经非对称夹具验证；同一路径覆盖重建保留稳定组件名；300 个 0805 简单体装配+保存+STEP/STL 约 1.1 s。证据在 `workspace/spikes/solidcraft_0_44_1/`。
- **嘉立创EDA专业版 4.1.100 实测**：headless 会话 + `invoke` 可用；读取器件/板框（layer 11 polyline）/叠层（mil，×0.0254→mm）；导出 PnP/BOM/STEP 文件并解析 PnP+BOM/STEP 与 SolidCraft 读回；IPC-2581C 返回 2 字节不作为依赖；独立脚本写文件权限受限，改用 invoke 返回字节。测试工程 `PCBA3D-WB-Phase0-Spike-1798001455379` 未删除成功，已在报告与 README 提醒用户手动清理。证据在 `workspace/spikes/easyeda_4_1_100/`。
- **通用交换包最小链通过**：无依赖解析器读取 100×100 Gerber 板框 + Excellon 4×Ø3.1 孔 + BOM/坐标，正确归一化 5 个实例并排除 TP/DNP；同解析器可读 EasyEDA 导出的 PnP/BOM。证据在 `workspace/spikes/exchange_package/`。
- 新增 `docs/07-phase-0-report.md`、`docs/decisions/0003-phase-0-results.md`；同步更新 `README.md`、`AGENTS.md`、`docs/06-architecture.md`、`docs/04-open-questions.md`。
- 创建项目本地 `.venv`（Python 3.11）并安装 openpyxl 3.1.5；尝试 gerbonara 1.5.0 时 pip 依赖解析长时间无响应，已终止并卸载，未把其作为已验证依赖。
- 下一步：进入 Phase 1 核心竖切（领域模型、通用包输入、参数化取模/近似、SolidCraft 构建、报告）。

## 2026-12-23 — 需求基线 v0.3、MVP 规格与总体架构 v0.1

- 读取本机已安装版本并写入基线：SolidCraft 0.44.1（`E:\SolidCraft`）、嘉立创EDA专业版 4.1.100（`D:\WORK\Electric\嘉立创专业版\lceda-pro`）、SOLIDWORKS 2024 SP0.1（`D:\SW24\SOLIDWORKS`）；嘉立创EDA标准版未检测到，需求保留并待样例/安装验证。
- 用户确认：首期先交付 SolidCraft 原生 `.sc` + STEP 等，SolidWorks `.sldprt/.sldasm` 后置到核心闭环之后；SLD 从 A-12 移至 B-11。
- 新增版本适配要求：以用户安装版本为准，外部软件更新后工作台能检测、自检并对应更新；不写死单一版本。
- 通用交换包被接受：Gerber RS-274X + Excellon + BOM CSV/XLSX + 坐标 CSV。
- 工作台按授权决定覆盖率分母；朝向单独设为旋转误差 ≤ 0.5°；计时/报告等默认口径写入 ADR-0002。
- 新增 `docs/05-mvp-spec.md`（MVP 功能、交互、验收故事与指标）和 `docs/06-architecture.md`（模块、领域模型、坐标、适配器、缓存、SolidCraft 装配、原地重建、版本适配、Phase 0）。
- 新增 `docs/decisions/0002-environment-versions-and-mvp-decisions.md`；重构 `docs/04-open-questions.md` 为 v0.3（无阻塞用户决策，列环境/样例依赖）。
- 同步更新 `README.md`、`AGENTS.md`、`docs/01-requirements-baseline.md`、`docs/02-abcd-scope.md` 至 v0.3；修正 README 中“22 分钟”笔误为“20 分钟”。

尚未开始任何实现代码；下一步为架构 Phase 0 技术验证。

## 2026-12-23 — 需求基线 v0.2（第二轮确认）

- 用户确认 ABCD 分档与首版范围；`README.md`、`docs/01-requirements-baseline.md`、`docs/02-abcd-scope.md` 同步更新。
- SLD 明确为 SolidWorks 原生 `.sldprt/.sldasm`；记录“不得用改后缀的 STEP/网格冒充”的交付底线，具体 SolidWorks 版本/自动化路径列入待确认。
- 首版输入增加嘉立创EDA标准版；首版输入 = 嘉立创EDA专业版 + 标准版 + 通用交换包（Gerber/钻孔 + BOM + 坐标）；其余原生 EDA 适配器仍按之前确认放在 B 档。
- 覆盖率口径确认：按器件实例数统计，同时报告“总覆盖（含自动近似）”与“已校验覆盖”，95% 门槛按总覆盖；关键尺寸误差按已确认清单，自动近似件单独列出、不作为 0.1 mm 门槛的通过依据。
- 丝印确认：默认不建实体，勾选时按二维外观/标记叠加，不参与结构校验；同步修正 `AGENTS.md` 与分级文档表述。
- 人工调整口径确认：允许在工作台内手动移动/旋转个别器件，但重建时不保留，全部以最新 PCB 为准并报告被丢弃的手动覆盖；同步更新 `AGENTS.md`、需求基线及 `rebuild-pcba` 流程步骤。
- 新增决策记录 `docs/decisions/0001-scope-and-deliverable-confirmations.md`；待确认问题重构为 v0.2。

## 2026-12-23 — 需求基线 v0.1

- 创建 `PCBA 3D Workbench` 项目目录及 `docs/`、`adapters/`、`skills/`、`workflows/`、`knowledge/`、`evals/` 等骨架。
- 归档用户已确认的产品定位、几何范围、模型来源、输入输出、原地重建、性能与开放性要求：`docs/01-requirements-baseline.md`。
- 提出并记录 ABCD 实施优先级分档建议稿：`docs/02-abcd-scope.md`（待用户确认）。
- 建立在实践之前的分层规则：L0 Adapter / L1 Atomic Skill / L2 Composite Skill / L3 Workflow，并补充卡片模板与治理约定：`docs/03-skill-taxonomy.md`。
- 汇总待确认问题：`docs/04-open-questions.md`。

尚未开始任何实现代码。
