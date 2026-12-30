"""Prepare isolated projects for HTTP and WebView tests, including clean checkouts."""
import json
import shutil
import struct
from pathlib import Path

from pcba_workbench.adapters.exchange_package import parse_package
from pcba_workbench.diffing import revision_file
from pcba_workbench.domain import Board, DesignSnapshot, Instance, ModelBinding
from pcba_workbench.reports import build_coverage, write_coverage_reports

ROOT = Path(__file__).resolve().parents[1]
DEMO = ROOT / "evals/cases/phase1-demo/input_v1"


def prepare_project(workspace: Path, project: str = "phase1-demo", *, cad: bool = False) -> None:
    """Reuse a complete local fixture read-only. Never point the server at it."""
    source = ROOT / "workspace/projects" / project
    dest = workspace / "projects" / project
    baseline = source / "baseline.json"
    if baseline.is_file():
        revision = json.loads(baseline.read_text(encoding="utf-8"))["revision_id"]
        files = [Path("project.json"), Path("baseline.json"), revision_file(source, revision).relative_to(source),
                 Path("reports/coverage.json"), Path("reports/validation.json"), Path("exports/pcba.stl")]
        if project == "pcb3-real":
            files.extend(map(Path, ("reports/coverage.md", "renders/iso.png", "renders/three-view.png")))
        if all((source / rel).is_file() for rel in files):
            for rel in files:
                (dest / rel).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source / rel, dest / rel)
            return

    if cad:
        # The interactive probe creates a real custom STEP and needs the CAD tool anyway.
        from pcba_workbench.adapters.solidcraft_cli import SolidCraftCLI
        from pcba_workbench.pipeline import generate_project

        generate_project(workspace, project, DEMO, SolidCraftCLI(), render_views=())
        return

    # HTTP tests consume reports and media without launching any CAD process.
    if project == "phase1-demo":
        snapshot = parse_package(DEMO)
        covered = len(snapshot.instances)
    else:
        # Synthetic grid for the historical route and its 60/62 coverage contract.
        parts = [Instance(f"T{i}", f"T{i}", "top", i % 8 * 8 - 28, i // 8 * 8 - 28, 0)
                 for i in range(62)]
        board = Board(80, 80, 1.6, outline_kind="rounded_rectangle", corner_radius_mm=4)
        snapshot = DesignSnapshot("1.0", "synthetic", "grid", "", "", board, parts).finalize_revision()
        covered = 60

    bindings = {i.instance_id: ModelBinding(i.instance_id, i.refdes, "approx_unverified", source="synthetic")
                for i in snapshot.instances[:covered]}
    coverage = build_coverage(snapshot, bindings)
    write_coverage_reports(dest / "reports", coverage)
    metadata = dict(project_id=project, name=project, revision_id=snapshot.revision_id)
    validation = {"overall": "passed_with_warnings", "checks": [
        {"name": "coverage", "status": "pass" if coverage.total_target_met else "fail"},
        {"name": "unverified", "status": "warning"},
    ]}
    for path, data in ((dest / "project.json", metadata), (dest / "baseline.json", metadata),
                       (revision_file(dest, snapshot.revision_id), snapshot.to_dict()),
                       (dest / "reports/validation.json", validation)):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data), encoding="utf-8")

    # Small binary STL surface and public PNGs exercise the real media handlers.
    (dest / "exports").mkdir()
    x, y = snapshot.board.width_mm / 2, snapshot.board.height_mm / 2
    mesh = struct.pack("<80sI", b"synthetic surface", 2)
    mesh += struct.pack("<12fH", 0, 0, 1, -x, -y, 0, x, -y, 0, x, y, 0, 0)
    mesh += struct.pack("<12fH", 0, 0, 1, -x, -y, 0, x, y, 0, -x, y, 0, 0)
    (dest / "exports/pcba.stl").write_bytes(mesh)
    (dest / "renders").mkdir()
    for name in ("iso", "three-view"):
        shutil.copyfile(ROOT / f"docs/assets/demo-{name}.png", dest / f"renders/{name}.png")
