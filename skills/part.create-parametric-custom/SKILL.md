# part.create-parametric-custom 自定义名义外形

L1 · 0.1.0 · experimental · `src/pcba_workbench/custom_models.py` · 依赖 L0 solidcraft-cli

- 输入为模板名、参数对象（单位 mm，针数为整数）、可选身份、来源、确认布尔值、项目和实例 ID。参数表以 `PARAMETRIC_TEMPLATES` 为准。
- 按模板计算名义外形，生成 SolidCraft 命令，输出 SC 和 STEP，读回测量全部封闭体与总包络。无效参数、实体缺失、确认时超差或无效项目绑定阻止入库，修正后可重试。
- 默认 sourced_unverified。提供来源并显式确认后，要求三轴误差均 ≤0.1 mm。证据含 nominal_size_mm、measured_size_mm、各轴误差、工具版本和摘要。简化外形不证明原点、针脚排列或厂家公差。
- 输出为清单，工件位于 `cache/custom_models/<model_key>/v1/`。使用已有 STEP 绑定选择器。无封装和项目时仅入库。
- 验收见 [evals](../../evals/README.md) 的 MODULE 与 ROUND、`tests/test_wave7_pro_features.py` 的五模板和失败用例。
