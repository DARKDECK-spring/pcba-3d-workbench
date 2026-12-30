# Skill 分层与治理规范 v0.1

> Wave 7 保持现有层级。新增 L0 kicad-pcb、solidworks-com 和 L1 part.create-parametric-custom。L1 part.bind-step 共用实测、证据与绑定逻辑。批量请求由 JobManager 串行调用既有流程。详见 [ADR-0008](decisions/0008-wave7.md)。

- 状态：初始规则，已作为后续工作台制作的基础方法；允许在实践中迭代。
- 目标：让能力边界清楚、可复用、可测试、可替换，不因接入了某个模型或某个 Agent 而把核心能力锁死。

## 1. 总体结构：一个工作台、四层能力

```text
PCBA 3D Workbench（产品/交互工作台）
└── Workflow（L3，端到端流程）
    └── Composite Skill（L2，子交付流程片段）
        └── Atomic Skill（L1，单一确定性能力）
            └── Adapter（L0，外部系统连接器）
```

横切资源（不是 Skill 层级）：

- `knowledge/`：器件/封装规则、简化规则、厂家数据映射、参数模板等知识资料。
- `evals/`：基准工程、期望结果、度量脚本、回归测试。
- `artifacts/`：实际生成的交付物和中间产物（按需创建，不与源代码混放）。

### 为什么要分层

- **Adapter 只处理“怎么和外部系统说话”**，例如读取嘉立创工程、调用 SolidCraft、下载文件；它不决定业务该做什么。
- **Atomic Skill 是最小可测试单元**，一次只完成一件确定的事，能被不同流程复用。
- **Composite Skill 固定一类子交付的步骤**，例如“把整板装起来”；内部调用 Atomic Skill，方便独立演进。
- **Workflow 对应用户真正要的结果**，包含阶段、检查点、人工审核入口、失败恢复与交付清单。
- 分层看的是**职责和复用边界**，不是代码行数、难度或“高级/低级”。一个很复杂的几何算法仍可以是 L1；一个步骤很少但需要跨多个能力的流程可以是 L2。

## 2. 各层定义与判定规则

### L0 — Adapter（适配器）

- **职责**：封装一个外部系统或基础资源的访问方式；做协议转换、认证、重试、错误归一化、数据落地。
- **不是**：不做业务判断，不负责决定“应该生成哪个元件”，不编排整套建模流程。
- **位置**：`adapters/<system>/`。
- **示例**：`adapters/easyeda-pro/`、`adapters/solidcraft/`、`adapters/file-io/`、`adapters/web-fetch/`、`adapters/render/`。
- **判定问题**：如果换一个 EDA 或 CAD，这个模块是否整体被替换？如果是，通常是 Adapter。

### L1 — Atomic Skill（原子 Skill）

- **职责**：输入明确 → 执行单一确定性操作 → 输出明确并可验收；可被任意 L2/L3 复用。
- **要求**：纯核心逻辑不依赖界面；不直接依赖某个具体 Agent；有输入/输出 schema、失败策略、验收检查和测试样例。
- **位置**：`skills/<skill-id>/`。
- **示例**：`board.extract-outline`、`design.parse-placements`、`part.resolve-manufacturer-model`、`part.generate-from-params`、`model.cache-put`、`assembly.place-instance`、`assembly.transform-to-board-frame`、`validate.key-dimensions`、`export.step`、`diff.compare-revision`。
- **判定问题**：它能否被另一个完全不同的流程直接调用？能否用一组固定输入独立测试通过/失败？

### L2 — Composite Skill（组合 Skill）

- **职责**：为完成一个可命名的子交付，按相对固定的顺序组合多个 L1/L0；可以包含分支、重试和局部校验，但不拥有整个用户体验。
- **位置**：`skills/<skill-id>/`。
- **示例**：`assembly.build-board`（解析 → 取模 → 近似 → 放置 → 归一化）、`library.resolve-missing-models`、`assembly.rebuild-in-place`、`release.build-validation-report`。
- **判定问题**：它产出的东西是否是一个“子交付物/中间成果”，而不是用户发起的完整任务？它是否明显由多个 L1 组成？

### L3 — Workflow（工作流）

- **职责**：对应用户/调用方发起的一条端到端任务；定义阶段、入口/出口、人工审核或修正点、取消/恢复、交付清单与验收门槛。
- **位置**：`workflows/<workflow-id>/`。
- **示例**：`workflows/generate-pcba/`（PCB 输入 → 可交付 3D 包）、`workflows/rebuild-pcba/`（改版 → 原模型更新 + 差异）、`workflows/import-manufacturer-part/`（厂家资料 → 可信模型 → 入库）、`workflows/export-review-package/`。
- **判定问题**：它是否由用户/外部调用方直接发起？是否需要一个完整的开始到交付的生命周期和人工关卡？

### 不是 Skill 的东西

| 内容 | 正确归属 |
|---|---|
| 器件参数表、厂家料号映射、简化规则、封装生成规则 | `knowledge/` |
| 测试工程、黄金尺寸、回归用例 | `evals/` |
| 界面组件、页面、交互状态 | 后续的 UI 层目录 |
| Agent 的角色提示词、模型调用配置 | 后续的 Agent/宿主集成层，不能成为核心前提 |
| 一次性脚本 | 先放明确目录；转正必须升级为有卡的 Skill 或 Workflow |

## 3. 分层边界示例

| 能力 | 层级 | 理由 |
|---|---|---|
| 读取嘉立创EDA专业版工程并转换为内部数据 | Adapter + 解析 L1 | 通信/格式转换在 Adapter，业务解析在 L1 |
| 从 PCB 数据提取板框、安装孔和板厚 | L1 `board.extract-structure` | 单一、确定性、可独立验收 |
| 从 BOM/坐标/设计数据得到器件实例及稳定身份 | L1 `design.build-instance-index` | 服务后续所有流程 |
| 确定某个器件用哪个厂家模型，查缓存/联网/手册 | L1 `part.resolve-manufacturer-model` | 输入一个器件身份，输出带来源的模型或缺口 |
| 根据尺寸参数生成一个 0603 电阻本体 | L1 `part.generate-parametric`（按型号规则） | 族级生成器；具体参数来自 knowledge |
| 批量解决整板缺失模型并生成近似、标注未校验 | L2 `library.resolve-missing-models` | 组合查询、缓存、生成、标注、报告 |
| 把全部器件按 XY/旋转/层装到板上并做坐标归一化 | L2 `assembly.build-board` | 一个明确子交付“整板装配” |
| 改版后对账、保留未变项、替换变化项、输出差异并原地保存 | L2 `assembly.rebuild-in-place` | 子交付“原模型更新 + 差异” |
| 从导入 PCB 到输出 SolidCraft/STEP/STL/SLD/报告/渲染图 | L3 `generate-pcba` | 端到端用户任务 |
| 修改模型后重新生成并验证 | L3 `rebuild-pcba` | 端到端用户任务 |

**何时升级/降级层级**

- L1 的逻辑开始包含“为完成某个子交付做的多步编排” → 拆成 L2；其中的每一步仍保留为 L1。
- L2 开始直接面向用户、拥有完整生命周期和审核关卡 → 上升为 L3。
- 某段流程被多个 Workflow 以完全相同语义复用 → 下沉为 L2 或 L1。
- 一个 L1 实际上只是转发外部 API、没有业务判定 → 归为 Adapter，不再算 Skill。
- 每次调整层级都要记录理由、影响范围与迁移方式，并更新依赖它的 Workflow。

## 4. 命名与 ID

- 统一小写 kebab-case，`域.动作-对象`。L1 建议用动词开头，L2/L3 用结果导向。
- 例：
  - L1：`board.extract-structure`、`part.resolve-model`、`part.generate-parametric`、`assembly.place-instance`、`export.step`、`diff.compare-revisions`、`validate.key-dimensions`
  - L2：`assembly.build-board`、`assembly.rebuild-in-place`、`library.resolve-missing-models`
  - L3：`generate-pcba`、`rebuild-pcba`
- 一个 Skill 目录只放一个 Skill 的实现和 Skill Card；多语言/多模块实现可以放在该目录内部，但对外 ID 不变。

## 5. 必填 Skill Card

每个 L1/L2 Skill 必须有 `SKILL.md`（或同目录下列出的 `skill.yaml` + 文档），至少包含以下字段；模板见 `docs/templates/skill-card.md`。

| 字段 | 说明 |
|---|---|
| id / name | 唯一 ID 与可读名称 |
| level | L1 或 L2；L0/L3 用各自模板 |
| version | 语义化版本 `MAJOR.MINOR.PATCH` |
| status | draft / experimental / stable / deprecated |
| purpose | 一句话说明解决什么问题；不做什么 |
| inputs | 输入字段、类型、单位、必填性、schema 引用 |
| outputs | 输出字段、类型、单位、schema 引用 |
| dependencies | 依赖的 Adapters、L1/L2、知识版本；禁止循环依赖 |
| procedure | 确定性步骤/算法/几何规则；歧义时如何失败或降级 |
| provenance | 输入来源、模型来源、校验状态如何在输出中传递 |
| failure policy | 失败类型、是否可重试、是否降级为未校验近似、是否阻塞整体 |
| acceptance checks | 可执行的验收条件（尺寸、位置、朝向、完整性、性能等） |
| test fixtures | 指向 `evals/` 的具体用例及期望结果 |
| limits | 已知不支持的封装/板型/输入；精确简化边界 |
| observability | 运行记录的指标与产物位置（不要求审批留痕） |

**没有测试样例或验收检查的 Skill 不得标记为 `stable`。**

## 6. Workflow Card 必填项

模板见 `docs/templates/workflow-card.md`。至少包含：

- 触发方式（界面按钮/CLI/API）、输入、前置条件
- 阶段划分及每阶段调用的 L2/L1/Adapter
- 哪些步骤全自动，哪些需要用户审核/修改（例如图层、缺件策略、最终确认）
- 失败、取消、重试、部分成功时的处理
- 交付物与验收门槛（覆盖率、关键尺寸误差、耗时等）
- 对数版/历史与差异输出的约定

## 7. 版本、兼容与演进规则

1. **语义化版本**：破坏输入/输出/行为兼容 → MAJOR；向后兼容新增能力/字段 → MINOR；修复缺陷不改契约 → PATCH。
2. **契约优先**：Skill 的输入/输出 schema 是跨层契约；Workflow 只通过契约调用，不依赖内部实现细节。
3. **弃用流程**：标记 `deprecated` → 写明替代品与迁移方式 → 保留至少一个迭代周期并在 `CHANGELOG.md` 记录 → 再移除。
4. **变更同步**：Skill 契约或层级变化必须同步更新：其 Skill Card、依赖它的 Workflow、`evals/`、`docs/02-abcd-scope.md` 中对应状态、`CHANGELOG.md`。
5. **评测驱动**：每次修复“用户反馈的模型错误”，都要转化为一个可复跑的测试用例（输入、错误现象、期望、验收），防止回归。
6. **分层重构**：允许随实践优化分层；重构只改变职责归属，不改变用户可见语义，除非另行确认。重构前后跑同一组基准，覆盖率、精度、耗时不得无说明下降。
7. **Agent 中立**：Skill/Workflow 不允许把“必须由 DSH/Gemini/GPT 某一家来执行”写进核心契约；模型调用属于可替换的策略/配置。

## 8. 确定性边界与 AI 使用规则

| 可以做 | 不可以做 |
|---|---|
| 大模型读资料、给候选匹配、解释不确定性、生成调用计划、总结报告 | 大模型凭印象给出精确尺寸、孔径、角度、坐标来完成建模 |
| 用大模型帮助从数据手册描述中定位候选参数，再由确定性解析/校验确认 | 用“看着像”的生成式网格替代厂家 STEP 且仍标为已校验 |
| 用工作流状态机决定下一步、向用户提问 | 跳过尺寸校验、绕过失败策略、静默把近似件计入已校验覆盖率 |

原则：**能算的算，能测的测，模型只做它擅长的判断与沟通。**

## 9. 典型端到端流程（首版目标）

### 9.1 `generate-pcba`（生成）

1. 用户导入设计（嘉立创EDA专业版或通用交换包）。
2. 解析板框/孔/板厚/器件实例/层/坐标/旋转（L1）。
3. 解析/获取每个器件的厂家模型或参数：缓存命中 → 复用；否则查资料并导入 STEP 或生成参数化近似（L1/L2）。
4. 对缺失模型自动近似并标“未校验”（L2）。
5. 按图层选择生成板、器件、伸出引脚、端口、可选展示层（L1/L2）。
6. 以板几何中心归一化、装配、检查（L2）。
7. 导出 SolidCraft 原生/STEP/STL/SolidWorks `.sldprt/.sldasm`/渲染图，输出覆盖率、校验报告、缺失/未校验清单（L2/L3）。
8. 人审核结果；问题反馈转化为修正项和测试用例。

### 9.2 `rebuild-pcba`（原地重建）

1. 读取旧模型对应的基线（器件实例身份、模型绑定、坐标、图层设置、临时手动覆盖及其标记）。
2. 读取新版本设计，生成新的设计快照。
3. 对账：新增、删除、移动、旋转、换层、换型、板框/孔变化。
4. 未变项保留原模型对象身份/关联；所有器件的位置/旋转以新 PCB 为准；工作台内的临时手动移动/旋转覆盖**不保留**并列入被丢弃清单。
5. 变化项按既定身份规则更新或替换并标状态；在原模型上应用更新，不静默新建模型。
6. 失败/冲突显式报告；输出差异清单、被丢弃的手动覆盖清单与重建后报告。

## 10. 目录约定

```text
PCBA 3D Workbench/
├── AGENTS.md
├── README.md
├── CHANGELOG.md
├── docs/
│   ├── 01-requirements-baseline.md
│   ├── 02-abcd-scope.md
│   ├── 03-skill-taxonomy.md
│   ├── 04-open-questions.md
│   ├── decisions/              # 需要时创建：架构/分层决策记录
│   └── templates/
│       ├── skill-card.md
│       ├── workflow-card.md
│       └── adapter-card.md
├── adapters/<adapter-id>/      # L0
├── skills/<skill-id>/          # L1 / L2
├── workflows/<workflow-id>/    # L3
├── knowledge/                  # 规则、参数表、来源映射
├── evals/                      # 基准工程、期望、评测脚本
└── artifacts/                  # 后续按需创建：运行产物
```

## 11. 分层规则的迭代方式

Wave 3 的 HTTP、队列、场景清单与窗口属于应用服务和界面。复用已有 L0–L3 能力及几何变换，未改变 Skill 层级和契约。见 ADR-0007。

Wave 2 延用分层。L0 easyeda-std 与 exchange-package 读取离线文件。L1 part.bind-step、model.manage-cache 负责独立入库校验与缓存维护。L2 library.resolve-models 根据绑定调用 L1。L3 在重建时保留实例绑定，参见 ADR-0006。

Wave 1 保留现有层级。L1 `render.compose-three-view` 聚合三个同尺度视图，L1 `environment.detect-tools` 只读探测并按请求调用 L0 做最小契约自检。L2 装配使用可见实例，L3 在成功发布后处理临时覆盖。见 ADR-0005。

- 本文件是“当前规则”，不是不可改的教条；每一次真实制作中发现的边界问题，应记录并据此优化。
- 调整流程：提出变更 → 写明原因与影响 → 更新本文件与模板 → 更新受影响的 Skill/Workflow 卡 → 跑评测 → 记 `CHANGELOG.md`。重大结构变化另写决策记录。
- 任何新的 Skill 在创建前先回答：它是哪一层？为什么不能放在相邻层？复用它的上游是谁？验收如何证明？答不上来就先不要落地。
