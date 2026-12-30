# Skill Card：`library.resolve-models`

| 字段 | 内容 |
|---|---|
| id | `library.resolve-models` |
| level | L2 |
| version | 0.2.0 |
| status | experimental |
| implementation | `src/pcba_workbench/pipeline.py` → `_run_and_publish` 中“models”阶段 |
| depends_on | `part.resolve-model`（L1）、`part.generate-parametric`（L1）、`solidcraft-cli`（L0） |

## 目的

**Wave 2 · 0.2.0**　按实例 ID 读取持久绑定，优先命中外部 STEP。使用 part.bind-step 提供的清单，校验哈希和封闭体记录。缓存命中沿用来源与状态，外部模型不生成 part.sc。失效的显式绑定阻止发布。 旧版 0.1.0 已由本版替代。新增验收见 `tests/test_wave2_models_inputs.py`。

对设计快照中的全部实例批量完成模型解析、参数化近似生成/缓存复用、状态标注，输出 `bindings`（每实例）与 `manifests`（可用模型）。这是 “缺模型时自动近似并标记” 的组合能力。

## 输入 → 输出

- 输入：`DesignSnapshot`、已初始化的 `ModelLibrary`。
- 输出：`bindings: dict[instance_id, ModelBinding]`、`manifests: dict[instance_id, manifest]`、缓存统计（hits/created）。

## 步骤

1. 逐实例 `resolve_instance`；`missing` 直接登记，不猜尺寸。
2. 非 missing 调用 `get_or_create` 生成/复用近似模型；成功则填 model_key/params/来源/bbox/body_count/cache_hit 等并登记 manifest。
3. `ModelResolveError` 转为 `missing` 绑定并保留原因（后续覆盖率/校验将暴露问题，不允许默默当作可用）。
4. 保持全部生成模型为 `approx_unverified`；不把近似件提升为 `verified`。

## 局部校验/失败策略

- 缺失或单件近似生成失败不会中断其余实例（可生成缺失/未校验清单），但若覆盖率低于 95% 或其它硬校验失败，pipeline 不发布会话。
- 缓存命中时仍根据解析结果校验 manifest 的 family/params/recipe/status 与文件存在性。

## 验收

- `tests/test_end_to_end.py`：v1 首次 5 个实例全部 approx，其中 1 个复用缓存；v2 5 个全部缓存命中；未知封装进 missing，总覆盖 80% 触发未发布。

## 后续

- 数据手册自动解析、联网获取与真实厂家模型实测留待后续。
