# EasyEDA Pro → PCBA 3D Workbench 一键桥接（v0.3.0 首片）

- 日期：2026-12-23
- 状态：**工作台后端 + 扩展包已实现，桥接逻辑已通过真实数据/模拟 EDA 环境端到端验证；尚待在真实 EasyEDA 窗口中手动导入并实测**（本次桌面访问授权超时，未绕过）。
- 目标：在嘉立创EDA专业版 PCB 编辑器中一键把当前 PCB 发给本地工作台，生成 STEP / SC / STL 并自动保存，随后可在工作台查看、下载 STEP（可交给 SolidWorks 打开）。

## 1. 一键流程（扩展菜单）

安装扩展后，PCB 编辑器顶部菜单 `PCBA 3D 工作台`：

1. **`发送当前 PCB 并生成 STEP + SC…`**
   - 通过 `eda.dmt_Project.getCurrentProjectInfo()`、`eda.dmt_Pcb.getCurrentPcbInfo()`、`eda.pcb_Layer.getStackup()`、`eda.pcb_PrimitivePolyline/Line/Arc.getAll()`、`eda.pcb_PrimitiveComponent.getAll()` 只读采集当前 PCB（与 `easyeda_pro_collect.js` 相同字段）；
   - 调用 `eda.pcb_ManufactureData.getGerberFile('pcba3d_bridge_gerber')` 取得 Gerber zip（含 PTH 钻孔），转 base64；
   - 通过 `eda.sys_ClientUrl.request` POST 到 `http://127.0.0.1:8765/api/import`（需扩展开启**外部交互**权限）；
   - 轮询 `/api/job/<id>`；工作台后台线程调用 `normalize_raw` → `generate_project_from_snapshot`（首次）/ `rebuild_project_from_snapshot`（同一 PCB 再次发送）；
   - 完成后用 `eda.sys_FileSystem.saveFileToFileSystem` 尝试保存到 `文档\PCBA3D-Workbench\<project_id>\pcba.step`、`pcba.sc`、`pcba.stl`；若该目录直接写入不可用，则回退为逐个 `saveFile`“另存为”对话框；
   - 弹出摘要：项目、修订、总覆盖、已校验覆盖、状态分布、校验结果、工作台预览 URL、已保存路径。
2. **`检查本地工作台连接`**：GET `/api/health`，给出连接状态/操作提示。

扩展包：`extensions/easyeda-pcba3d/build/dist/pcba3d-workbench-bridge_v0.1.1.eext`（另有无版本号稳定副本 `pcba3d-workbench-bridge.eext`）。安装：EasyEDA 专业版 `高级 → 扩展管理器… → 导入`，已安装中启用并勾选外部交互。

## 2. 工作台后端（可写唯一入口）

新增 `src/pcba_workbench/bridge.py`：

- `JobManager`：单后台线程队列 + JSON 持久化（`workspace/jobs/<job_id>.json`）；每个导入原始数据和钻孔保存在 `workspace/inbox/<job_id>/`；服务重启时未完成的任务标为 error 并提示重新发送。
- `POST /api/import`：仅接受 `schema="pcba-workbench/easyeda-import/1"` 或省略 schema；用于本机 EDA 扩展（CORS 允许 `*.lceda.cn`、`*.easyeda.com`、localhost、`null` Electron 来源）。返回 `202 {"ok":true,"job":{...}}`。
- 任务项目名：`eda-<friendlyName>-<pcbName 前 36 字符>-<sha1(projectUuid/pcbUuid/pcbName) 前 6 位>`；同一来源/PCB 稳定，避免不同工程重名。若已存在基线则原地重建。
- `GET /api/jobs`（最近任务，默认 30）、`GET /api/job/<id>`。
- 由 `getGerberFile` zip 自动提取钻孔：优先名称含 `pth` 且不含 `via` 的 `.DRL` → `workspace/inbox/<job>/Drill_PTH_Through.DRL`；无钻孔时正常处理但安装孔为空并记录告警。
- CORS：仅对允许的 EDA/本机 Origin 回显 `Access-Control-Allow-Origin`；`OPTIONS` 预检 204；非允许 Origin 403。其余 GET 路由保持只读；写操作只有受控的 `/api/import`。
- Web UI 侧栏新增 `EasyEDA 导入` 任务条：运行中显示动画并 1.4 s 轮询；完成后显示总覆盖/已校验并自动刷新侧栏项目列表；点击可直接打开新项目。后台每 7 s 检查一次最新任务。

## 3. 验证（实测/模拟）

| 验证 | 结果 |
|---|---|
| `POST /api/import` 真实 PCB3 原始快照 + 真实 `pcb3-gerber.zip` | 成功；`has_drill=True`；任务 6.1 s 完成；生成 `eda-pcba3d-2027-test-20261223-pcb3-3637da`，总覆盖 60/62=96.77%、已校验 0%、缺失 2、`passed_with_warnings`；钻孔告警：321 孔中 4 个 ≥2.5 mm 作为安装孔（与之前 raw 路径一致） |
| 扩展 `dist/index.js` 语法检查 | Node `--check` 通过 |
| 扩展包 `.eext` | 10,945 字节 zip，包含 extension.json、dist/index.js、images/logo.png、README.md |
| 扩展逻辑端到端（`extensions/easyeda-pcba3d/test/mock_run.mjs`） | 用 Node 模拟最小 `eda` API，喂入真实 PCB3 原始快照与真实 Gerber zip，调用 `sendCurrentPcb()`：成功采集→POST→轮询→保存；同一项目被原地重建；保存文件 `pcba.sc` 468,869 B、`pcba.step` 922,219 B、`pcba.stl` 3,495,284 B，摘要弹窗内容正确 |
| 浏览器 UI 任务条 | 新项目/任务条正常显示“EasyEDA 导入 已完成 … 点击打开项目”；`/api/projects` 列表出现 3 个项目；无控制台错误（除已知 lazy image info） |
| 测试 | `tests/test_workbench_web.py` 扩充至 5 项（任务列表、非法导入 400、CORS 预检仅允许 EDA 来源等）；全量 **28 tests OK（18.47 s）** |

## 3.1 v0.1.1：真实 EasyEDA 首次点击报错的兼容修复（待用户复测）

真实 EDA 首次点击扩展菜单时弹窗：`工作台拒绝导入：{"success":false,"code":500,"message":"Internal Server Error"}`。该 JSON 形状来自 EasyEDA 自身的请求网关（不是本工作台的 `{"error": ...}` 响应）；当时工作台 job/inbox 没有新增记录，说明请求在到达本工作台前/由网关失败。v0.1.1 做了三项兼容修复（属于可能原因处理，尚未在真实 EDA 窗口复测）：

1. **去掉自定义 `Content-Type` 头**：`sys_ClientUrl.request(url,'POST',body)` 让字符串 body 走 `text/plain` 简单 CORS 请求，避免 `application/json` 触发预检 OPTIONS（EDA 网关可能不完善处理预检）；工作台 `do_POST` 不依赖 Content-Type，仍按 JSON 解析。
2. **自动探测主机**：先试文档示例使用的 `http://localhost:8765`，GET `/api/health` 不成功再试 `http://127.0.0.1:8765`；`检查本地工作台连接` 会显示两者的探测结果。
3. **大请求回退**：若带 Gerber/钻孔 zip 的 POST 被拒，自动用**不含钻孔**的 raw 快照重试一次；这样仍能生成模型，但可能缺少钻孔/安装孔，摘要中会明确提示。另可先按 `docs/13` 检查桌面工作台正在运行。
4. **诊断日志**：工作台桌面/`serve` 会把访问记录与导入 POST 的 origin/content-length/异常写到 `workspace/jobs/bridge-http.log`（GET/POST 状态行 + Import exception 堆栈）。

请重新导入 `pcba3d-workbench-bridge_v0.1.1.eext`（可先卸载旧 0.1.0），确认启用、外部交互，然后再点 `PCBA 3D 工作台 → 检查本地工作台连接`，再点发送。如果仍失败，请把 `workspace/jobs/bridge-http.log` 最后 20 行与弹窗文字发来：若日志里完全没有请求 → EDA 网关仍未发出；若有 POST 行/异常 → 可按日志定位工作台侧。

## 4. 没做/限制（重要，避免“全部功能已完成”的误解）

- **真实 EasyEDA 窗口内导入并点击菜单未验证**：CUA 对 lceda-pro 的访问授权请求超时，无法操作其界面；扩展目前只经过 Node mock + 真实工作台后端的端到端验证。用户首次需在 `高级 → 扩展管理器… → 导入` 选择 `.eext`、启用并勾选外部交互，若 API 细节与 4.1.100 有出入请把提示发我修。
- **SolidWorks 原生 `.sldasm/.sldprt` 未实现**：目前产物有真实 STEP 与 SolidCraft `.sc`；STEP 可直接被 SolidWorks 打开，但不是原生 SLD 装配。不能用改后缀伪装；需要后续接入 SOLIDWORKS 2024 API（Phase 2/3 后置项）才能自动另存原生产物。
- **不是“所有功能都做了”**：目前工作台仍缺编辑/拾取高亮/图层开关/测量剖切/版本历史/任务取消/鉴权/更多真实厂家模型与 U11/U23 数据；本次交付是“一键发送 PCB → 生成 STEP/SC/STL → 工作台预览”的纵向切片。
- 扩展采集仅支持当前单条圆角/普通矩形板框（工作台 `normalize_raw` 现有约束）；其他异形板框会报错并回传弹窗。Gerber 钻孔启发式（≥2.5 mm）同前。
- 真实模型仍为近似：此桥接不提升 `verified` 覆盖；U11/U23 缺失仍然存在。
- 自动保存到 `文档\PCBA3D-Workbench` 使用 BETA `saveFileToFileSystem`，在真实 EDA 中是否自动建目录未知；扩展已写失败回退到逐个 `saveFile` 对话框。

## 5. 手动验收步骤

1. 启动工作台：推荐运行原生桌面工作台 `Start-PCBA-Desktop.cmd` 或 `pcba-workbench desktop`（窗口内嵌 `127.0.0.1:8765` 桥接，无需浏览器）。只想无界面运行时也可用：
   ```powershell
   .\.venv\Scripts\pcba-workbench.exe serve --port 8765
   ```
2. EDA：`高级 → 扩展管理器… → 导入` → 选择 `extensions\easyeda-pcba3d\build\dist\pcba3d-workbench-bridge_v0.1.1.eext`；启用并勾选**外部交互**。
3. 打开一个 PCB 文档（建议先用隔离测试副本 `PCBA3D-2027-TEST-20261223` 的 PCB3，勿动原工程），点 `PCBA 3D 工作台 → 发送当前 PCB 并生成 STEP + SC…`。
4. 等弹窗摘要；到 `文档\PCBA3D-Workbench\<project_id>\` 或另存为对话框找 `pcba.step / pcba.sc / pcba.stl`；打开 `http://127.0.0.1:8765/` 查看新项目。
5. 若失败：检查 `serve` 终端、扩展外部交互权限、扩展管理器错误提示；工作台 `workspace/jobs/<id>.json` 与 `workspace/inbox/<id>/error.log` 有详细记录。

## 6. 关键文件

- `src/pcba_workbench/bridge.py`（JobManager / 导入校验 / 钻孔提取 / 后台生成）。
- `src/pcba_workbench/web.py`（新增 POST /api/import、GET /api/jobs、/api/job/<id>、CORS/OPTIONS；任务条数据）。
- `src/pcba_workbench/web_static/{index.html,app.css,app.js}`（EasyEDA 导入任务条与轮询）。
- `extensions/easyeda-pcba3d/`：`extension.json`、`src/index.js`、`dist/index.js`、`images/logo.png`、`build_eext.py`、`README.md`、`test/mock_run.mjs`、`build/dist/*.eext`。
- 真实导入测试证据：`workspace/spikes/easyeda_4_1_100/test_import_bridge.py`；结果项目 `workspace/projects/eda-pcba3d-2027-test-20261223-pcb3-3637da/`；任务 JSON `workspace/jobs/`。
- 相关文档：`docs/11-web-workbench.md`（只读预览首片）、`docs/10-real-pcb3-partial-generation.md`（当前模型覆盖/缺失/限制）。
