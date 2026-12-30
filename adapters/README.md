# adapters/ — L0 外部连接器

## 已实现（Phase 1，experimental）

| Adapter | 能力卡 | 实现 |
|---|---|---|
| `kicad-pcb` | [ADAPTER.md](kicad-pcb/ADAPTER.md) | `src/pcba_workbench/adapters/kicad_pcb.py` |
| `solidworks-com` | [ADAPTER.md](solidworks-com/ADAPTER.md) | `src/pcba_workbench/adapters/solidworks_com.py` |
| `exchange-package` | [ADAPTER.md](exchange-package/ADAPTER.md) | `src/pcba_workbench/adapters/exchange_package.py`（通用交换包 → DesignSnapshot） |
| `solidcraft-cli` | [ADAPTER.md](solidcraft-cli/ADAPTER.md) | `src/pcba_workbench/adapters/solidcraft_cli.py`（已验证的 SolidCraft 0.44.1 命令面） |
| `easyeda-pro` | [ADAPTER.md](easyeda-pro/ADAPTER.md) | `src/pcba_workbench/adapters/easyeda_pro.py` + `easyeda_pro_collect.js`（Phase 2 首片：真实 PCB3 采集/规范化已验证；自动 headless 编排仍实验性） |

## 后续（尚未实现）

- `easyeda-standard`：待安装/导出样例验证。
- 其他原生 EDA 适配器（Altium、Eagle、Cadence、PADS 等）后续按优先级加入。
- 联网数据来源/模型检索：尚未实现，Phase 1 全部为参数化近似；所有生成件标 `approx_unverified`。
