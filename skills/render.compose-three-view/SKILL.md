# 第一角投影拼版

| 字段 | 内容 |
|---|---|
| id | `render.compose-three-view` |
| name | 第一角投影拼版 |
| level | L1 |
| version | 0.1.0 |
| status | experimental |
| owner | PCBA 3D Workbench |
| depends_on | Python 标准库 struct、zlib |

## 输入与输出

- 输入为front/top/left 同尺度 8 位非交错 RGB 或 RGBA PNG、输出路径、标题、副标题与说明行。
- 输出为带视图框、文字、分隔线和 iTXt 的 RGB PNG。

## 确定性处理与失败策略

renders.compose_three_view_sheet 按行反滤波和采样裁边，主视右侧放左视、下方放俯视，保持源像素比例。损坏或无前景时抛 WorkbenchError，阻止发布。 不调用大模型，不改变器件来源或校验状态。边界见 ADR-0005。

## 验收样例

使用 `tests/test_wave1_core.py` 与 `evals/cases/phase1-demo`。test_png_rgb_crop_and_sheet 验证合成色块像素数，test_six_images_layers_and_silkscreen 检查真实快照拼版可解码。

## 变更记录

2026-12-30 v0.1.0 首次实现。
