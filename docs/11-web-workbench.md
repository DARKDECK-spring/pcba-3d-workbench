# 本地 Web 工作台（Phase 3 首片）

- 日期：2026-12-23
- 版本：`pcba-workbench 0.2.0`
- 状态：可用首片（只读预览 + 受控的 EasyEDA 导入任务）；不是完整编辑器/制造工具
- 入口：`pcba-workbench serve --host 127.0.0.1 --port 8765`
- 实现：`src/pcba_workbench/web.py`、`src/pcba_workbench/web_static/{index.html,app.css,app.js}`

## 启动

在 `E:\AI\PCBA 3D Workbench` 下：

```powershell
.\.venv\Scripts\pcba-workbench.exe serve --port 8765
# 需要指定工作区时（全局参数放在子命令之前）：
.\.venv\Scripts\pcba-workbench.exe --workspace .\workspace serve --port 8765
# 启动后自动打开默认浏览器：
.\.venv\Scripts\pcba-workbench.exe serve --port 8765 --open
```

默认只监听 `127.0.0.1:8765`；终端 Ctrl+C 结束。Web 界面本身只读、没有写/删除/重建按钮；唯一的写入入口是供 EasyEDA 扩展使用的受控任务接口 `POST /api/import`（详见 `docs/12-easyeda-bridge.md`）。普通浏览/下载不会修改项目或模型文件。

## 页面功能（首片）

- **品牌/侧栏**：深色侧栏列出 `workspace/projects/*` 中已有 `baseline.json` 的项目，显示总覆盖、缺失数、校验状态与更新时间；点击切换项目。`phase1-demo` 与 `pcb3-real` 均可切换。
- **项目头**：项目名、源适配器、修订类型、修订号、模型项目 ID；`.sc / STEP / STL` 下载按钮；刷新项目列表。
- **状态提醒**：自动展示未校验/缺失/失败提醒；有缺失时列出缺失位号，并明确“模型不完整、未与厂家数据核对，不能作为装配干涉或生产依据”。
- **四张 KPI 卡**：总覆盖（含自动近似，显示达标/未达标）、已校验覆盖（待厂家核对）、缺失实例、校验结果（通过/失败/警告/未评估项）。严格区分总覆盖与已校验覆盖。
- **交互式 3D 模型查看器（原生 WebGL，无外部依赖）**：
  - 浏览器直接加载 `/media/<project>/exports/pcba.stl`，在客户端解析二进制 STL（当前 PCB3：3.33 MB、69,904 三角面、237 个实体装配）。
  - 鼠标左键拖动旋转、滚轮缩放、右键或 Shift 拖动平移、双击复位；等轴测/俯视/主视/左视/底视按钮切换相机。
  - 显示 STL 大小、三角面数、模型装配状态（部分装配/按设计快照装配）。
  - WebGL 不可用或 STL 获取失败时有错误提示与兜底说明；仍可在“渲染图”标签页查看图片。
- **模型信息卡**：板框尺寸/厚度、轮廓/安装孔数、器件实例（顶/底）、源适配器/源名称、修订号、模型项目 ID、生成时间、生成总耗时；状态分布 chips（已验证 / 有来源待验证 / 自动近似 / 缺失）；缺失实例列表；最近差异摘要。
- **渲染图标签页**：自动发现 `renders/*.png`（iso、three-view、top、front、left、bottom 及其他），每张图可点击新标签打开。
- **逐实例标签页**：coverages 的全量实例表格（位号/封装/状态/家族模型/依据原因/模型键），带即时筛选搜索框（位号、封装、状态、原因、料号等）。
- **报告标签页**：侧栏切换覆盖率/校验/缺失与未校验/最新差异；由只读 Markdown 渲染（标题、列表、表格、代码、引用等）；长报告仅展示前 320 行并提示，提供“原始 Markdown ↗”新标签打开完整版本。

## HTTP 路由（只读）

| 路由 | 作用 |
|---|---|
| `GET /`、`GET /static/<file>` | 内置静态页面/CSS/JS（无外部 CDN/字体/网络请求） |
| `GET /api/health` | `{ok:true,service:"pcba-workbench",mode:"read-only"}` |
| `GET /api/projects` | 项目列表摘要（覆盖、校验、渲染清单） |
| `GET /api/project/<id>` | 项目详情：project/baseline 子集、coverage、validation 摘要+非 pass 项、design 摘要、diff 摘要、renders、reports、downloads |
| `GET /api/project/<id>/report/<name>` | 白名单 Markdown 报告：coverage.md、validation.md、missing-unvalidated.md、diff-latest.md |
| `GET /media/<id>/<path>` | 项目产物：允许根目录 `renders/exports/model/reports/revisions/sources` 下的安全后缀；`reports/` 仅开放 `.md`；禁止 `..` 与绝对路径，解析后二次校验必须在项目目录内 |
| `GET /api/jobs`、`GET /api/job/<id>` | 最近 EasyEDA 导入任务及状态（由 `JobManager` 持久化在 `workspace/jobs`） |
| `POST /api/import` | 唯一受控写入口（EasyEDA 扩展使用）：校验 raw 采集 + 可选 Gerber zip，入队后台生成/重建；需允许的 EDA/本机 Origin（CORS） |

## 安全/边界设计

- 界面没有写/删除/重建/上传按钮；唯一写入口是 `/api/import` 任务队列（EasyEDA 扩展），限制请求大小、schema 与 Origin（`*.lceda.cn`、`*.easyeda.com`、localhost、Electron `null`）；不提供从浏览器随手重建的按钮，避免误覆盖基线。
- 默认绑定回环地址；`--host 0.0.0.0` 仅供可信局域网使用，本机仍无鉴权（自行承担暴露风险）。
- 路径校验：项目 ID 只允许 `[a-z0-9-]`；媒体路径必须在项目目录内且位于白名单根目录与后缀；报告路由只接受固定文件名集合。
- 前端所有服务端字符串通过 `escapeHtml`/`esc` 转义后插入；Markdown 渲染先转义再有限内联格式，只允许 `http(s)`、`/`、`#` 链接。
- 不持久化任何浏览器数据（无 localStorage/token）；刷新重新读盘。
- 与 DSH/宿主解耦：纯 Python 标准库 HTTP 服务 + 浏览器原生 API，离线可用（除本机回环）。

## 验证（2026-12-23 21:5x）

- `tests/test_workbench_web.py` 新增 3 项：项目列表/详情结构与真实数据断言（pcb3-real：62、60、缺失 2、3D 渲染清单包含 three-view、design board 80×80 R4）；HTTP API/静态/首页；媒体与报告路由 + 路径穿越/白名单越权必须 404。
- 全量 **26 tests OK（15.03 秒）**。
- 实际用 Chromium 浏览器验证（`http://127.0.0.1:8765/`）：
  - 首屏加载 `pcb3-real`，状态提醒/4 张 KPI 卡/模型信息正常；WebGL 查看器加载 STL 成功（3.33 MB、69,904 三角面），默认等轴测可见模型；点击“俯视”相机切换正常；无控制台错误。
  - 侧栏切换 `phase1-demo` 正常（100% 总覆盖/0% 已校验、5 个实例、100×100×1.8 mm 板），WebGL 重新加载正常。
  - “逐实例”62 行表格与搜索框加载正常；“报告”标签页读取并渲染 coverage.md 正常；页面内渲染图 6 张（iso、three-view、top、front、left、bottom）。
- 截图观察：1280×800 下布局完整；宽屏两栏；窄屏（<1050px）KPI 2 列、概览单列，侧栏在 <760px 堆叠（CSS 规则已写，未逐一截图冒烟）。

## 当前限制 / 下一步

1. **只读预览**：还没有编辑器件/切换图层/重建按钮/模型库管理/上传输入；这些是后续工作台交互功能。
2. **3D 查看器**仅支持二进制 STL（当前 SolidCraft 导出就是二进制）；不支持点击拾取位号/高亮/剖切/尺寸测量/STEP 层级树；大模型三角面性能尚未压测（当前 7 万三角面流畅）。
3. **无用户鉴权/多用户隔离**；定位本机单用户工具。
4. UI 的 `design` 摘要来自 revisions 快照；若旧项目缺少 design.json 则相关字段显示 `—`（例如更早的 phase1 项目如存在）；当前两个项目均正常。
5. 打包：`web_static/` 为源码目录内资源，可编辑安装直接可读；若以后构建 wheel 需补 package-data 条目。
6. 未来可将生成/重建任务队列、进度 SSE、项目对比、图层切换、版本历史与 3D 高亮接入此界面。
