# 总体架构 v0.3（Phase 1 实现后）

- 日期：2026-12-23
- 状态：架构基线 v0.3（Phase 0、Phase 1 核心竖切已完成；实现细节与实测见 `07-phase-0-report.md`、`08-phase-1-report.md` 与 ADR-0004）；后续修订须记录原因与影响。
- 配套规格：`05-mvp-spec.md`；需求基线：`01-requirements-baseline.md` v0.3。

## 1. 目标、约束与原则

**目标**：在用户本机把 PCB 设计自动转成结构用途的轻量 PCBA 3D 模型，并支持分层生成、临时摆放、导出与原地重建。

**硬约束**

- Windows 本地优先；核心生成/重建/导出可离线，联网只用于补充资料。
- 以本机已安装版本为基线：SolidCraft 0.44.1、嘉立创EDA专业版 4.1.100、SOLIDWORKS 2024 SP0.1（后期）；外部软件更新后须能对应适配。
- 首期输出：SolidCraft `.sc`、STEP、STL、渲染图、报告；SLD（`.sldprt/.sldasm`）后置到 B-11。
- 开放、Agent 中立：核心不得依赖 DSH 或任何 LLM；可被 CLI、其他 Agent 或未来的插件驱动。
- 结构用途、名义尺寸、轻量几何；不做走线/焊盘/丝印/焊点实体和仿真。
- 所有工作台产物存放在根目录内。

**原则**

1. **模块化单体（modular monolith）+ 端口/适配器**：先保证一个人也能维护、本地可运行；层间只通过明确契约通信。
2. **核心业务不依赖外部工具的内部细节**：领域模型、对账、覆盖率、校验由自己的代码完成；SolidCraft/EDA 只出现在 L0 适配器内。
3. **确定性优先**：几何、变换、尺寸、导出、校验用代码/CAD 内核；LLM 最多做资料匹配建议与解释，不作为首期必需依赖。
4. **可追溯而非审批**：每个实例/模型带来源和状态，流程不设强制审批。
5. **失败可恢复**：任务失败/取消不得破坏上一个成功版本；原地重建用暂存 + 原子替换。
6. **契约测试驱动版本升级**：适配器不是“调通一次就结束”，每次用户升级外部软件都要可探测、可回归、可降级。

## 2. 系统上下文

```text
                         用户（本机浏览器）
                                 │
                                 ▼
                  ┌─────────────────────────────┐
                  │ 工作台 UI（本地 Web SPA）    │
                  │ 项目/导入/3D预览/图层/差异  │
                  └──────────────┬──────────────┘
                                 │ 本地 HTTP + SSE
                  ┌──────────────▼──────────────┐
                  │ 本地 API 服务（FastAPI）     │
                  │ 同时提供 CLI 入口（Typer）   │
                  └──────────────┬──────────────┘
                                 │
        ┌────────────────────────▼─────────────────────────┐
        │ 应用核心（与 UI、Agent 无关）                    │
        │ Workflows L3 → Composite Skills L2 → Atomic L1   │
        │ 领域模型/对账/覆盖率/校验/任务/工件               │
        └───┬───────────────┬──────────────┬──────────────┘
            │               │              │
   ┌────────▼───────┐ ┌─────▼──────┐ ┌────▼───────────────┐
   │ EDA 适配器 L0  │ │ 检索/资料 L0│ │ SolidCraft 适配器 L0│
   │ EasyEDA Pro /  │ │ 网络/本地库 │ │ CLI: run/eval/...  │
   │ Standard /通用包│ │ 数据手册   │ │ .sc/STEP/STL/PNG   │
   └────────────────┘ └────────────┘ └────────────────────┘
            │                               │
     嘉立创EDA / 文件               SolidCraft 0.44.1（本机）
```

后期 SLD：新增 `SolidWorksAdapter`（L0），调用本机 SOLIDWORKS 2024 SP0.1 的 API/COM 或经验证的转换路径；不改变核心模型。

## 3. 技术选型（默认决定）

| 层 | 选型 | 理由 |
|---|---|---|
| 核心语言 | Python **3.11**（本机已装；3.15 暂不作为基线以避免依赖兼容问题） | 资料解析、几何数据、快速迭代、开源生态 |
| API/校验 | Phase 1 未启用 Web API；后续拟用 FastAPI、Pydantic v2、Uvicorn、SSE（依赖稳定安装后再引入） | 本地 HTTP 服务、自动 schema、易被其他 Agent 调用 |
| 核心数据校验 | Phase 1 已实现：标准库 dataclasses、显式校验与 JSON；核心零第三方运行时依赖 | 当前网络环境下 pip 解析不稳定；先保证确定性核心可运行、可测试 |
| CLI | Phase 1 已实现：`argparse` 标准库，`pcba-workbench` 的 generate/rebuild/show/version 子命令；后续可换 Typer，保持服务层契约 | 本地脚本/Agent 入口；UI 阶段复用同一应用服务 |
| 本地元数据 | Phase 1 JSON 文件（project/baseline/revisions/reports + history/runs）；SQLite 后续在任务索引需要时引入 | 单机零运维、可读可备份、便于追溯 |
| UI | React + TypeScript + Vite；Three.js（预览） | 本地 SPA，迭代快、生态成熟 |
| 仅前端/几何转换库 | 仅在需要时引入；首选让 SolidCraft 承担 CAD 读写/导出 | 避免出现两个几何内核造成尺寸不一致 |
| 运行方式 | Phase 1：`pcba-workbench generate/rebuild/show` CLI（或 `python -m pcba_workbench`）；UI 阶段再提供本地服务 | 先验证核心竖切；后续可包成桌面壳，不绑死 |
| 打包 | 首期开发用 Python/Node 环境；后续 PyInstaller/便携包另议 | 先验证功能 |

选型不写进 Skill 契约；以后可替换 UI 或服务层实现，而 L1/L2 规则与数据不变。

## 4. 代码目录与分层映射

现有顶层 `skills/`、`workflows/`、`adapters/`、`knowledge/`、`evals/` 继续作为**能力卡/规则/评测**的归属。实现代码放在 `src/pcba_workbench/`，保持 Python 包可导入、易测试。下方是目标布局；Phase 1 的实际模块划分（未单独建 `domain/`、`application/` 等子包，文件直接位于包根）和运行结果见 `08-phase-1-report.md` §1：

```text
PCBA 3D Workbench/
├── pyproject.toml
├── src/pcba_workbench/
│   ├── domain/            # Pydantic 模型、状态枚举、坐标系与单位
│   ├── application/       # 用例服务、任务、工件、项目库
│   ├── skills/            # L1/L2 实现（与顶层 Skill Card 一一对应）
│   ├── workflows/         # L3 编排（generate-pcba / rebuild-pcba）
│   ├── adapters/          # L0：easyeda_pro / easyeda_standard / exchange / solidcraft / web / storage
│   ├── validation/        # 关键尺寸、朝向、覆盖率检查
│   ├── api/               # FastAPI 路由、SSE
│   ├── cli.py             # Typer 入口
│   └── reporting/         # Markdown/CSV/JSON 输出
├── apps/web/              # 前端源码；构建产物放 apps/web/dist（项目内）
├── adapters/ skills/ workflows/ knowledge/ evals/  # 能力卡 + 规则 + 评测 + 数据
├── tests/                 # 单元/集成/契约测试
└── workspace/             # 运行时项目、缓存、导出、临时（gitignore）
    ├── projects/<project_id>/
    ├── cache/models/<model_key>/
    ├── tool_profiles/
    └── tmp/
```

- 顶层能力卡中的 `implementation` 指向 `src/pcba_workbench/skills/<id>` 等真实路径。
- 不把每一层做成微服务；模块边界清楚即可。未来插件化时按 L0/L1 契约加载。

## 5. 领域模型（核心数据契约）

### 5.1 主要实体

| 实体 | 关键字段 | 说明 |
|---|---|---|
| Project | project_id, name, source_adapter, design_source, layer_selection, feature_tree_mode, model_project_id, active_revision_id, created/updated | 长期项目；`model_project_id` 重建不变 |
| DesignRevision | revision_id, project_id, source_ref, content_hash, parsed_at, board, instances, issues, raw_artifacts | 每次输入的设计快照，只追加不覆盖 |
| Board | outline(Line/Arc 闭合轮廓), thickness_mm, holes[{id,x,y,diameter_mm,type}], slots, source_bbox | 坐标已规范化到工作台坐标系；保留原始坐标和变换 |
| ComponentInstance | instance_id, refdes, mpn, manufacturer, lcsc_id, footprint, side, x_mm, y_mm, rotation_deg, mount_type, dnp, source_attrs, identity_quality | 位置/朝向以设计文件为准；identity_quality 标识缺失/冲突 |
| ComponentModel | model_key, manufacturer, mpn, package_variant, model_version, source_kind, source_uri/file_hash, validation_status, params, geometry_refs, bbox_mm, created/last_used | 可按型号复用的模型/近似定义 |
| ModelCacheEntry | key, versions[], active_refs, last_used_at, size_bytes | 内容寻址的轻量文件 + manifest |
| ModelBinding | instance_id, model_key, validation_status, source_note | 当前版本实例 → 模型的绑定与状态 |
| LayerSelection | board, top_components, bottom_components, through_hole_leads, ports, silkscreen | 默认仅结构层，重建按当前设置生效 |
| ManualOverride | instance_id, refdes, dx_mm, dy_mm, drot_deg, updated_at, note | 独立存储，基线只记录是否生效，成功重建时丢弃并报告 |
| AssemblyBaseline | model_project_id, revision_id, model_path, exported_artifacts, object_map{instance_id→object_name}, model_bindings, layer_selection, feature_tree_mode, tool_versions | 上次成功生成结果，用于对账与重建 |
| ModelProject | model_project_id, project_id, primary_sc_path, current_revision_id, baseline, status | 同一主模型项目，重建只更新它 |
| DiffRecord | added[], removed[], moved[], rotated[], side_changed[], part_changed[], footprint_changed[], board_changed[], hole_changed[], status_changed[], layer_omissions[], discarded_overrides[] | 明细含实例 ID、旧值/新值、单位 |
| Job | job_id, kind, project_id, status, progress[], started/finished, error, outputs | 生成/重建/导出任务 |
| Report | coverage metrics, validation results, missing/incomplete lists, timings, tool_versions | 可读/可机读双形态 |

### 5.2 覆盖状态

```text
verified              已校验：厂家/型号一致 + 通过校验
sourced_unverified    有厂家/嘉立创来源或尺寸数据，尚未校验
approx_unverified     缺模型，自动参数化近似，未校验
missing               无可用几何 / 身份不完整到无法建模
```

- `total_covered = verified + sourced_unverified + approx_unverified`；`total_coverage = total_covered / denominator`。
- `verified_coverage = verified / denominator`。
- 门槛：`total_coverage ≥ 95%`；同时必须显示 `verified_coverage`。
- 分母口径见 ADR-0002。`missing` 包括设计中已放置但身份不完整而无法建模的实例（仍计入分母）。
- 任何状态迁移（例如用户后续确认/替换为厂家模型）都记录在绑定与报告中，不修改历史快照。

### 5.3 稳定身份

- 优先使用 EDA 原生实例 UUID/对象 ID；没有时回退到 `(normalized_refdes, side)`（若位号在层间移动或变更，按删除+新增处理，避免把不同物理器件错认成同一个）。
- `object_name = "pcba_" + 稳定 ID 的可读/短哈希形式`，在重建时对同一实例保持稳定；删除项释放名称；新增项新名称；改型但身份不变时保留名称以关联新几何。
- 稳定身份只用于工作台对账和对象命名，不意味着不同厂家的模型可以互相复用。

## 6. 坐标系与变换（已决定）

- 右手系，长度 mm，角度 °，Z 轴向上。
- **XY 原点**：板框几何的轴对齐外接矩形中心（`(min_x+max_x)/2, (min_y+max_y)/2`）。在报告中同时记录原始 EDA 坐标范围与外接矩形尺寸。
- **Z=0**：PCB 顶面。板体占 `[−thickness, 0]`；顶层器件位于顶面以上（+Z），底层器件位于板底以下（−Z）。SolidCraft 默认地面在 Z=0，视图允许底部元件位于地面以下；这是装配坐标系而非单零件坐标系，导出 STEP 保持该装配原点。
- **旋转**：从 +Z 俯视，顶面元件逆时针为正。底层元件的镜像与旋转由适配器输出规范化的位姿（position + rotation + side）；统一在适配器契约测试中用**非对称连接器/排针**验证端口朝向与引脚位置；不允许在核心层用未经验证的“底面加 180°”之类的经验规则。
- XY 位置对应器件放置在板上的定义锚点（EDA 元件原点/封装基准点），不是外形中心；模型自身须以同一锚点对齐后再放置。
- 所有内部距离/角度使用 SI 约定（mm/°）；输入单位自动识别或由用户指定，转换后不再二义。

## 7. 输入适配器

### 7.1 嘉立创EDA专业版（基线 4.1.100）

- 本机安装目录含 `docs/cli-for-ai.md`、`docs/easyeda-cli.md`、`docs/easyeda-format.md`；文档明确指出 CLI 需要**运行中的桌面编辑器**，通过本地 bridge 创建会话并 `invoke` JavaScript 调用扩展 API；CLI 仍演进，必须以安装版本帮助与运行时发现为准。
- 适配器策略：
  1. 运行时执行版本/帮助探测，发现 `open`/`invoke`/`doc` 等命令与可用 API；不依赖记忆中的签名。
  2. 通过一个**版本化采集脚本/扩展调用契约**读取工程数据并导出为独立中间包（设计快照候选 + 原始 JSON/导出文件副本）到 `workspace/projects/<id>/sources/`；后续解析/建模离线进行。
  3. 若 CLI 不可用/版本不兼容：提示用户升级/启用，或退回“导出文件 + 通用包”路径；不静默当作成功。
- **Phase 0 实测结论（4.1.100，合成工程）**：`open --headless true` 可启动隐藏会话，`invoke --code-file` 可执行 JS；`pcb_PrimitiveComponent.getAll()` 可读器件位号/封装/层/xy/旋转/厂家型号/3D 模型元数据；`pcb_PrimitivePolyline.getAll()` 可读 layer 11 板框（须用 `pcb_PrimitivePolyline.create` 创建，不能对板框用 `PCB_PrimitiveLine`）；`pcb_Layer.getStackup()` 可读总厚度（返回单位 mil，转 mm ×0.0254）。坐标原始单位 mil，`getPickAndPlaceFile(...,'csv','mm')` 导出为 UTF-16LE TAB，已验证 PnP/BOM/STEP 能导出并解析；`getIpc2581CFile` 在当前测试中返回 2 字节 `{}`，不作为首期依赖。`saveFileToFileSystem` 在独立 CLI 脚本中被外部交互权限拒绝，当前通过 File.arrayBuffer→base64→invoke stdout 落盘。详见 `07-phase-0-report.md` §2。
- 尚需在 Phase 2 用真实脱敏工程验证：`open --path` 读取真实 `.eprj3`、真实板框/槽/安装孔图元、底层器件与性能。
- “一键发送”：首期可由工作台按钮触发上述读取；是否有 EDA 内插件按钮后续再评估，不阻塞核心。

### 7.2 嘉立创EDA标准版（待环境验证）

- 本机未检测到安装；不假设其具有专业版 CLI。
- 首要路径：接收标准版导出的项目/设计文件 + BOM + 坐标（必要时 Gerber）组合；按实际导出格式实现专用解析器并纳入“通用包”同一规范化出口。
- 验证前在能力页显示 `not_detected/untested`；用户提供样例/安装后通过契约测试再标 supported。保留需求，不虚报支持。

### 7.3 通用交换包

- 文件角色：Gerber（至少外形/边层；可选铜/丝印）、Excellon 钻孔（PTH/NPTH）、BOM（CSV/XLSX）、坐标（CSV）、可选数据手册/STEP。
- 解析：Gerber 外形 → 板框/槽/孔辅助；Drill → 孔位孔径；BOM + 坐标按位号关联 → 实例；不能确定的字段（单位、旋转偏移、层标记）在导入映射中让用户确认后按模板记住。
- 独立实现为 `exchange` 适配器，方便其他 EDA 导出使用；B-01 的原生适配器最终也输出同一内部模型。

### 7.4 后续原生适配器

依次按用户优先级实现 KiCad、Altium、Eagle、Cadence、PADS 等；每个都遵守同一 Adapter 契约与测试要求，核心不感知格式差异。

## 8. 模型解析、来源与缓存

Wave 2 已实现的本地子集以 [ADR-0006](decisions/0006-wave2.md) 为准。项目实例选择优先于工作区匹配。缓存键锁定 STEP 文件内容，测量、升级和绑定均不改写历史设计快照。

### 8.1 解析顺序（每个实例）

1. 查内存/缓存：用 `model_key`（厂家 + 型号/料号 + 封装变体 + 版本）命中，直接复用。
2. 具体厂家 STEP / 已入库模型：匹配 MPN + 厂家；检查尺寸与封装一致性。
3. 嘉立创/立创商城等提供的 STEP/3D 数据或封装机理尺寸；仍以实际采购厂家/料号为准。
4. 厂家数据手册/官方页面：可联网搜索下载，解析关键尺寸；把来源、下载时间、摘录/哈希写入模型档案。
5. 仍缺 → 参数化近似（F-08）；不足以安全近似 → `missing` 并给原因。

- **联网检索是补充，不是硬依赖**；检索结果需要缓存并把采用的数据/参数快照固定，避免同输入因网络变化产生不同结果。首期联网抓取以可控的目录/来源为主，泛化搜索作为 best effort；失败降级到近似/缺失，不无限重试。
- 来源推荐：厂家官方数据手册/STEP > 授权的嘉立创/立创商城数据 > 经确认的第三方；淘宝页面只作采购/型号核对线索，不直接当作可靠几何来源。
- 模型档案字段：manufacturer, mpn, package, source_kind, source_url, source_file, file_sha256, retrieved_at, parameters, bbox_mm, validation_status, simplifications, notes。

### 8.2 轻量化缓存

```text
workspace/cache/models/<model_key>/
  manifest.json              # 身份、来源、版本、状态、参数、许可/出处、简化级别
  params.json                # 足以重新生成的关键尺寸/引脚/端口/特征参数
  geometry/part.step         # 简化后的实体（或原厂文件的轻量版本）
  geometry/part.sc           # 如可生成/复用原生
  preview/part.glb|stl       # 小体积预览/快速装配用
  source/                    # 可选：原始下载文件或其引用（大文件可按策略不重复存）
```

- 大文件不重复复制：同哈希内容寻址；缓存保留“几何引用 + 轻量几何”；清理策略按 LRU 但绝不删除仍被项目基线引用的版本。
- 轻量化优先级：移除不影响结构的微小特征/倒角、降低预览网格密度、仅存关键特征参数；不得简化外形包络、端口、伸出引脚、安装孔。
- 模型缓存与项目解耦：项目只引用 `model_key@version`；更新缓存版本不应悄悄改变已验收的旧版本（需要显式重建/升级）。

### 8.3 缺模型近似生成器

- 注册表按器件族选择生成规则（参数 → 封闭实体/组合体）。首批族：片式阻容/电感、SOT/SOIC/TSSOP/QFN/QFP、DIP/SIP、排针/排母、铝电解/钽/陶瓷电容、晶振、LED、按键、常见 USB/排线等连接器、OLED/LCD 模块外形。
- 每个族有参数必填项与默认值来源；需要数据手册尺寸时不得用任意猜测；参数不足时降级 `missing`。
- 生成结果 = `approx_unverified`；带简化级别与依据说明；可选显示为半透明/警示色（UI 决定），但导出必须保留几何且报告标明。
- 校验通过/用户后续确认/替换为厂家模型后可升级状态；重新生成可复现。

## 9. 几何生成与 SolidCraft 适配器

### 9.1 0.44.1 已验证的接口事实

- `solidcraft-cli.exe --version` → `solidcraft-cli 0.44.1`；`commands` 列出 673 个命令（该版本）。
- 命令目录中存在：`file.insert_step`、`file.insert_mesh`、`file.insert_gerber`、`component.insert_design`、`occurrence.move`、`occurrence.copy`、`appearance.assign`、`file.save`、`file.export_step`、`file.export_stl`、`file.export_3mf`、`file.export_obj`、`file.export_urdf`、`assembly.bom`、`file.new` 等。
- **Phase 0 已实测通过**（详见 `07-phase-0-report.md` §1）：`run <script> --in <base.sc> --save <out.sc> --out <out.step> --out <out.stl> --results --json-out ...`；`file.insert_step` 的 `name` 设置组件名（用稳定对象名 `pcba_<id>`）；`matrix` 为行主序 3×4，平移在最后列，顶视 CCW 为正；底层可用 Rx(180)+板底平移；`solid.hole` 可在板上切 Ø3.1 mm 通孔；`component.list` 可读回组件树；`snapshot` 可出图；同路径 `--save` 覆盖可完成原地重建，稳定名称保持，但数字 component/occurrence ID 会随顺序变化，对账必须用名称。300 个 0805 简单体装配+保存+STEP/STL 导出约 1.1 s（不代表真实复杂 STEP 的性能）。
- 顶层 CLI 有 `run`（脚本/设计 → 输出/保存）、`eval`/`inspect`（体积/面积/包围盒/封闭性）、`script`（设计反导）、`snapshot`/`render`、`mcp`、`exec` 等；支持 `--out`、`--save`、`--json-out` 等。
- 本机 SolidCraft README 约定：mm、°、Z 向上；原生 `.sc` 带特征历史；`file.export` 等通过脚本调用。

### 9.2 适配器职责

`SolidCraftAdapter` 向上暴露能力（由 L1 `export.*`/几何构建调用）：

- `probe()`：版本、命令目录、能力清单、运行 `--version`/小样探活。
- `build_model(assembly_plan)`：接收规范化装配计划（板参数、实例列表、每实例模型几何/参数与变换、图层、特征树模式），生成 SolidCraft 脚本/中间文件并执行，输出 `.sc` + STEP/STL/PNG。
- `export_formats(...)`、`render(...)`、`inspect(path)`：获得包围盒/体积/闭合等校验数据。
- 错误归一化（命令不识别、版本不兼容、文件解析失败、导出失败、超时）。

### 9.3 模型表达与装配策略

- **板体**：按外轮廓拉伸厚度；减去孔/槽；孔直径/位置取自设计快照（如 3.1 mm 原值）。板体生成一次。
- **器件**：每实例引用一个规范化的 part geometry（厂家 STEP 简化版或参数化近似实体）；同一 model_key 的几何只准备一次，再在装配中通过 `file.insert_step` 导入并命名/定位。Phase 0 证明逐实例 STEP 导入在 300 个简单体规模可行；正式实现可先按此路径，真实复杂件规模若不够再优化为组件链接/分批，保持外部命名与报告语义不变。
- **顶/底层**：按规范化位姿放置；顶层向上，底层绕装配坐标变换（由适配器/核心数学决定，不由 SolidCraft 猜测）。
- **可选展示层**：丝印以二维/表面标记叠加；不进入结构几何。Phase 0 未验证 SolidCraft 的二维标记导出；首期可以把丝印作为“工作台预览层/渲染可选层”，并在报告注明其不进入 STEP/STL 实体；仍须遵守“未勾选不生成”的契约，后续再验证原生二维叠加。
- **特征树模式**：
  - `closed_solid`（默认）：目标为封闭可测量实体；导入 STEP 只具有“导入”特征，不伪造原始设计历史；近似件可使用简化后的封闭体。
  - `parametric_tree` 保留自有参数化近似件的参数与建模脚本。装配通过 STEP 导入器件，无法恢复厂家未提供的历史。重放方式见 ADR-0005。

### 9.4 导出与渲染

- `.sc`：SolidCraft 原生保存；STEP/STL 由 SolidCraft 导出；STL 质量开关按目标用途选择（预览 vs 较细）；STEP 为装配几何主交换格式。
- 渲染：`snapshot`（快速多视角）作为首期默认；高保真 `render` 可作为后续增强。渲染图默认无网格/坐标轴的干净背景，至少等轴/俯视两张（可按需调整）。
- 单位/版本：报告记录 SolidCraft 版本与导出命令参数。不直接用其他内核生成第二个“同名”模型，防止几何不一致。

### 9.5 性能策略

- 解析/缓存/几何生成/导出各阶段计时；同一模型只准备一次几何；按需并行下载/解析，但 SolidCraft 写文件应串行或按独立任务隔离。
- 大板/多器件时优先使用 SolidCraft 组件链接/实例；分阶段写脚本，避免单次脚本过大；必要时增量只重建变更部件再合并（需 Phase 0 验证）。
- 目标：100×100 mm 级别、以 10 分钟为目标、20 分钟为上限；器件数无硬编码上限，实际能力用样例测出并报告。

## 10. 原地重建设计

### 10.1 “原地”的契约

- 工作台层面：同一 `project_id`、同一 `model_project_id`、同一主 `.sc` 路径与主要交付文件名；不新建另一个模型项目。
- 对象层面：稳定实例 ID → 稳定对象名；未变化器件名称不变；变化但身份相同的实例保留名称并更新几何/位姿；删除项移除；新增项新名称。
- 实现层面：在 `workspace/projects/<id>/staging/` 生成新版本，校验成功后**原子替换**当前 `model/model.sc` 与 `exports/`；旧版本保留为 `history/<rev>` 或备份直到策略清理。任务失败/取消时当前基线不变。
- 外部结构 CAD 的 mate/引用能否跨替换保留取决于其导入/链接机制；首期能保证的是名称/路径稳定；用户需以真实结构装配验证。后续 B-11 的原生 SolidWorks 编辑可进一步保留原生特征/引用。

### 10.2 重建步骤

1. 读取当前 `AssemblyBaseline` 与新 `DesignRevision`。
2. 板级对账：板框、板厚、孔/槽变化。
3. 实例对账（按稳定 ID）：新增、删除、移动、旋转、换层、换型/封装变化、DNP 状态变化。
4. 取模/近似：复用缓存，生成新绑定；模型来源/校验状态变化写入差异。
5. 比较图层选择：生成“因图层关闭而未包含”的列表，与设计变化分开。
6. 计算新装配（所有位姿以新 PCB 为准）；列出并丢弃 `ManualOverride`，不把它们带入新版本。
7. 写 staging（SolidCraft 构建/导出/校验/渲染/报告）；通过门槛或明确“部分成功”后原子切换基线；失败保留旧基线并给诊断。
8. 输出差异报告、覆盖率/校验报告、被丢弃手动覆盖清单、耗时。

**幂等**：同一设计、同一缓存/图层/工具版本重复重建，除时间戳/运行 ID 外差异应为空。

## 11. 工作流与 Skill 落位（实现映射）

> 实际实现时再为每个 Skill 建正式 Skill Card；以下是 MVP 目标切分，不是已发布 Skill。

### L3 Workflow

- `generate-pcba`：输入 → 解析 → 取模/近似 → 装配 → 导出/渲染/报告。
- `rebuild-pcba`：读取基线 + 新输入 → 对账 → 取模 → 原地替换 → 差异/报告。

### L2 Composite Skills

- `library.resolve-missing-models`：批量解析/近似/标状态/入库。
- `assembly.build-board`：把规范化实例与模型绑定变为可构建装配计划并生成几何（调用 SolidCraft Adapter）。
- `assembly.rebuild-in-place`：对账、暂存、对象名保留、替换、差异。
- `release.build-validation-report`：覆盖率、关键尺寸/朝向校验、缺失清单、耗时、工具版本。

### L1 Atomic Skills（首期建议清单）

`board.extract-structure`、`design.build-instance-index`、`bom.link-instances`、`part.resolve-model`、`part.generate-parametric`、`model.cache-put/get`、`assembly.normalize-frame`、`assembly.place-instance`、`export.solidcraft`、`export.step`、`export.stl`、`render.snapshot`、`validate.key-dimensions`、`validate.orientation`、`diff.compare-revisions`、`report.coverage`。

### L0 Adapters

`easyeda_pro`（bridge/CLI）、`easyeda_standard`（导出包）、`exchange_package`、`solidcraft_cli`、`local_asset_cache`、`web_source`（资料检索/下载）、`file_store`、`render`（可由 SolidCraft 适配器承担）。后期 `solidworks_com`。

## 12. 本地 API、CLI 与 UI 交互

Wave 3 的实际路径和安全边界见 [ADR-0007](decisions/0007-wave3.md)。使用标准库 HTTP 与任务轮询，原生窗口使用可选 pywebview，Tkinter 作为后备。下方为早期设计草案。

### 12.1 应用服务（UI/CLI 共用）

`CapabilityService`、`ProjectService`、`ImportService`、`GenerationService`、`RebuildService`、`InspectionService`、`ExportService`、`CacheService`。

### 12.2 HTTP API（概念草案，最终以 OpenAPI 为准）

| 方法/路径 | 作用 |
|---|---|
| GET `/api/system/capabilities` | 检测到的工具/版本/适配器状态 |
| POST `/api/system/probe` | 重新检测并跑冒烟自检 |
| GET/POST `/api/projects` | 列表/创建项目 |
| GET `/api/projects/{id}` | 项目状态、当前版本、覆盖摘要 |
| POST `/api/projects/{id}/import` | 登记/解析输入（Pro、Standard 包、通用包） |
| POST `/api/projects/{id}/generate` | 启动生成任务，返回 job_id |
| POST `/api/projects/{id}/rebuild` | 启动原地重建任务 |
| GET `/api/jobs/{job_id}`、`/events` | 任务状态/SSE 进度 |
| PATCH `/api/projects/{id}/layers` | 更新图层选择 |
| PATCH `/api/projects/{id}/instances/{instance_id}/override` | 临时移动/旋转；DELETE 还原 |
| GET `/api/projects/{id}/diff` | 最新差异 |
| GET `/api/projects/{id}/reports`、`/artifacts` | 报告/交付物清单与下载 |
| POST `/api/projects/{id}/exports` | 重新导出/渲染 |
| GET `/api/cache/models`、DELETE `/api/cache/models/{key}` | 缓存查看/清理（保护在用版本） |

服务默认只绑定 `127.0.0.1`；CSRF/远程访问默认关闭；可选启动令牌用于本地隔离，不引入登录/多用户系统。CLI 暴露等价命令（如 `pcba-workbench probe`、`import`、`generate`、`rebuild`、`export`）。

### 12.3 UI 状态

- 3D 预览使用从当前装配导出的轻量 GLB/STL（或 SolidCraft 快照图）显示；图层切换可先从已生成的分层数据里显示/隐藏，再触发重新导出/渲染。
- 临时手动变换在前端与后端工作状态中维护；重新加载页面可恢复当前手动覆盖直到重建/还原。手动覆盖标记清晰。
- 所有破坏性动作（重建会丢弃手动覆盖）需在界面提示；不要求审批流。

## 13. 版本探测与更新适配

### 13.1 探测来源

- Windows 卸载注册表项（HKLM/HKCU，32/64 位）与开始菜单 `Get-StartApps`：按产品名/发布者匹配，记录 DisplayName、DisplayVersion、InstallLocation。
- 用户显式配置的可执行文件路径优先；记录路径、文件版本、首次/最近检测时间、自检结果。
- 不修改外部软件；不自动下载/安装工具（首期）。不把机器相关的绝对路径写进源代码核心，只在工具配置档案/本机设置中保存。

### 13.2 能力契约与版本档案

每个适配器实现：

- `detect()`：发现安装与版本。
- `probe()`：检查必要条件（可执行文件可运行、命令目录/帮助可用、核心操作可用）。
- `contract_smoke()`：在临时目录用极小样例跑最小操作链（如 SolidCraft：生成 1 个方块 → 保存 `.sc` → 导出 STEP/STL → 读回包围盒；EasyEDA Pro：启动桥接→读一个测试工程/创建会话→取出版本与必要字段→关闭会话）。
- `capabilities`：按命令/API 实际存在返回，并映射到内部最小能力集（`read_board`, `read_placements`, `import_step`, `place_occurrence`, `save_native`, `export_step` 等）。

版本档案：

- 仓库内保存**已测试版本矩阵**（如 `solidcraft: 0.44.1`、`lceda-pro: 4.1.100` 为基线）与已知差异说明，不包含用户路径/令牌。
- 启动检测到新版本：标 `untested` → 自动运行 smoke → 通过则记录本地新档案并标 `supported`；失败则标 `incompatible`，展示缺失能力/错误摘要，并提示可用的格式兜底（例如原生 .sc 构建失败时是否仍可 STEP/STL——仅在能力允许时）。
- 同一大版本的命令新增/弃用：优先用能力探测选择调用方式，不在核心散落版本 if。

### 13.3 用户更新流程

1. 用户升级 SolidCraft/EDA（可能是大版本）。工作台下次启动或点击“重新检测”发现版本变化。
2. 自动运行契约测试；通过 → 更新本机工具档案并继续；不通过 → 阻止该适配器执行并给行动建议；上一成功模型/导出不受影响。
3. 适配器代码/探针更新后，工作台无需重新学习；回归测试覆盖基线版本与新版本档案。

### 13.4 SLD（B-11，Wave 7 可选）

- L0 solidworks-com 探测安装路径，接收已发布的 STEP，通过 COM 保存原生装配体与关联零件，校验 OLE2 后发布。核心生成流程不依赖 SolidWorks。实机打开验收仍待完成，见 [ADR-0008](decisions/0008-wave7.md)。
- 用户升级 SolidWorks 后按同版本策略探测/自检；不能生成时明确报缺失，不输出伪装文件。

## 14. 存储与工件布局

```text
workspace/
  projects/<project_id>/
    project.json                    # 项目设置、当前版本、模型项目 ID
    sources/<revision>/             # 输入原件/中间采集包副本（不可变）
    revisions/<revision>/
      design.json                   # 规范化设计快照
      issues.json
    model/
      model.sc                      # 当前主 SolidCraft 原生（重建时原子替换）
    exports/
      pcba.step
      pcba.stl
    renders/
      iso.png、top.png ...
    reports/
      coverage.md/.csv/.json
      validation.md/.csv/.json
      missing-unvalidated.md/.json
      diff-<rev>.md/.json
    baseline.json                   # 当前成功基线（工具版本、对象映射、状态）
    history/<revision>/             # 可选：旧版本副本
  cache/models/<model_key>/<version>/...
  tool_profiles/                    # 本机探测缓存（无密钥）
  tmp/                              # 暂存/取消后清理
```

- 运行时缓存/工作区在项目根内；源代码/能力卡与其分离。`.gitignore` 排除 `workspace/`、`tmp/`、密钥/令牌。
- 原子替换：导出/模型先写 staging 同名文件，全部校验成功后再重命名替换；报告标注 revision；失败清理 staging 不覆盖当前 `model/` 与 `exports/`。

## 15. 校验与评测架构

- **解析校验**：板框闭合、单位/尺寸合理性、实例数、坐标范围、身份完整性；异常进 issues。
- **装配校验**：所有要求图层实例是否出现、位置/旋转与设计快照一致（核心计算数学独立验证，不依赖 SolidCraft 自证）、板厚/孔径/孔位、包围盒关键值、对象命名/身份映射。
- **几何校验**：通过 SolidCraft `eval`/`inspect` 读取包围盒/体积/封闭性；关键尺寸用独立几何测量（由 SolidCraft 读回或独立解析器）与期望值比较；近似件标记并排除出通过统计。
- **渲染/导出可读性**：验证生成文件存在、非空、可重新打开；报错即失败。
- **版本契约评测**：每次发布在基线版本上跑 L0 契约测试；新版本档案需同一组测试通过方可标 supported。
- **用户反馈闭环**：每个由用户反馈确认的模型/朝向/差异错误转成 `evals/` 的固定用例，再修复；修复后回归。

## 16. 实施阶段与 Phase 0 技术验证

### Phase 0 — 技术验证（已完成，2026-12-23）

1. **SolidCraft 0.44.1 spike**：以脚本生成 2–3 个方块/圆柱 + 导入 1 个 STEP 器件，按坐标放置在板上，保存 `.sc`；导出 STEP/STL；重新打开/读回包围盒；验证对象命名/实例复现；测 100–300 个实例的耗时。确认 `file.insert_step`/`occurrence.move`/`file.save`/`file.export_step`/`export_stl`/`snapshot` 的实际命令语法与限制。
2. **嘉立创EDA专业版 4.1.100 spike**：用真实/脱敏工程验证 CLI/bridge 能否稳定读取板框、孔、器件位置/旋转/层/BOM；记录命令、版本、限制与回退路径；确认不会干扰用户当前编辑。
3. **通用包 spike**：用一个小合成工程走通 Gerber/Excellon/BOM/CSV 解析与实例对齐。
4. **协调性 spike**：顶/底层非对称器件样例验证旋转/镜像；缓存模型重复使用验证。

结果：三项验证均通过，证据与限制见 `07-phase-0-report.md`、ADR-0003。合成专业版工程测试涉及真实编辑器 API，但真实工程文件与底层样例留待 Phase 2 补测；嘉立创EDA标准版仍待环境验证。验证用临时 EDA 工程可能残留在用户工作区（`PCBA3D-WB-Phase0-Spike-1798001455379`，请按需手动删除）。

### Phase 1 — 核心竖切（无 UI 或最小 CLI）

- 领域模型 + 工作区/项目 + 通用包输入（合成样例）+ 参数化常见器件 + SolidCraft 构建/导出 + 覆盖率/校验报告。
- 产出：一条命令从包到 `.sc/STEP/STL/PNG/报告`。

### Phase 2 — 真实输入与模型库

- 嘉立创EDA专业版适配器 + 标准版/通用包路径完善；厂家 STEP 导入与缓存；缺件近似；联网来源管理；图层/特征树选项。
- 用真实工程验证并校准坐标/旋转。

### Phase 3 — 交互、重建与交付

- 本地 UI（3D 预览、图层、临时摆放、差异、报告、设置/版本探测）；原地重建；渲染；离线/性能回归；完整验收故事 S1–S6。

### 后置 B 档（按优先级）

SLD（B-11）→ 更多原生 EDA 适配器 → 长尾资料解析/模型库管理/插件化等；C 档另立项。

## 17. 主要风险与缓解

| 风险 | 影响 | 缓解/验证 |
|---|---|---|
| SolidCraft CLI 多实例/对象命名/保存脚本能力与预期不符 | 原地重建、命名稳定、性能受影响 | Phase 0 先验证；不足时按验证结果选组件链接/分批/合并方案，保持契约不变，必要时记录 ADR 调整 |
| 嘉立创EDA专业版 CLI 行为随版本变化或需要运行编辑器 | 输入不稳定 | 运行时发现 + 版本化采集分包 + 契约测试 + 导出文件回退；不在核心写死命令 |
| 嘉立创EDA标准版本机未安装 | 无法验证/交付该路径 | 需求保留；安装/提供样例后运行契约测试；之前标待验证 |
| 顶/底层旋转/镜像约定错误 | 端口朝反，结构配合失败 | 非对称器件夹具、底层样例、独立数学校验；不靠目测验收 |
| 厂家数据缺失/搜索误导/尺寸不一致 | 覆盖或精度不达标 | 以具体型号为准，多来源交叉校验，近似/未校验显式标记；不把 sourced/approx 算作 verified |
| 厂家 STEP 特征树不可恢复、细节过多 | 模型重/文件大 | 轻量化简化并缓存；特征树选项如实描述（厂家 STEP 只有导入特征） |
| 外部结构 CAD 引用/装配在替换后断开 | 用户重复装配 | 稳定项目/路径/对象名；说明边界；真实结构 CAD 测试；后续原生 SLD API 编辑 |
| 大板/大量器件导致超时或内存问题 | 达不到 10/20 分钟目标 | 几何复用/实例化/分阶段脚本、缓存、并行下载、实测优化；报告实物指标不掩盖 |
| 外部软件更新导致接口变化 | 用户升级后不可用 | 版本探测 + 能力探测 + smoke + 诊断 + 兜底；回归覆盖已测版本档案 |
| 内容/模型版权/数据来源合规 | 开源/分发风险 | 记录来源与许可，只分发有许可的资产；模型不随源码打包为自有；后续开源前审查 |
| 范围膨胀（SLD/更多 EDA/丝印实体同时推进） | 核心闭环迟迟不能验收 | 严格按 ABCD；首期只做 A（SLD 已移 B-11） |

## 18. 架构决定与留给 Phase 0 验证的事项

**已决定**（不因验证失败而静默改变，若需改变则写 ADR）：

- 模块化单体 + 端口/适配器；Python 3.11 核心 + 本地 Web UI；开放本地 API/CLI。
- 坐标/单位约定与覆盖状态/分母口径。
- `.sc` + STEP + STL + PNG + 报告为首期交付；SLD 后置。
- 内部重建采用同一模型项目/路径 + 稳定对象名 + staging 原子替换。
- 特征树选项采用 `closed_solid` 默认值，`parametric_tree` 对自有参数化件保留建模步骤。厂家 STEP 仅保留导入特征。
- 版本探测/契约自检/缓存基线策略。

**Phase 0 已定、并入实现基线**：

- SolidCraft 装配命令、命名与矩阵语义、底层放置、同路径重建、快照；采用逐实例 STEP 导入 + 稳定名称 + `matrix`。
- 专业版采用 API 结构化采集 + PnP/BOM/STEP 制造导出；不依赖 IPC-2581C；文件通过 invoke 返回内容写回（权限受限）。尚需真实工程补测。
- 通用包最小解析器通过合成样例并可复用读取 EDA PnP/BOM；成熟 Gerber/Excellon 库选型留 Phase 1（gerbonara 暂因安装解析超时未采用）。

**仍留给后续阶段验证**：

- 真实复杂器件 STEP 的性能与轻量化、STL/STEP 导出质量选项、丝印二维展示层的可行实现。
- 真实工程（`open --path`）中的底层旋转/镜像、安装孔/槽图元与板框圆弧；嘉立创EDA标准版导出组合。
- 联网资料来源与解析的边界（先做可控来源，再扩展）；SLD 后置。
