# workflows/ — L3 端到端 Workflow

## 当前已实现（Phase 1，experimental）

| Workflow | 入口 | 能力卡 |
|---|---|---|
| `generate-pcba` | `pcba-workbench generate --project <name> --input <dir>` | [WORKFLOW.md](generate-pcba/WORKFLOW.md) |
| `rebuild-pcba` | `pcba-workbench rebuild --project <name> --input <dir>` | [WORKFLOW.md](rebuild-pcba/WORKFLOW.md) |

Phase 1 使用通用交换包 + 参数化近似 + SolidCraft CLI，已能生成 `.sc`/STEP/STL/PNG/报告并原地重建；嘉立创EDA专业版/标准版输入、更多参数化器件族、厂家 STEP 与 UI 将在后续阶段加入。规则见 `../docs/03-skill-taxonomy.md`。
