"""A printable, script-free review of one published PCBA revision."""
from __future__ import annotations

import base64
import html
from dataclasses import asdict
from pathlib import Path

from ..clearance import analyze_clearance, finding_rows
from ..custom_models import safe_path
from ..pipeline import _read_json, project_path, published_design
from . import atomic_output


_STYLE = """
*{box-sizing:border-box}
body{margin:0;background:#edf2f5;color:#183041;font:15px/1.55 system-ui,sans-serif;overflow-wrap:anywhere}
main{max-width:1120px;margin:3vw auto;background:white;padding:4%;border-top:6px solid #108068}
header,figure{break-inside:avoid}
h1{font-size:2em;line-height:1.2;margin:.4em 0}
h2{font-size:1.15em;border-bottom:2px solid #b6d9cf;padding-bottom:.35em;margin:2em 0 .7em;break-after:avoid}
small,figcaption{color:#466172;letter-spacing:.06em}
.metrics{display:grid;grid-template-columns:1fr 1fr;gap:12px;margin:1.4em 0}
.metrics div{padding:1em;border:1px solid #b6d9cf;border-left:5px solid #108068}
strong{display:block;font-size:2em;color:#08634f;font-variant-numeric:tabular-nums}
figure{margin:1em 0;text-align:center}img{max-width:100%;max-height:65vh;object-fit:contain}
table{width:100%;border-collapse:collapse;font-size:.88em;line-height:1.45}
td,th{text-align:left;padding:.55em;vertical-align:top;border-bottom:1px solid #d8e1e7;white-space:pre-line}
th{background:#e6f1ee;color:#124f46}tr:nth-child(even){background:#f6f9fa}
tr{break-inside:avoid}thead{display:table-header-group}
@page{size:A4;margin:14mm}
@media print{
 body{background:white;font-size:10pt}main{padding:0;margin:0;max-width:none}
 h2{margin-top:1.2em}img{max-height:155mm}table{font-size:8pt}td,th{padding:4pt}
 .bom{break-before:page}p{orphans:3;widows:3}
}
"""


def _e(value):
    # URLs in source notes remain readable text, never links or remote resources.
    return html.escape(str(value) if value is not None else "—", quote=True).replace("://", "&#58;//")


def _table(headers, rows):
    head = "".join(f"<th>{_e(label)}</th>" for label in headers)
    body = "".join("<tr>" + "".join(f"<td>{_e(v)}</td>" for v in row) + "</tr>" for row in rows)
    return f"<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>" if body else "<p>无</p>"


def _metric(label, pct, count, total):
    value = f"{pct:.2f}%" if isinstance(pct, (float, int)) else "未统计"
    return f"<div>{_e(label)}<strong>{_e(value)}</strong>{_e(count)} / {_e(total)} 件</div>"


def _figures(folder):
    for name, caption in (("iso", "等轴测图"), ("three-view", "第一角投影三视图")):
        path = safe_path(folder, "renders", name+".png")
        if path.is_file():
            encoded = base64.b64encode(path.read_bytes()).decode("ascii")
            yield (f'<figure><img alt="{_e(caption)}" src="data:image/png;base64,{encoded}">'
                   f'<figcaption>{_e(caption)}</figcaption></figure>')


def _diff(data):
    if not data:
        return "<p>暂无修订对比。</p>"
    labels = dict(added="新增", removed="删除", moved="移动", rotated="旋转", side_changed="换面",
                  part_changed="换型", footprint_changed="封装变更", board_fields_changed="板参数",
                  holes_added="新增孔", holes_removed="删除孔", holes_moved="移动孔",
                  discarded_overrides="丢弃临时摆放", layer_omissions="隐藏", model_changes="模型变更")
    changes = " · ".join(f"{labels.get(k, k)} {v}" for k, v in data.get("summary", {}).items())
    return (f"<p>{_e(data.get('old_revision_id'))} → {_e(data.get('new_revision_id'))}</p>"
            f"<p>{_e(changes)}</p>")


def _bom_rows(parts):
    for part in parts:
        def lines(*keys):
            return "\n".join(str(part[k]) for k in keys if part.get(k)) or "—"
        yield (lines("refdes", "instance_id") if part["refdes"] != part["instance_id"] else part["refdes"],
               lines("side", "footprint", "value"), lines("manufacturer", "manufacturer_part", "supplier_part"),
               part.get("status", "missing"), lines("label", "model_key", "model_version"),
               lines("source_kind", "source"))


def export_html_dossier(workspace_dir, project_id, out_html_path=None) -> dict:
    folder = project_path(workspace_dir, project_id)

    def load(rel):
        path = safe_path(folder, rel)
        return _read_json(path) if path.is_file() else {}

    baseline = load("baseline.json")
    snapshot = published_design(folder, baseline)
    board = snapshot.board
    name = baseline.get("project_name") or load("project.json").get("name") or project_id
    coverage = load("reports/coverage.json") or baseline.get("coverage_summary", {})
    validation = load("reports/validation.json")
    missing = load("reports/missing-unvalidated.json")
    bindings = baseline.get("model_bindings", {})
    rows = {r["instance_id"]: r for r in coverage.get("instances", [])}
    parts = [asdict(i) | rows.get(i.instance_id, {}) | bindings.get(i.instance_id, {}) for i in snapshot.instances]
    clearance = load("reports/clearance.json")
    if not clearance and not baseline.get("manual_overrides_active"):
        clearance = analyze_clearance(snapshot, bindings, layer_selection=baseline.get("layer_selection"))
    summary = clearance.get("summary", {})
    total = coverage.get("denominator", len(parts))
    counts = coverage.get("counts", {})
    checks = validation.get("checks", [])
    v = validation.get("summary", {})
    sections = [
        '<!doctype html><html lang="zh-CN"><meta charset="utf-8">',
        """<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data:; style-src 'unsafe-inline'">""",
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        f"<title>{_e(name)} · PCBA 工程审查册</title><style>{_STYLE}</style><body><main><header>",
        f"<small>PCBA 工程审查册　/　{_e(project_id)}</small><h1>{_e(name)}</h1>",
        f"<p>修订 {_e(snapshot.revision_id)} · 发布 {_e(baseline.get('generated_at'))}<br>"
        f"来源 {_e(snapshot.source_adapter)} / {_e(snapshot.source_name)}</p>",
        f"<p>板框 {_e(board.width_mm)} × {_e(board.height_mm)} mm · 板厚 {_e(board.thickness_mm)} mm　"
        f"{_e(board.outline_kind)} · 圆角 R{_e(board.corner_radius_mm)} mm · 安装孔 {_e(len(board.holes))} 个</p>",
        '<div class="metrics">',
        _metric("总覆盖（含近似）", coverage.get("total_coverage_pct"), coverage.get("total_covered"), total),
        _metric("已校验覆盖", coverage.get("verified_coverage_pct"), counts.get("verified"), total),
        "</div><p>两项均按全板应建模实例统计。自动近似件与有来源待校验件只计入总覆盖，不能作为厂家尺寸精度依据。</p></header>",
        f"<p>自动近似 {_e(counts.get('approx_unverified'))} 件 · 有来源待校验 {_e(counts.get('sourced_unverified'))} 件 · "
        f"缺失 {_e(counts.get('missing'))} 件 · 隐藏 {_e(len(baseline.get('layer_omissions', [])))} 件</p>",
        "<p>本次发布含临时手动摆放，重建时将恢复设计位置。</p>" if baseline.get("manual_overrides_active") else "",
        *[f"<p>输入提示 · {_e(w)}</p>" for w in snapshot.warnings],
        *_figures(folder),
        "<h2>01　模型校验与非通过项</h2>",
        f"<p>{_e(validation.get('overall', '未评估'))} · 通过 {_e(v.get('passed'))} · "
        f"警告或未评估 {_e(v.get('warnings'))} · 失败 {_e(v.get('failed'))}</p>",
        _table(("检查项", "结果", "实测", "说明"),
               ((c.get("name"), c.get("status"), c.get("actual"), c.get("note"))
                for c in checks if c.get("status") != "pass")),
        "<h2>02　3D 干涉、安装孔间隙与板边悬挑预检</h2>",
        "<p>仅按发布时的可见器件包络与矩形板界提供机械预警。缺失模型不参与，疑点需在结构 CAD 中复核。</p>",
    ]
    if summary.get("evaluated_instances"):
        sections.extend([
            f"<p>评估 {_e(summary['evaluated_instances'])} 件 · 警告 {_e(summary['warnings'])} · "
            f"提示 {_e(summary['info'])} · 干涉 {_e(summary['overlaps'])} · "
            f"孔间隙不足 {_e(summary['hole_violations'])}（要求 ≥ {_e(clearance['hole_keepout_mm'])} mm） · "
            f"悬挑 {_e(summary['overhangs'])} · 涉及近似件 {_e(summary['approx_involved'])} 项</p>",
            _table(("级别", "类型", "位号", "明细 (mm)", "含近似"), finding_rows(clearance)),
        ])
    else:
        sections.append("<p>无可评估的已发布包络或位姿，无法判定间隙。</p>")
    pending = [(row.get("refdes"), row.get("status", key), row.get("footprint"), row.get("reason"))
               for key in ("missing", "unvalidated") for row in missing.get(key, [])]
    if not pending:
        pending = [(p["refdes"], p.get("status", "missing"), p["footprint"], p.get("reason"))
                   for p in parts if p.get("status") != "verified"]
    sections.extend([
        "<h2>03　缺失与未校验清单</h2>", _table(("位号", "状态", "封装", "原因"), pending),
        "<h2>04　最新修订差异</h2>", _diff(load("reports/diff-latest.json")),
        '<h2 class="bom">05　BOM 逐实例追溯</h2>',
        _table(("位号 / ID", "板面 / 封装 / 值", "厂家 / 型号 / 料号", "校验状态", "模型 / 版本", "来源"),
               _bom_rows(parts)),
        "<h2>未计入覆盖分母的实例</h2>",
        _table(("位号", "原因"), ((r.get("refdes"), r.get("reason")) for r in snapshot.excluded_instances)),
        "</main></body></html>",
    ])
    target = Path(out_html_path).expanduser() if out_html_path else safe_path(folder, "reports/dossier.html")
    data = "\n".join(sections).encode("utf-8")
    with atomic_output(target) as stream:
        stream.write(data)
    return dict(path=str(target), bytes=len(data), format="html", project_id=project_id,
                revision_id=snapshot.revision_id)
