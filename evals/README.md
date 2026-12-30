# evals/ — 基准工程、期望与验收脚本

## 当前内容

- Wave 7 合成夹具见 `tests/test_wave7_pro_features.py`。MODULE 的 28 × 12 mm 双排子板预期 22 个封闭体、总高度 8.6 mm。ROUND 的 60 × 40 mm 板预期 R2、两个安装孔、两项纳入 BOM，项目绑定后已校验覆盖率 50%。另测 KiCad 6/7 片式封装、批次进度和模拟 COM 导出。

- `tests/test_wave2_models_inputs.py` 在临时工作区创建合成 STEP、标准版 JSON 和 ZIP。复用 input_v1/v2 检查 R1 绑定、20% 已校验覆盖、重建、0.11 mm 失败路径和缓存保护。所有名义尺寸仅供测试。

- `cases/phase1-demo/input_v1/`：合成通用交换包：100×100×1.6 mm 板、4×Ø3.1 mm 孔、U1（LQFN-56）、R1（R0402）、C1（C0402）、C2（C0402，底层）、J1（USB-C-16P）；排除 TP1（测试点）与 R99（DNP）。**为验证链路用的合成数据，不是厂家验证基准。**
- `cases/phase1-demo/input_v2/`：改版输入：R1 移到 (−24,12) 并旋转至 270°、C2 删除、R2 新增、板厚 1.8 mm、一个安装孔移动 (0,−6) mm、U1/C1/J1 不变；TP1 仍在，R99 移除。
- 自动化验收（真实调用本机 SolidCraft 0.44.1）：
  - `tests/test_wave1_core.py` 用 input_v1/v2 核对图层、临时偏移、重建和历史。关闭底层后应有 10 个封闭体，BOM 分母仍为 5，已校验覆盖 0%。另测自检、五快照及拼版、脚本重放与 3MF。
  - `tests/test_exchange_parser.py` — 输入解析与排除项；
  - `tests/test_geometry.py` — 变换/命名/板脚本数学；
  - `tests/test_end_to_end.py` — 生成 → 重建全链路、缓存、差异、校验、失败不发布、历史备份、稳定路径/身份。

运行：
```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -t . -v
```

## 尚待补充

真实嘉立创EDA工程样例（脱敏）、嘉立创EDA标准版导出样例、真实厂家 STEP 器件与尺寸期望、用户反馈形成的回归夹具。Phase 0 工具链验证证据仍保留在 `workspace/spikes/`（见 `docs/07-phase-0-report.md`）。
