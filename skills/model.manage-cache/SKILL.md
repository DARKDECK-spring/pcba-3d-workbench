# model.manage-cache

L1 · 0.1.0 · experimental · 依赖本地文件系统和 STEP 清单，实现在 `src/pcba_workbench/model_library.py`。

- 输入为工作区路径和可选模型键。list_cached_models 汇总两种缓存。inspect_cached_model 返回指定清单。list_parametric_families 接收知识 JSON 路径，返回带版本的封装规则。
- delete_cached_model 核实路径、版本和引用，返回删除的字节数。purge_unused_cache 仅清理未引用的参数化 v1，返回 deleted_count、freed_bytes。
- 无法读取基线、路径越界、指定模型仍被引用时抛 ModelResolveError。批量清理保护项目与历史基线，始终保留厂家 STEP。
- 验收见 `tests/test_wave2_models_inputs.py` 的 test_cache_inspect_delete_and_purge。
