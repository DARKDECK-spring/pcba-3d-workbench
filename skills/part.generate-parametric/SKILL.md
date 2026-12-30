# Skill Card：`part.generate-parametric`

| 字段 | 内容 |
|---|---|
| id | `part.generate-parametric` |
| level | L1 |
| version | 0.5.0 |
| status | experimental |
| implementation | `src/pcba_workbench/model_library.py` → `part_script` / `expected_bbox` / `get_or_create` |
| depends_on | `solidcraft-cli`（L0）、`knowledge/parametric_families.json@1.4.0` |

## 目的

**Wave 2 · 0.5.0**　扩充 1206、1210、2512。新增 QFP、BGA、贴片晶振的尺寸包络，TO 系列、轻触开关（主体与按键）、双排针和端子。TO-220 与排针、端子按针数检查板下引脚及体数。参数化状态固定为 approx_unverified。 旧版 0.4.0 已由本版替代。新增验收见 `tests/test_wave2_models_inputs.py`。

按 `Resolution` 生成一个参数化近似零件（SolidCraft 脚本 → `part.sc` + `part.step`），校验几何与配方一致，并落入按 `model_key` 归一化的轻量缓存；同 key 同版本直接复用。

## 输入 → 输出

- 输入：`Resolution`（仅支持 `status=approx_unverified`、`source_kind=parametric_approximation`）。
- 输出：`(manifest, cache_hit)`；manifest 包含 model_key/model_version、family、params、expected/actual bbox、body_count、closed、volume、files、status、source、tool 版本、生成时间、validation 说明。

## 几何规则（当前族）

- `chip`：Body + TermA + TermB 三个不重叠体，锚点居中、底面 Z=0；高度随 R/C 与知识库。
- `qfn`（默认高 0.9）/`soic`（1.55）/`sot223`（1.6）/`smd_diode`（2.3）/`inductor_smd`（4.0）：单个封闭长方体，长宽取自 footprint；默认高度来自知识库，均标注在 reason（高度未验证）。
- `smd_cap`：单圆柱（solid.cylinder），直径来自 BD，默认高 5.4 mm。
- `pin_header`（v0.4.0）：单排塑胶体（长 = 针数×间距+0.5、宽 2.50、塑高 8.5 或 2.54）+ 每针一个**方盒引脚**（F/L：1.6×0.4 扁针；M：0.64×0.64 方针，均向下 3.0 mm）；体数 = 1+针数。改用盒体后整板 STL 从 43.5 MB 降到 3.50 MB。
- `xh_connector`（长=针数×间距+2.5、宽 5.71、高 7.0 mm）与 `xt30`（10×8×10 mm 名义）：单长方体包络。
- `slide_switch`（v0.4.0）：Housing 12.7×6.7×5.2（z=3.3..8.5）+ Actuator 3.6×2.0（z=8.5..12.5）+ 3 根 0.8×0.8 引脚（x=−4.8/0/+4.8，z=−5.0 起）；共 5 体。
- `usb_c`：主体 + 朝 +X 的简化 Collar，共 2 体；非封装校准尺寸。
- 全部结果写入 `workspace/cache/models/<model_key>/v1/`：`manifest.json`、`part.json`、`part.sc`、`part.step`、`part.run.json`、`part.eval.json`。

## 确定性校验

生成后调用 SolidCraft `eval`：体数量等于配方、全部 `closed`、所有体并集 bbox 与配方期望误差 ≤ 0.05 mm；否则不写 manifest、抛 `ModelResolveError`。

## 来源/状态

- 所有生成结果保持 `approx_unverified`；缓存复用时返回 `cache_hit=true`，不改变状态。
- 配方版本 `RECIPE_VERSION=1`；知识版本/参数计入 `model_key`，修改尺寸会自动成为新 key。

## 失败策略

- 缓存目录损坏/不匹配 → 只清理本缓存条目的 `v1` 后重建；SolidCraft 失败、非封闭体、bbox 不符 → 抛 `ModelResolveError`（上层会转成缺失并阻止不合格发布）。

## 验收与测试

- `tests/test_end_to_end.py`：首次生成 created=4/hit=1；改版重建 hit=5/created=0；缓存内 `.sc`/`.step` 可被 SolidCraft 再次读回；零件体数/封闭/bbox 经校验。
- 不参与“已校验覆盖”；不作为 ±0.1 mm/±0.5° 门槛的通过依据。
- v0.2.0 新增 6 个真实封装族（LED0603、SOIC-8、SOT-223、SMC、IND-SMD、CAP-SMD BD5.0）已分别通过 SolidCraft 生成烟雾测试（体数/封闭/bbox 正确）；它们尚未在整板 PCB3 装配中实跑，也尚未与厂家尺寸核对。
- v0.4.0 真实 PCB3 原地重建：60 个近似件（含排针 12、U4 开关）、**237 个封闭体**、耗时 7.35 s、STL 3.50 MB；仍全部 `approx_unverified`，缺 U11/U23。
