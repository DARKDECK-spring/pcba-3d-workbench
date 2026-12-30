"""Command-line interface for Phase 1 core vertical slice.

Examples (run from the project root or any directory):
  python -m pcba_workbench generate --project phase1-demo --input evals/cases/phase1-demo/input_v1
  python -m pcba_workbench rebuild  --project phase1-demo --input evals/cases/phase1-demo/input_v2
  python -m pcba_workbench show     --project phase1-demo
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

from . import __version__
from .bridge import JobManager, parse_input
from .clearance import render_clearance_markdown
from .exporters.html_dossier import export_html_dossier
from .workbench_api import export_project_glb, project_clearance
from .custom_models import (PARAMETRIC_TEMPLATES, bind_custom_step, create_parametric_custom_part,
                            list_custom_models, verify_custom_model)
from .model_library import list_cached_models, purge_unused_cache
from .adapters.solidcraft_cli import SolidCraftCLI, discover_solidcraft_cli
from .adapters.easyeda_pro import collect_raw_from_session, discover_lceda_pro, normalize_raw
from .errors import WorkbenchError
from .domain import DesignSnapshot
from .doctor import detect_environment, load_settings
from .diffing import compare_revisions, render_diff_markdown
from .pipeline import list_project_revisions, EXTRA_FORMATS
from .pipeline import generate_project, generate_project_from_snapshot, rebuild_project, rebuild_project_from_snapshot, show_project

ROOT = Path(__file__).resolve().parents[2]


def _default_workspace() -> str:
    return os.environ.get("PCBA_WORKBENCH_WORKSPACE") or str(ROOT / "workspace")


def _default_knowledge() -> str:
    return os.environ.get("PCBA_WORKBENCH_KNOWLEDGE") or str(ROOT / "knowledge" / "parametric_families.json")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="pcba-workbench",
        description="PCBA 3D Workbench — 交换包/EDA快照 → 参数化近似 → SolidCraft 装配/导出 → 报告/原地重建；serve 启动本地交互 Web 工作台。",
    )
    parser.add_argument("--workspace", default=_default_workspace(), help="工作区目录（默认 <项目根>/workspace；所有产物都在其中）")
    parser.add_argument("--solidcraft", default=None, help="solidcraft-cli 可执行文件路径（默认自动探测已安装版本）")
    parser.add_argument("--knowledge", default=_default_knowledge(), help="参数化器件族知识文件")
    parser.add_argument("--lceda-pro", default=None, help="嘉立创EDA专业版可执行文件路径（默认自动探测已安装版本）")
    sub = parser.add_subparsers(dest="command", required=True)

    g = sub.add_parser("generate", help="从通用交换包生成新的项目/模型（generate-pcba）")
    g.add_argument("--project", required=True, help="项目名（转为小写 slug，如 phase1-demo）")
    g.add_argument("--input", required=True, help="通用交换包目录或 ZIP")

    std = sub.add_parser("generate-std", help="从嘉立创标准版 PCB JSON 或交换目录/ZIP 生成")
    std.add_argument("--project", required=True)
    std.add_argument("--input", required=True)
    std.add_argument("--default-thickness-mm", type=float, default=1.6, help="标准版缺少板厚时使用，默认 1.6 mm")
    kicad = sub.add_parser("generate-kicad", help="从 KiCad 6–8 原生 PCB 生成")
    kicad.add_argument("--project", required=True)
    kicad.add_argument("--input", required=True)
    kicad.add_argument("--default-thickness-mm", type=float, default=1.6)
    eagle = sub.add_parser("generate-eagle", help="从 Eagle / Fusion Electronics XML .brd 生成")
    eagle.add_argument("--project", required=True)
    eagle.add_argument("--input", required=True)
    eagle.add_argument("--default-thickness-mm", type=float, default=1.6)
    clearance = sub.add_parser("clearance", help="按当前临时摆放预检干涉、安装孔间隙与板边悬挑")
    clearance.add_argument("--hole-keepout-mm", type=float, default=1.0)
    glb = sub.add_parser("export-glb", help="从已发布 STL 导出 glTF 2.0 二进制模型")
    dossier = sub.add_parser("export-dossier", help="导出离线可打印 HTML 工程审查册")
    dossier.add_argument("--out", help="输出 HTML 文件路径")
    for command in (clearance, glb, dossier):
        command.add_argument("--project", required=True)
    batch = sub.add_parser("batch-regenerate", help="按顺序重新生成现有项目")
    batch.add_argument("--projects", nargs="+", required=True)
    sld = sub.add_parser("export-sld", help="使用本机 SolidWorks COM 导出原生装配体和零件")
    sld.add_argument("--project", required=True)
    for command in (batch, sld, kicad, eagle, clearance, glb, dossier):
        command.add_argument("--json", action="store_true")
    cache = sub.add_parser("cache", help="查看或清理缓存").add_subparsers(dest="action", required=True)
    models = sub.add_parser("model", help="管理外部 STEP").add_subparsers(dest="action", required=True)
    bind = models.add_parser("bind-step")
    bind.add_argument("--step", "--step-path", dest="step_path", required=True)
    create = models.add_parser("create-parametric")
    create.add_argument("--template", choices=sorted(PARAMETRIC_TEMPLATES), required=True)
    create.add_argument("--params-json", type=json.loads, required=True)
    create.add_argument("--confirm-verified", action="store_true")
    for command in (bind, create):
        for field in ("manufacturer", "manufacturer-part", "supplier-part", "footprint", "label", "source-url", "source-note"):
            command.add_argument("--" + field, default="")
        command.add_argument("--project", dest="project_id")
        command.add_argument("--instance", "--instance-id", dest="instance_id")
    verify = models.add_parser("verify")
    verify.add_argument("--model-key", required=True)
    verify.add_argument("--note", default="")
    for command in (bind, verify):
        command.add_argument("--nominal-size-mm", "--nominal-size", nargs=3, type=float,
                             metavar=("L", "W", "H"), required=command is verify)
        command.add_argument("--confirm-verified", action="store_true", required=command is verify)
    for command in (bind, create, verify, models.add_parser("list"), cache.add_parser("list"), cache.add_parser("purge")):
        command.add_argument("--json", action="store_true")

    gs = sub.add_parser("generate-snapshot", help="从已规范化的 DesignSnapshot JSON（如 EDA 适配器输出）生成项目/模型")
    gs.add_argument("--project", required=True)
    gs.add_argument("--snapshot", required=True, help="design.json（DesignSnapshot）路径")
    gs.add_argument("--source-dir", required=True, help="作为溯源副本保留的源目录（如 pcb3-eda-collected）")

    r = sub.add_parser("rebuild", help="用新版本输入原地重建已有项目并输出差异（rebuild-pcba）")
    r.add_argument("--project", required=True)
    r.add_argument("--input", required=True)

    rs = sub.add_parser("rebuild-snapshot", help="用新版本 DesignSnapshot JSON（如 EDA 适配器输出）原地重建已有项目并输出差异")
    rs.add_argument("--project", required=True)
    rs.add_argument("--snapshot", required=True, help="design.json（DesignSnapshot）路径")
    rs.add_argument("--source-dir", required=True, help="作为溯源副本保留的源目录（如 pcb3-eda-collected）")

    for command in (g, gs, r, rs, std, kicad, eagle, batch):
        command.add_argument("--feature-tree", choices=("closed_solid", "parametric_tree"))
        command.add_argument("--quality", choices=("standard", "fine", "finest"))
        command.add_argument("--extra-export", action="append", choices=sorted(EXTRA_FORMATS))
        for flag, key in (("board", "board"), ("top", "top_components"), ("bottom", "bottom_components"),
                          ("ports", "ports"), ("leads", "through_hole_leads"), ("silkscreen", "silkscreen")):
            command.add_argument("--" + flag, dest="layer_" + key, action=argparse.BooleanOptionalAction)

    doctor = sub.add_parser("doctor", help="探测本机环境")
    doctor.add_argument("--smoke", action="store_true", help="在临时目录运行 SolidCraft 契约自检")
    doctor.add_argument("--json", action="store_true")
    revisions = sub.add_parser("revisions", help="列出已发布设计修订")
    revisions.add_argument("--project", required=True)
    revisions.add_argument("--json", action="store_true")
    diff = sub.add_parser("diff", help="比较两个设计修订")
    diff.add_argument("--project", required=True)
    diff.add_argument("--from", dest="rev_a", required=True)
    diff.add_argument("--to", dest="rev_b", required=True)
    diff.add_argument("--json", action="store_true")

    s = sub.add_parser("show", help="显示项目当前基线与报告摘要")
    s.add_argument("--project", required=True)
    s.add_argument("--json", action="store_true", help="输出完整 JSON")

    sv = sub.add_parser("serve", help="启动本地交互 Web 工作台（项目总览、3D 查看器、渲染图与报告）")
    sv.add_argument("--read-only", action="store_true", help="禁用界面写入，保留 EasyEDA 导入")
    sv.add_argument("--host", default="127.0.0.1", help="监听地址（默认仅本机 127.0.0.1）")
    sv.add_argument("--port", type=int, default=8765, help="监听端口（默认 8765）")
    sv.add_argument("--open", action="store_true", help="启动后用默认浏览器打开")

    dk = sub.add_parser("desktop", help="启动原生桌面工作台窗口（项目侧栏、模型预览、逐实例、报告、内嵌 EasyEDA 本地桥接）")
    dk.add_argument("--ui", choices=("auto", "webview", "tk"), default="auto")
    dk.add_argument("--port", type=int, default=8765, help="内嵌 EasyEDA 桥接端口（默认 8765）")

    sub.add_parser("version", help="显示版本和默认工具路径")

    c = sub.add_parser("collect-eda", help="把嘉立创EDA专业版采集 JSON 规范化为 DesignSnapshot（或从已准备的专用会话采集）")
    src = c.add_mutually_exclusive_group(required=True)
    src.add_argument("--raw-file", help="已采集的 EDA raw JSON（推荐：先用专用 headless 会话调用采集脚本导出）")
    src.add_argument("--session", help="已打开目标 PCB 的专用 EasyEDA 会话 ID（仅用于专用/测试会话）")
    c.add_argument("--output-dir", required=True, help="输出目录（写入 eda-raw.json 与 design.json）")
    c.add_argument("--drill-file", default=None, help="可选：该板的 Excellon 钻孔文件，用于提取板级安装孔（≥2.5 mm 作为安装孔启发式）")
    return parser


def _print_result(result: dict[str, Any]) -> None:
    cov = result["coverage"]
    counts = cov["counts"]
    print(f"[{result['status']}] project={result['project_id']}  revision={result['revision_id']}")
    print(f"  模型（同一路径原地更新）：{result['model_path']}")
    print(f"  STEP: {result['exports']['step']}")
    print(f"  STL : {result['exports']['stl']}")
    for name, path in result["exports"].items():
        if name not in {"step", "stl"}:
            print(f"  {name}  {path}")
    print(f"  {result['feature_tree_mode']} / {result['export_quality']}，图层隐藏 {len(result['layer_omissions'])} 个实例")
    print(f"  渲染: {', '.join(Path(p).name for p in result['renders'])}")
    print(f"  报告: {result['reports_dir']}")
    print(
        f"  覆盖率：总覆盖（含自动近似）{cov['total_coverage_pct']:.2f}% ({cov['total_covered']}/{cov['denominator']})"
        f"  |  已校验覆盖 {cov['verified_coverage_pct']:.2f}%"
        f"  |  状态：verified={counts['verified']} sourced={counts['sourced_unverified']} approx={counts['approx_unverified']} missing={counts['missing']}"
    )
    print(f"  校验：{result['validation_overall']}（通过 {result['validation_summary']['passed']}，失败 {result['validation_summary']['failed']}，警告/未评估 {result['validation_summary']['warnings']}）")
    print(f"  缓存：hit={result['cache']['hits']} created={result['cache']['created']}")
    print(f"  耗时：总计 {result['timings'].get('compute_total_wall_seconds', 0):.2f}s（解析 {result['timings'].get('parse_seconds', 0):.2f}s）")
    diff = result.get("diff")
    if diff is not None:
        s = diff["summary"]
        print(
            "  差异：新增 {}，删除 {}，移动 {}，旋转 {}，板参数 {}，孔（新增/删除/移动） {}/{}/{}，未变化 {}"
            .format(s['added'], s['removed'], s['moved'], s['rotated'], s['board_fields_changed'], s['holes_added'], s['holes_removed'], s['holes_moved'], s['unchanged_instances'])
        )
        if result.get("diff_reports"):
            print(f"  差异报告：{result['diff_reports']['latest_markdown']}")
    if result["coverage"]["counts"]["approx_unverified"]:
        print("  注意：当前含自动近似模型（approx_unverified），仅表示几何自洽，未与厂家数据核对，不能当作精度已验证。")


def _library_command(args):
    if args.command == "cache":
        result = (list_cached_models if args.action == "list" else purge_unused_cache)(args.workspace)
    elif args.action == "list":
        result = list_custom_models(args.workspace)
    elif args.action == "verify":
        result = verify_custom_model(args.workspace, args.model_key, nominal_size_mm=args.nominal_size_mm,
                                     confirm_verified=args.confirm_verified, note=args.note)
    else:
        tool = SolidCraftCLI(args.solidcraft or load_settings(args.workspace)["solidcraft_cli"])
        fields = {k: getattr(args, k) for k in ("manufacturer", "manufacturer_part", "supplier_part",
                  "footprint", "label", "source_url", "source_note", "confirm_verified", "project_id", "instance_id")}
        if args.action == "create-parametric":
            result = create_parametric_custom_part(args.workspace, tool, template=args.template,
                                                   params=args.params_json, **fields)
        else:
            result = bind_custom_step(args.workspace, tool, step_path=args.step_path,
                                      nominal_size_mm=args.nominal_size_mm, **fields)
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    elif args.action == "purge":
        print(f"清理 {result['deleted_count']} 个缓存，释放 {result['freed_bytes']} 字节")
    else:
        for m in result if isinstance(result, list) else [result]:
            print(f"{m['model_key']}  {m['status']}  {m['label']}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "version":
        print(f"pcba-workbench {__version__}")
        try:
            exe = discover_solidcraft_cli(args.solidcraft)
            print(f"solidcraft-cli: {exe}")
            print(f"solidcraft version: {SolidCraftCLI(exe).version()}")
        except WorkbenchError as exc:
            print(f"SolidCraft: 不可用（{exc}）")
        print(f"workspace: {Path(args.workspace).resolve()}")
        print(f"knowledge: {Path(args.knowledge).resolve()}")
        print(f"lceda-pro arg: {args.lceda_pro or '(auto)'}")
        return 0
    try:
        if args.command in ("cache", "model"):
            return _library_command(args)
        if args.command in ("clearance", "export-glb", "export-dossier"):
            if args.command == "clearance":
                result = project_clearance(args.workspace, args.project, args.hole_keepout_mm)
            elif args.command == "export-glb":
                result = export_project_glb(args.workspace, args.project)
            else:
                result = export_html_dossier(args.workspace, args.project, args.out)
            if args.json:
                print(json.dumps(result, ensure_ascii=False, indent=2))
            else:
                print(render_clearance_markdown(result) if args.command == "clearance" else result["path"])
            return 0
        if args.command == "doctor":
            info = detect_environment(args.workspace, args.smoke, solidcraft_cli=args.solidcraft, lceda_pro=args.lceda_pro)
            if args.json:
                print(json.dumps(info, ensure_ascii=False, indent=2))
            else:
                for name, item in info.items():
                    print(f"{name}  {item['status']}  {item['version'] or '-'}  {item['path'] or '-'}")
                    if item.get("version_changed"):
                        print("  版本与上次自检记录不同")
                    if item.get("error"):
                        print(item["error"])
                if args.smoke:
                    print(json.dumps(info["solidcraft"]["smoke"], ensure_ascii=False))
            return int(args.smoke and info["solidcraft"]["smoke"]["status"] != "passed")
        if args.command == "revisions":
            rows = list_project_revisions(args.workspace, args.project)
            if args.json:
                print(json.dumps(rows, ensure_ascii=False, indent=2))
            else:
                for row in rows:
                    print(f"{'*' if row['current'] else ' '} {row['revision_id']}  {row['created_at']}  {row['source_name']}")
            return 0
        if args.command == "diff":
            diff = compare_revisions(args.workspace, args.project, args.rev_a, args.rev_b)
            print(json.dumps(diff, ensure_ascii=False, indent=2) if args.json else render_diff_markdown(diff))
            return 0
        if args.command == "desktop":
            from .desktop import main as desktop_main
            return desktop_main(args.workspace, port=args.port, ui=args.ui,
                                knowledge_path=args.knowledge, solidcraft_cli=args.solidcraft)
        if args.command == "serve":
            from .web import serve
            serve(args.workspace, args.host, args.port, args.open, read_only=args.read_only,
                  knowledge_path=args.knowledge, solidcraft_cli=args.solidcraft)
            return 0
        if args.command == "collect-eda":
            if args.raw_file:
                raw = json.loads(Path(args.raw_file).read_text(encoding="utf-8-sig"))
                if isinstance(raw, dict) and "value" in raw and "components" not in raw:
                    raw = raw["value"]  # tolerate a saved invoke envelope
            else:
                pro = args.lceda_pro or load_settings(args.workspace)["lceda_pro"]
                raw = collect_raw_from_session(discover_lceda_pro(pro), args.session)
            snapshot = normalize_raw(raw, args.drill_file)
            out_dir = Path(args.output_dir).expanduser().resolve()
            out_dir.mkdir(parents=True, exist_ok=True)
            (out_dir / "eda-raw.json").write_text(json.dumps(raw, ensure_ascii=False, indent=2), encoding="utf-8")
            (out_dir / "design.json").write_text(json.dumps(snapshot.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
            print(f"[collected] project={raw.get('currentProject', {}).get('friendlyName')} pcb={raw.get('currentPcb', {}).get('name')}")
            print(f"  adapter={snapshot.source_adapter} revision={snapshot.revision_id} source={snapshot.source_name}")
            print(f"  board: {snapshot.board.width_mm:g} x {snapshot.board.height_mm:g} mm, thickness {snapshot.board.thickness_mm:g} mm, outline={snapshot.board.outline_kind}, corner_radius={snapshot.board.corner_radius_mm:g} mm, holes={len(snapshot.board.holes)}")
            print(f"  instances: {len(snapshot.instances)} (top={sum(1 for i in snapshot.instances if i.side == 'top')}, bottom={sum(1 for i in snapshot.instances if i.side == 'bottom')}); excluded={len(snapshot.excluded_instances)}; warnings={len(snapshot.warnings)}")
            print(f"  outputs: {out_dir / 'eda-raw.json'}, {out_dir / 'design.json'}")
            if snapshot.warnings:
                for w in snapshot.warnings[:8]:
                    print(f"  WARN: {w}")
            return 0
        if args.command == "show":
            info = show_project(args.workspace, args.project)
            if args.json:
                print(json.dumps(info, ensure_ascii=False, indent=2))
            else:
                meta = info["project"]
                cov = info["coverage"] or {}
                val = info["validation"] or {}
                print(f"project={meta['project_id']}  name={meta['name']}  model_project_id={meta['model_project_id']}")
                print(f"active_revision={meta['active_revision_id']}")
                print(f"coverage total={cov.get('total_coverage_pct')}%  verified={cov.get('verified_coverage_pct')}%  counts={cov.get('counts')}")
                print(f"validation={val.get('overall')}  summary={val.get('summary')}")
                if info.get("diff_latest"):
                    print(f"latest_diff={json.dumps(info['diff_latest']['summary'], ensure_ascii=False)}")
            return 0
        if args.command == "export-sld":
            from .adapters.solidworks_com import export_step_to_sldasm
            from .workbench_api import project_path
            folder = project_path(args.workspace, args.project) / "exports"
            result = export_step_to_sldasm(folder / "pcba.step", folder / "pcba.SLDASM",
                                            solidworks_exe=load_settings(args.workspace)["solidworks"] or None)
            print(json.dumps(result, ensure_ascii=False, indent=2) if args.json else result["sldasm"])
            return 0
        settings = load_settings(args.workspace)
        layers = {key.removeprefix("layer_"): value for key, value in vars(args).items()
                  if key.startswith("layer_") and value is not None}
        options = dict(layer_selection=layers, feature_tree_mode=args.feature_tree,
                       export_quality=args.quality, extra_exports=args.extra_export)
        if args.command == "batch-regenerate":
            manager = JobManager(args.workspace, args.knowledge, solidcraft_cli=args.solidcraft, recover_existing=False)
            try:
                batch = manager.submit_batch_regenerate(args.projects, options)
            finally:
                manager.close()
            batch = manager.get_batch(batch["batch_id"])
            if args.json:
                print(json.dumps(batch, ensure_ascii=False, indent=2))
            else:
                for job in batch["jobs"]:
                    print(f"{job['project_id']}  {job['status']}  {job['message']}")
            return int(bool(batch["failed"]))
        solidcraft = SolidCraftCLI(args.solidcraft or settings["solidcraft_cli"])
        if args.command.startswith("generate"):
            options.update(layer_selection=settings.get("layer_selection", {}) | layers,
                           feature_tree_mode=args.feature_tree or settings.get("feature_tree_mode", "closed_solid"),
                           export_quality=args.quality or settings["export_quality"],
                           extra_exports=args.extra_export or [k for k in settings["default_exports"] if k in EXTRA_FORMATS])
        if args.command == "generate":
            result = generate_project(args.workspace, args.project, args.input, solidcraft, args.knowledge, **options)
        elif args.command in ("generate-std", "generate-kicad", "generate-eagle"):
            adapter = {"generate-std": "easyeda_std", "generate-kicad": "kicad_pcb",
                       "generate-eagle": "eagle_brd"}[args.command]
            snapshot = parse_input(args.input, adapter, default_thickness_mm=args.default_thickness_mm)
            for warning in snapshot.warnings:
                print(f"WARN: {warning}", file=sys.stderr)
            result = generate_project_from_snapshot(args.workspace, args.project, snapshot, args.input,
                                                    solidcraft, args.knowledge, **options)
        elif args.command == "generate-snapshot":
            snap_data = json.loads(Path(args.snapshot).read_text(encoding="utf-8-sig"))
            snapshot = DesignSnapshot.from_dict(snap_data)
            result = generate_project_from_snapshot(args.workspace, args.project, snapshot, args.source_dir, solidcraft, args.knowledge, **options)
        elif args.command == "rebuild":
            result = rebuild_project(args.workspace, args.project, args.input, solidcraft, args.knowledge, **options)
        elif args.command == "rebuild-snapshot":
            snap_data = json.loads(Path(args.snapshot).read_text(encoding="utf-8-sig"))
            snapshot = DesignSnapshot.from_dict(snap_data)
            result = rebuild_project_from_snapshot(args.workspace, args.project, snapshot, args.source_dir, solidcraft, args.knowledge, **options)
        else:
            parser.error(f"unknown command {args.command}")
            return 2
        if getattr(args, "json", False):
            print(json.dumps(result, ensure_ascii=False, indent=2))
        else:
            _print_result(result)
        return 0
    except (WorkbenchError, OSError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("已取消。", file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
