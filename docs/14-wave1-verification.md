# Wave 1 核心引擎 v0.5.0 验收记录

2026-12-30 · Windows · 本地 .venv · 无 Pillow

## 结果

原有 29 项及新增 10 项全部通过，退出码 0。测试在项目内 TemporaryDirectory 隔离可写数据。旧 Web 用例只读复制既有回归样例。实际工程和备份未作写入。使用合成板实跑的结果仅验证几何自洽。

- SolidCraft 0.44.1 自检通过，耗时 1.77 秒。10 × 8 × 2 mm 板开直径 2 mm 通孔，实测体积 153.7168146928204 mm³ 与理论一致，单体封闭。
- 专业版 package 版本 4.1.100.53085c8e，标准版未检测到，SOLIDWORKS 文件版本 32.0.1.4，B-11 待接入。只读检测未启动上述程序。
- 合成 v1 关闭底层，开启二维丝印，导出参数脚本与 3MF，生成耗时 11.52 秒。v2 重建重新启用底层、关闭丝印，沿用 fine、参数模式和 3MF，耗时 10.72 秒。两轮均发布五张快照和一张拼版，BOM 模型覆盖 5/5，全部 approx_unverified，已校验覆盖 0%，整体 passed_with_warnings。
- 历史比对识别新增 R2、删除 C2、R1 平移 (6, 2) mm 并旋转 180°、板厚增加 0.2 mm、一个安装孔移动 6 mm。
- 测试还覆盖参数脚本重放、临时位姿应用与成功后丢弃、STEP 被锁定时的回滚。详情见 [ADR-0005](decisions/0005-wave1.md)。

## 执行命令

CLI 实跑使用临时工作区。以下用 $tmp 代表该目录，目录已随测试清理。五个子命令退出码均为 0。

```powershell
E:\SolidCraft\solidcraft-cli.exe --version
E:\SolidCraft\solidcraft-cli.exe snapshot --help
E:\SolidCraft\solidcraft-cli.exe run --help
.\.venv\Scripts\python.exe -m unittest discover -s tests -t . -v
.\.venv\Scripts\python.exe -X utf8 -m pcba_workbench --workspace $tmp doctor --json --smoke
.\.venv\Scripts\python.exe -X utf8 -m pcba_workbench --workspace $tmp generate --project cli-demo --input evals/cases/phase1-demo/input_v1 --feature-tree parametric_tree --quality fine --extra-export 3mf --no-bottom --silkscreen
.\.venv\Scripts\python.exe -X utf8 -m pcba_workbench --workspace $tmp rebuild --project cli-demo --input evals/cases/phase1-demo/input_v2 --bottom --no-silkscreen
.\.venv\Scripts\python.exe -X utf8 -m pcba_workbench --workspace $tmp revisions --project cli-demo --json
.\.venv\Scripts\python.exe -X utf8 -m pcba_workbench --workspace $tmp diff --project cli-demo --from 20261229T174407-8faeb5e4-78f3 --to 20261229T174419-ab00d69f-0c96
```

## 变更文件

工作目录没有 Git 元数据，以下按本轮补丁列出文件。

- 新增 `src/pcba_workbench/doctor.py`
- 新增 `src/pcba_workbench/renders.py`
- 新增 `tests/test_wave1_core.py`
- 新增 `docs/decisions/0005-wave1.md`
- 新增 `skills/environment.detect-tools/SKILL.md`
- 新增 `skills/render.compose-three-view/SKILL.md`
- 新增 `docs/14-wave1-verification.md`
- 修改 `src/pcba_workbench/__init__.py`
- 修改 `src/pcba_workbench/adapters/solidcraft_cli.py`
- 修改 `src/pcba_workbench/cli.py`
- 修改 `src/pcba_workbench/diffing.py`
- 修改 `src/pcba_workbench/domain.py`
- 修改 `src/pcba_workbench/geometry.py`
- 修改 `src/pcba_workbench/pipeline.py`
- 修改 `src/pcba_workbench/validation.py`
- 修改 `src/pcba_workbench/web.py`
- 修改 `tests/test_easyeda_adapter.py`
- 修改 `tests/test_end_to_end.py`
- 修改 `tests/test_exchange_parser.py`
- 修改 `tests/test_model_families.py`
- 修改 `tests/test_workbench_web.py`
- 修改 `pyproject.toml`
- 修改 `CHANGELOG.md`
- 修改 `README.md`
- 修改 `docs/02-abcd-scope.md`
- 修改 `docs/03-skill-taxonomy.md`
- 修改 `docs/06-architecture.md`
- 修改 `evals/README.md`
- 修改 `adapters/solidcraft-cli/ADAPTER.md`
- 修改 `skills/assembly.build-board/SKILL.md`
- 修改 `skills/assembly.place-instance/SKILL.md`
- 修改 `skills/assembly.rebuild-in-place/SKILL.md`
- 修改 `skills/diff.compare-revisions/SKILL.md`
- 修改 `skills/validate.design-and-geometry/SKILL.md`
- 修改 `workflows/generate-pcba/WORKFLOW.md`
- 修改 `workflows/rebuild-pcba/WORKFLOW.md`

## 完整 unittest 输出

```text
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
test_cors_preflight_for_easyeda_origins_only (tests.test_workbench_web.WorkbenchWebTests.test_cors_preflight_for_easyeda_origins_only) ... ok
test_http_api_and_static (tests.test_workbench_web.WorkbenchWebTests.test_http_api_and_static) ... ok
test_jobs_routes_and_import_rejection (tests.test_workbench_web.WorkbenchWebTests.test_jobs_routes_and_import_rejection) ... ok
test_media_and_report_routes (tests.test_workbench_web.WorkbenchWebTests.test_media_and_report_routes) ... ok
test_project_listing_and_detail (tests.test_workbench_web.WorkbenchWebTests.test_project_listing_and_detail) ... ok
test_rename_project_changes_display_name_only (tests.test_workbench_web.WorkbenchWebTests.test_rename_project_changes_display_name_only) ... ok

----------------------------------------------------------------------
Ran 39 tests in 55.130s

OK
```
