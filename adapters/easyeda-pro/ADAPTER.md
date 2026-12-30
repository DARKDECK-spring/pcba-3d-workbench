# Adapter Card：`easyeda-pro`

| 字段 | 内容 |
|---|---|
| id | `easyeda-pro` |
| level | L0 |
| system | 嘉立创EDA专业版（EasyEDA Pro） |
| version | 0.2.0（Phase 2 首片） |
| status | experimental |
| tested_against | 4.1.100（真实工程 PCB3 测试副本，2026-12-23） |
| implementation | `src/pcba_workbench/adapters/easyeda_pro.py`、`easyeda_pro_collect.js` |
| depends_on | 已安装的 `lceda-pro.exe`（默认 `D:\WORK\Electric\嘉立创专业版\lceda-pro\lceda-pro.exe`，可用 `PCBA_WORKBENCH_LCEDA_PRO` / `--lceda-pro` 指定） |

## 职责

1. **采集**（在专用/测试 headless 会话中）：通过 `eda.pcb_PrimitiveComponent.getAll()`、`pcb_PrimitivePolyline/Line/Arc.getAll()`、`pcb_Layer.getStackup()` 等只读 API 返回原始 EDA 数据和当前 PCB 信息。
2. **规范化**：`normalize_raw(raw, drill_file)` → `DesignSnapshot`（mm、板中心原点）。
   - 单位：API 器件 x/y 为 mil，×0.0254 → mm；PnP 的 mm 与之一致；叠层单位按 `stackup.unit` 换算。
   - 板框：当前支持单条 `outlinePolylines` 的 `["R", x, y, w, h, rot, radius]`（rot=0）；物理范围为 x∈[x,x+w]，y∈[−(y+h),−y]（真实 PCB3 校准），板中心即外接矩形中心。圆角矩形自动写入 `outline_kind=rounded_rectangle` 与 `corner_radius_mm`。多折线/直线/圆弧暂拒绝，不猜。
   - 器件：实例 ID 优先 `uniqueId`，否则位号；位号另存为 `refdes`。层 1=top、2=bottom；`addIntoBom=false` 写入排除项 `not_in_bom`。厂家/供应商料号缺失写告警并将 `identity_complete=false`。
   - 安装孔：可选 Excellon 钻孔文件；仅将直径 ≥2.5 mm 的圆孔作为板级安装孔纳入（真实板 4×Ø3.1）；G85 槽孔通过 `ignore_slots` 跳过并告警。其余元件孔/过孔尚未建模。
3. **会话编排（实验性）**：`open_headless_session` / `bootstrap_project_pcb` / `collect_project` 提供自动无头流程，但本机 4.1.100 上由 Python 启动 headless 仍不稳定；当前验证过的正式入口为“已准备专用会话/已采集 raw 文件 + `collect-eda --raw-file` 规范化”，不得针对用户正在编辑的窗口运行。`--session <专用会话>` 入口保留给已准备好的专用会话。

## CLI

```powershell
pcba-workbench collect-eda --raw-file <eda-raw.json> --drill-file <PTH.DRL> --output-dir <dir>
```

输出 `eda-raw.json` 与 `design.json`。`--raw-file` 也接受保存的 invoke 封装（带 `value` 字段时自动展开）。

## 已在真实 PCB3 验证

- 原始采集：62 实例（61 top / 1 bottom，bottom U11 rotation=270）；18 封装；全部 addIntoBom；全部有 3D 模型元数据；H2/H3 缺 manufacturerId，U23 缺 manufacturerId/supplierId（4 条告警含钻孔启发式）。
- 规范化：80×80 mm 圆角 R4、厚 1.600048 mm、4 个 Ø3.1 安装孔在 (±36,±36) mm；CN1 居中后 (−25.649,+31.872) mm；U11 底层。详细见 `docs/09-real-board-test-kit.md` 与 `workspace/test_inputs/2027-backup/pcb3-eda-collected/design.json`。
- 单位测试：`tests/test_easyeda_adapter.py`（合成原始数据）；真实数据人工运行并记录。

## 已知限制

- 真实项目仅验证了 PCB3 一块板（4.1.100）；其他板/版本需要重新验证。Y 约定是经验规则，待更多真实样本确认。
- 只支持单圆角/普通矩形板框；其他轮廓需扩展。安装孔为钻孔启发式；尚未从 EDA API 直接提取 NPTH/PTH 孔/槽。
- 尚未使用 PnP/BOM 进行自动交叉校验；尚未提取每器件的 3D 模型实体或做厂家验证。
- 自动启动 headless 会话待加固；测试副本/原件不会自动同步回原工程。
- 不写入 EDA 工程（只读采集）；不会保存修改，不会自动关闭用户会话。
