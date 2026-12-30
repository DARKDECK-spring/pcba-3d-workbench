# PCBA 3D Workbench 桥接（嘉立创EDA专业版扩展）

在 PCB 编辑器顶部菜单 `PCBA 3D 工作台 → 发送当前 PCB 并生成 STEP + SC…`，即可：

1. 只读采集当前 PCB 快照（器件、板框、叠层、焊盘/过孔计数）；
2. 用 EDA `getGerberFile` 生成 Gerber/钻孔 zip，并随快照 POST 到本地工作台 `http://127.0.0.1:8765/api/import`；
3. 工作台在后台规范化快照并执行生成/原地重建（首次生成，之后同一 PCB 自动重建）；
4. 扩展轮询任务完成后，把 `pcba.step`、`pcba.sc`、`pcba.stl` 保存到 `文档\PCBA3D-Workbench\<project_id>\`（若该目录写入不可用，则回退为逐个“另存为”对话框）；
5. 弹出摘要：项目 ID、覆盖率、校验结果、缺失数量和工作台预览链接。

## 安装

1. 启动桌面工作台（推荐：双击项目根目录的 `Start-PCBA-Desktop.cmd`；或终端，在 `E:\AI\PCBA 3D Workbench` 下）：
   ```powershell
   .\.venv\Scripts\pcba-workbench.exe desktop
   ```
   桌面窗口已内嵌本地桥接 `http://127.0.0.1:8765`；无需打开浏览器。若要用无界面桥接，也仍可用 `serve --port 8765`。
2. 在嘉立创EDA专业版 4.1.100：顶部菜单 `高级 → 扩展管理器… → 导入`，选择本目录的
   `build/dist/pcba3d-workbench-bridge_v0.1.1.eext`。
3. 在扩展管理器“已安装”里确认启用该扩展，并勾选**外部交互**权限（需要访问本机 `127.0.0.1:8765` 与保存文件）。
4. 打开任意 PCB 文档，顶部应出现“PCBA 3D 工作台”菜单：
   - `发送当前 PCB 并生成 STEP + SC…`：完整一键流程；
   - `检查本地工作台连接`：只检查 `/api/health`。

## 输出与限制

- `.sc` 是 SolidCraft 原生模型；`.step` 是工作台生成的 STEP（SolidWorks 等可直接打开）；`.stl` 可用于预览。
- **SolidWorks 原生 `.sldasm / .sldprt` 尚未接入**：当前 SW 只能通过 STEP 中间格式打开；不能把 STEP 冒充原生 SW 文件。后续可用 SOLIDWORKS API 打开 STEP 并另存原生装配。
- 模型由当前工作台的参数化/近似规则生成：可能含 `approx_unverified` 和缺失实例；扩展弹出的摘要与工作台页面都会给出覆盖率/缺失/警告。
- 扩展只读取当前已打开 PCB，不修改 EDA 工程；发送到本地工作台会在 `workspace/inbox/<job>`、`workspace/jobs`、`workspace/projects/eda-…-<hash>` 中保存输入/任务/生成结果。
- 连接失败时：确认 `serve --port 8765` 正在运行、菜单确认扩展外部交互权限已启用；后端 CORS 允许 `*.lceda.cn`、`*.easyeda.com`、localhost 与 Electron 的 `null` 来源。
- 安装后若顶部菜单未出现，请重开一个 PCB 标签页/刷新扩展管理器；扩展菜单注册在 `pcb` 页面。

## 目录

- `extension.json`：扩展清单（pcb headerMenus）。
- `src/index.js`：可读源码（纯 IIFE，无构建依赖）。
- `dist/index.js`：复制自源码的运行时入口（`entry: ./dist/index`）。
- `images/logo.png`：500×500 图标。
- `build_eext.py`：把清单/入口/图标/README 打进 `.eext`（标准 zip），输出 `build/dist/…eext`。
- `build/dist/pcba3d-workbench-bridge_v0.1.1.eext`：可导入的扩展包。

## 重新打包

```powershell
.\.venv\Scripts\python.exe extensions\easyeda-pcba3d\build_eext.py
```

## 与工作台的接口

`POST /api/import`（JSON）：

```json
{
  "schema": "pcba-workbench/easyeda-import/1",
  "source": {"frontend": "easyeda-pro-extension", "extension_version": "0.1.1"},
  "raw": {"currentProject": {}, "currentPcb": {}, "stackup": {}, "outlinePolylines": [], "components": []},
  "drill_zip_base64": "optional EDA getGerberFile() zip"
}
```

返回 `202 {"ok": true, "job": {...}}`；随后轮询 `GET /api/job/<id>` 直到 `status` 为 `done`/`error`。完成后 `result.downloads` 给出工作台内相对下载路径（`/media/<project>/exports/pcba.step` 等），`result.coverage`、`result.validation_overall` 为摘要。
