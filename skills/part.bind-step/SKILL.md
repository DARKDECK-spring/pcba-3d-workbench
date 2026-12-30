# part.bind-step

L1 · 0.2.0 · experimental · 依赖 L0 solidcraft-cli，实现在 `src/pcba_workbench/custom_models.py`。替代 0.1.0，原 STEP 契约保留。

- Wave 7 与 part.create-parametric-custom 共用读回、索引和证据。定制件固定轴向，仅接受模板计算的名义总包络。复核同样要求来源及显式确认。验收见 `tests/test_wave7_pro_features.py`。

- 输入为 STEP 路径、来源、工作区身份或项目与实例 ID，可选名义尺寸和确认。输出为带模型键、实测数据、SHA256、来源和状态的 manifest。
- bind_custom_step 在临时目录测量封闭体并计算总包络。空体、开放体和非法输入抛 ModelResolveError。默认 sourced_unverified。
- verify_custom_model 重核哈希和测量记录。仅接受有限正数 L/W/H，比较原始和交换 XY 两种排列。每轴偏差 ≤0.1 mm 且确认后保存 verified 和证据，超差保留旧状态。
- list_custom_models 列出清单，unbind_custom_model 解除对应选择，保留模型。安装原点和端口需用户复核。
- 验收见 `tests/test_wave2_models_inputs.py` 的绑定、超差、哈希异常、重建与优先级用例。
