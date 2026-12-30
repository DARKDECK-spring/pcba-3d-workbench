# Wave 2 核心 v0.6.0 验收记录

2026-12-30 · Windows · Python 3.11.9 · SolidCraft 0.44.1

## 结果

原有 39 项及新增 10 项全部通过，退出码 0。测试在工作台根目录内的临时目录创建工作区。既有 Web 测试从样例只读复制夹具。没有向真实项目和备份目录写入。运行结束后检查了临时目录清理情况。

- 合成板的 R1 使用独立生成的 2 × 1 × 0.5 mm 封闭 STEP，交换 XY 校验通过后生成、重建。总覆盖 5/5，已校验 1/5（20%），其余 4 件均为 approx_unverified。verified.dimensions_and_orientation 只计 R1。该测试仅核验软件流程。
- 验证 0.1 mm、0.5° 边界。平移偏差 0.11 mm 阻止发布。角度偏差 0.51°、证据缺失、文件改变、开体、空体、名义尺寸超差均有拒绝路径。
- 知识库 1.4.0 共 20 条规则、19 种生成族。U11 和 U23 对应封装无来源时保持 missing。缓存清理保留其他项目、历史基线引用和全部自定义模型。
- ZIP、列映射、中英文表头、标准版矩形板 JSON、CLI 等均用临时合成文件测试。标准版未在本机客户端实测。未做真实厂家模型精度验收。详见 [ADR-0006](decisions/0006-wave2.md)。

## 变更文件（36 个）

- `README.md`
- `CHANGELOG.md`
- `pyproject.toml`
- `knowledge/parametric_families.json`
- `src/pcba_workbench/__init__.py`
- `src/pcba_workbench/custom_models.py`
- `src/pcba_workbench/model_library.py`
- `src/pcba_workbench/validation.py`
- `src/pcba_workbench/pipeline.py`
- `src/pcba_workbench/cli.py`
- `src/pcba_workbench/geometry.py`
- `src/pcba_workbench/diffing.py`
- `src/pcba_workbench/adapters/easyeda_std.py`
- `src/pcba_workbench/adapters/exchange_package.py`
- `tests/test_wave2_models_inputs.py`
- `evals/README.md`
- `docs/01-requirements-baseline.md`
- `docs/02-abcd-scope.md`
- `docs/03-skill-taxonomy.md`
- `docs/04-open-questions.md`
- `docs/06-architecture.md`
- `docs/decisions/0006-wave2.md`
- `docs/15-wave2-verification.md`
- `skills/part.resolve-model/SKILL.md`
- `skills/part.generate-parametric/SKILL.md`
- `skills/library.resolve-models/SKILL.md`
- `skills/validate.design-and-geometry/SKILL.md`
- `skills/assembly.build-board/SKILL.md`
- `skills/assembly.place-instance/SKILL.md`
- `skills/diff.compare-revisions/SKILL.md`
- `adapters/exchange-package/ADAPTER.md`
- `workflows/generate-pcba/WORKFLOW.md`
- `workflows/rebuild-pcba/WORKFLOW.md`
- `skills/part.bind-step/SKILL.md`
- `skills/model.manage-cache/SKILL.md`
- `adapters/easyeda-std/ADAPTER.md`

## 最终测试命令与输出

```text
.\.venv\Scripts\python.exe -m unittest discover -s tests -t . -v
test_drill_file_mounting_hole_extraction (tests.test_easyeda_adapter.EasyEDAProAdapterTests.test_drill_file_mounting_hole_extraction) ... ok
test_normalize_rounded_board_and_instances (tests.test_easyeda_adapter.EasyEDAProAdapterTests.test_normalize_rounded_board_and_instances) ... ok
test_unsupported_outline_rejected (tests.test_easyeda_adapter.EasyEDAProAdapterTests.test_unsupported_outline_rejected) ... ok
test_generate_then_rebuild_in_place (tests.test_end_to_end.EndToEndTests.test_generate_then_rebuild_in_place) ... ok
test_missing_below_target_does_not_publish (tests.test_end_to_end.EndToEndTests.test_missing_below_target_does_not_publish) ... ok
test_different_revisions_have_different_hashes (tests.test_exchange_parser.ExchangePackageTests.test_different_revisions_have_different_hashes) ... ok
test_missing_board_thickness_is_rejected (tests.test_exchange_parser.ExchangePackageTests.test_missing_board_thickness_is_rejected) ... ok
test_parse_v1 (tests.test_exchange_parser.ExchangePackageTests.test_parse_v1) ... ok
test_parse_v2_changes (tests.test_exchange_parser.ExchangePackageTests.test_parse_v2_changes) ... ok
test_actual_result_transform_is_transposed_back (tests.test_geometry.GeometryTests.test_actual_result_transform_is_transposed_back) ... ok
test_assembly_commands (tests.test_geometry.GeometryTests.test_assembly_commands) ... ok
test_board_script_and_volume (tests.test_geometry.GeometryTests.test_board_script_and_volume) ... ok
test_bottom_rotation_lands_on_bottom_surface (tests.test_geometry.GeometryTests.test_bottom_rotation_lands_on_bottom_surface) ... ok
test_object_names (tests.test_geometry.GeometryTests.test_object_names) ... ok
test_rounded_rectangle_board_script_and_volume (tests.test_geometry.GeometryTests.test_rounded_rectangle_board_script_and_volume) ... ok
test_top_rotation_and_translation (tests.test_geometry.GeometryTests.test_top_rotation_and_translation) ... ok
test_box_families_use_footprint_dimensions (tests.test_model_families.ModelFamilyTests.test_box_families_use_footprint_dimensions) ... ok
test_led_cet236 (tests.test_model_families.ModelFamilyTests.test_led_cet236) ... ok
test_pin_headers_use_pin_count_pitch_and_gender_height (tests.test_model_families.ModelFamilyTests.test_pin_headers_use_pin_count_pitch_and_gender_height) ... ok
test_slide_switch_from_eda_step_envelope (tests.test_model_families.ModelFamilyTests.test_slide_switch_from_eda_step_envelope) ... ok
test_smd_cap_cylinder (tests.test_model_families.ModelFamilyTests.test_smd_cap_cylinder) ... ok
test_unknown_still_missing (tests.test_model_families.ModelFamilyTests.test_unknown_still_missing) ... ok
test_xh_and_xt30_families (tests.test_model_families.ModelFamilyTests.test_xh_and_xt30_families) ... ok
test_doctor_smoke_and_version_change (tests.test_wave1_core.Wave1CoreTests.test_doctor_smoke_and_version_change) ... ok
test_layers_transform_and_cli_options (tests.test_wave1_core.Wave1CoreTests.test_layers_transform_and_cli_options) ... ok
test_locked_export_rolls_back_model_and_preserves_overrides (tests.test_wave1_core.Wave1CoreTests.test_locked_export_rolls_back_model_and_preserves_overrides) ... ok
test_metadata_only_and_missing_tools (tests.test_wave1_core.Wave1CoreTests.test_metadata_only_and_missing_tools) ... ok
test_override_regenerate_failure_rebuild_and_revisions (tests.test_wave1_core.Wave1CoreTests.test_override_regenerate_failure_rebuild_and_revisions) ... ok
test_parametric_replay_and_no_board (tests.test_wave1_core.Wave1CoreTests.test_parametric_replay_and_no_board) ... ok
test_png_rgb_crop_and_sheet (tests.test_wave1_core.Wave1CoreTests.test_png_rgb_crop_and_sheet) ... ok
test_same_snapshot_rebuild_only_layer_changes (tests.test_wave1_core.Wave1CoreTests.test_same_snapshot_rebuild_only_layer_changes) ... ok
test_six_images_layers_and_silkscreen (tests.test_wave1_core.Wave1CoreTests.test_six_images_layers_and_silkscreen) ... ok
test_snapshot_camera_and_quality_contract (tests.test_wave1_core.Wave1CoreTests.test_snapshot_camera_and_quality_contract) ... ok
test_bad_measurement_or_unconfirmed_nominal (tests.test_wave2_models_inputs.Wave2.test_bad_measurement_or_unconfirmed_nominal) ... ok
test_cache_inspect_delete_and_purge (tests.test_wave2_models_inputs.Wave2.test_cache_inspect_delete_and_purge) ... ok
test_industrial_families_and_solids (tests.test_wave2_models_inputs.Wave2.test_industrial_families_and_solids) ... ok
test_priority_and_model_cli (tests.test_wave2_models_inputs.Wave2.test_priority_and_model_cli) ... ok
test_standard_exchange_and_zip_generation (tests.test_wave2_models_inputs.Wave2.test_standard_exchange_and_zip_generation) ... ok
test_standard_json_and_cli (tests.test_wave2_models_inputs.Wave2.test_standard_json_and_cli) ... ok
test_step_verification_assembly_and_rebuild (tests.test_wave2_models_inputs.Wave2.test_step_verification_assembly_and_rebuild) ... ok
test_verified_bad_placement_blocks_publish (tests.test_wave2_models_inputs.Wave2.test_verified_bad_placement_blocks_publish) ... ok
test_verified_tolerances_and_evidence (tests.test_wave2_models_inputs.Wave2.test_verified_tolerances_and_evidence) ... ok
test_zip_preview_mapping_and_slip (tests.test_wave2_models_inputs.Wave2.test_zip_preview_mapping_and_slip) ... ok
test_cors_preflight_for_easyeda_origins_only (tests.test_workbench_web.WorkbenchWebTests.test_cors_preflight_for_easyeda_origins_only) ... ok
test_http_api_and_static (tests.test_workbench_web.WorkbenchWebTests.test_http_api_and_static) ... ok
test_jobs_routes_and_import_rejection (tests.test_workbench_web.WorkbenchWebTests.test_jobs_routes_and_import_rejection) ... ok
test_media_and_report_routes (tests.test_workbench_web.WorkbenchWebTests.test_media_and_report_routes) ... ok
test_project_listing_and_detail (tests.test_workbench_web.WorkbenchWebTests.test_project_listing_and_detail) ... ok
test_rename_project_changes_display_name_only (tests.test_workbench_web.WorkbenchWebTests.test_rename_project_changes_display_name_only) ... ok

----------------------------------------------------------------------
Ran 49 tests in 69.569s

OK
```
