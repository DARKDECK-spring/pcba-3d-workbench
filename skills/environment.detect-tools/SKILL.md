# 本机工具探测

| 字段 | 内容 |
|---|---|
| id | `environment.detect-tools` |
| name | 本机工具探测 |
| level | L1 |
| version | 0.1.0 |
| status | experimental |
| owner | PCBA 3D Workbench |
| depends_on | SolidCraft CLI、EasyEDA Pro 路径发现、Windows 只读版本资源 |

## 输入与输出

- 输入为工作区目录、可选 run_smoke、settings.json 路径配置。
- 输出为四项工具的路径、版本、状态，SolidCraft 版本变化标记和自检摘要。

## 确定性处理与失败策略

doctor.detect_environment 只读枚举路径和文件元数据。按请求在临时目录执行 SolidCraft 开孔板契约，核对体积、封闭性、导出和 PNG。缺失返回 not_detected，契约失败返回 incompatible，保留上次成功版本。 不调用大模型，不改变器件来源或校验状态。边界见 ADR-0005。

## 验收样例

使用 `tests/test_wave1_core.py` 与 `evals/cases/phase1-demo`。test_doctor_smoke_and_version_change 覆盖实际自检与升级失败，test_metadata_only_and_missing_tools 验证元数据路径不运行 GUI。

## 变更记录

2026-12-30 v0.1.0 首次实现。
