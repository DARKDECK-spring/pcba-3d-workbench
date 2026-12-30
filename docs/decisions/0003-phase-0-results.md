# ADR-0003：Phase 0 技术验证结论与首期实现选择

- 日期：2026-12-23
- 状态：已接受（基于本机实测）
- 证据：`../07-phase-0-report.md` 及各证据目录

## 背景

架构 Phase 0 要求在不写大段生产代码前验证 SolidCraft 0.44.1 的装配/命名/保存/导出/重建、嘉立创EDA专业版 4.1.100 的 CLI/bridge 数据读取，以及通用交换包最小解析链。

## 实测结论

1. **SolidCraft**：`file.insert_step` + `name` + 3×4 `matrix` 完成器件装配；40×30×1.6 板 + 2×Ø3.1 孔体积/包围盒正确；顶视图 +90° 逆时针与底层 Rx(180) 放置经非对称连接器/包围盒验证；同一 `model.sc` 路径可覆盖重建，稳定组件名保留，数字 ID 不稳定；`.sc`→STEP/STL/PNG 正常；300 个简单器件 1.1 s。详见报告 §1。
2. **EasyEDA Pro 4.1.100**：`open --headless true` + `invoke --code-file` 可读器件/板框/叠层；坐标 unit=mil（×0.0254→mm），PnP CSV mm 与 API 一致；`getPickAndPlaceFile`、`getBomFile`、`get3DFile` 能导出有效数据/文件，STEP 能被 SolidCraft 读回；`getIpc2581CFile` 返回 2 字节不可用；`saveFileToFileSystem` 无外部交互权限；`deleteProject` 对临时工程返回 false，遗留一个测试工程。详见报告 §2。
3. **通用包**：Gerber 线性板框 + Excellon 钻孔 + CSV BOM/坐标的合成样例解析出 100×100 mm 板、4×Ø3.1 孔、5 个应建模实例并正确排除 TP/DNP；同解析器可读取 EasyEDA 导出的 UTF-16LE TSV PnP/BOM。最小解析器不含圆弧等复杂 Gerber。详见报告 §3。

## 决策

- **SolidCraft 生成路径**：首期以 `file.insert_step`（或参数化生成后的 STEP/直接几何等价物）+ 稳定对象名 `name` + `matrix` 装配，写 staging 后原子替换当前 `.sc`。对账使用 `instance_id ↔ 对象名`，不使用数字组件 ID。
- **专业版输入路径**：首期优先通过 headless/已打开编辑器 `invoke` 读取结构化板框/叠层/器件数据，并调用 `getPickAndPlaceFile`/`getBomFile`/`get3DFile` 输出参考/兜底资料；文件内容经 invoke 返回字节写入工作区。**不依赖 IPC-2581C**。真实工程 `open --path`、底层真实样例、安装孔图元需在 Phase 2 补充验证。
- **通用包路径**：保留本轮零依赖最小解析器作为 Phase 0 验证资产；Phase 1 正式实现优先评估成熟 Gerber/Excellon 解析库（gerbonara 等，先解决安装解析超时），在其上实现真实导出文件回归；最小解析器不直接当作生产级。
- **丝印**：首期不进入结构 STEP/STL 实体；先作为 UI 可选展示层/渲染可选层，报告标注其未进入结构几何；SolidCraft 原生 2D 标记后续再做。
- **测试隔离**：后续涉及嘉立创EDA的测试使用专用测试账号/明确可删除的本地工程；不再在用户工作区随意创建工程。临时工程 `PCBA3D-WB-Phase0-Spike-1798001455379` 需用户在 EDA 工作区可见时手动删除。
- **PNG 渲染**：首期用 `snapshot`（等轴/俯视等）即可；高保真 `render` 作后续增强。

## 后果

- Phase 1 可直接实现核心竖切，无需再等待工具链可行性。
- 剩余不确定性集中在真实工程数据、标准版、真实厂家 STEP 性能/简化和 SLD；这些不阻塞先做通用包 + 参数化模型 + SolidCraft 的竖切。
- 依赖安装解析在受限网络下可能耗时异常；Phase 1 引入依赖前需先做轻量安装验证并锁版本，不把网络问题误判为库不可用。
