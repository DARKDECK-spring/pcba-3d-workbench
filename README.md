<div align="center">

# PCBA 3D Workbench

**An open, local-first, lightweight PCBA 3D reconstruction desktop workbench for mechanical fit, interference checks, and in-place revision updates.**

[![Version](https://img.shields.io/badge/version-1.2.0-2563eb.svg)](CHANGELOG.md)
[![Python](https://img.shields.io/badge/python-3.11%2B-3776ab.svg)](pyproject.toml)
[![Core Deps](https://img.shields.io/badge/core%20deps-stdlib%20only-10b981.svg)](pyproject.toml)
[![License: MIT](https://img.shields.io/badge/license-MIT-f59e0b.svg)](LICENSE)
[![CI](https://img.shields.io/badge/CI-offline%20%26%20portable-6366f1.svg)](.github/workflows/ci.yml)

**English** | **[简体中文](README.zh-CN.md)**

</div>

---

## Why PCBA 3D Workbench?

Mechanical engineers need clean, trustworthy, lightweight 3D PCBA assemblies to design enclosures, verify port alignment, check mounting-hole clearances, and track PCB revision changes — **without** waiting on bloated EDA exports, guessing component heights, or rebuilding downstream CAD assemblies from scratch every time a resistor moves.

**PCBA 3D Workbench** turns PCB design data into closed, measurable, nominal 3D PCBA models, tracks every component's exact provenance and verification state, and updates **the exact same model path in place** when your PCB changes.

| What It Focuses On | What It Intentionally Skips |
|---|---|
| Nominal board outline (rectangle & rounded rectangle), thickness, and exact design-value mounting holes | Internal copper traces, vias, pads, and solder-mask solid geometry |
| Top & bottom component envelopes, through-hole leads, interface ports, and visible indicators | Solder fillets, paste geometry, or manufacturing-grade tolerance stacks |
| Optional **2D silkscreen metadata overlay** (non-solid, excluded from structural validation) | Electrical / SI / PI / thermal / structural FEA simulation |
| Honest 4-state verification (`verified` / `sourced_unverified` / `approx_unverified` / `missing`) | Silently passing guessed approximations as manufacturer-accurate CAD |
| In-place revision rebuild with object identity preservation & visual revision diff | Proprietary cloud lock-in or heavy Electron/Qt desktop runtimes |

---

## Visual Showcase

> The renders below are generated from the included public synthetic fixture ([`evals/cases/phase1-demo`](evals/cases/phase1-demo/)). Because every part in the synthetic demo uses parametric rules without manufacturer drawings, all 5 instances are honestly tagged `approx_unverified` (`0% verified`).

<table>
  <tr>
    <td width="50%" align="center">
      <img src="docs/assets/demo-iso.png" alt="Synthetic PCBA Isometric Render" width="100%" />
      <br /><sub><b>Isometric SolidCraft Render</b> — Board, mounting holes, QFN, USB-C receptacle, SMD chips</sub>
    </td>
    <td width="50%" align="center">
      <img src="docs/assets/demo-three-view.png" alt="First-Angle Orthographic Three-View Sheet" width="100%" />
      <br /><sub><b>Auto-Composed First-Angle Three-View Sheet</b> — Pure Python stdlib PNG compositor</sub>
    </td>
  </tr>
</table>

---

## Key Features

### Lightweight Native Desktop Workbench
- **Native Windows Software Window (Zero Electron / Zero Qt)**: Defaults to system-installed **Edge WebView2** via optional `pywebview` (~1 MB), with native WinForms folder/file dialogs, window geometry persistence, and automatic fallback to pure-stdlib **Tkinter** (`--ui tk`).
- **Mature 4-Pane Dockable CAD UI**: Inspired by Fusion 360 / SolidWorks / Altium / Bambu Studio — **Precision CAD Dark** (default) and **Engineering Studio Light** themes, resizable splitters, collapsible Explorer / Inspector / Drawer docks, compact 42 px command bar, 26 px engineering status bar, and `Ctrl+K` Command Palette.
- **100% Offline & Self-Contained**: Pure HTML5, CSS3, WebGL, and ES Modules with zero external CDNs, fonts, or frameworks.

### Interactive 3D CAD Viewport 2.0 & 2D Placement Editor
- **Hardware-Accelerated WebGL 3D Viewport**:
  - Interactive top-right **3D ViewCube** + **220 ms smooth ease-out camera transitions** (`1–6` views, `F` focus).
  - **Advisory mechanical preflight**: Press `C` to toggle red overlap boxes, amber hole keepouts and orange overhang markers in 3D and 2D. Click the warning count to adjust the hole margin, recalculate and focus a part. The live view uses bounding boxes, excludes missing models and leaves verification status unchanged.
  - **True 3D Perspective Millimeter Floor Grid** (5 mm / 10 mm subdivisions + world X/Y axes, `G` toggle).
  - **Shading & Projection Modes**: Shaded, X-Ray Translucent, Wireframe, Perspective / Orthographic toggle.
  - **60 fps GLSL Real-Time Cross-Section Slicing** (X / Y / Z axis slider with highlighted cut edge, `X` toggle).
  - **3D Picking, Hover Tooltip, Isolation Mode (`I`), Right-Click CAD Menu, and Component-to-Component 3D Measurement (`M`)**.
- **Interactive 2D PCB Placement & Temporary Override Canvas**:
  - Millimeter grid, pan/zoom, Top/Bottom side filter, 2D ruler, and **drag-to-move / `+90°` temporary manual overrides** with original-position dashed ghosts and amber displacement arrows (explicitly marked temporary and automatically discarded & reported on PCB rebuild).
- **Render Gallery & Visual Revision Diff**:
  - Auto-generated 6 views (`iso`, `top`, `bottom`, `front`, `left`, `three-view`) + on-demand SolidCraft B-Rep section renders.
  - Compare any two stored revisions with an interactive **PCB Change Map** (added / removed / moved / rotated / hole changes / discarded overrides / layer omissions).

### Multi-Format PCB Inputs
- **EasyEDA Pro One-Click Bridge** ([`extensions/easyeda-pcba3d`](extensions/easyeda-pcba3d/)): Embedded localhost bridge (`127.0.0.1:8765`) + `.eext` extension for one-click send from EasyEDA Pro PCB Editor.
- **KiCad 6 / 7 / 8 Native Adapter** ([`kicad_pcb.py`](src/pcba_workbench/adapters/kicad_pcb.py)): Pure-stdlib S-expression parser supporting rectangular & `gr_arc` rounded outlines, mounting holes, top/bottom Y-axis conversion, and DNP/fiducial/test-point exclusions.
- **Eagle / Fusion Electronics**: Choose `.brd (XML)` when creating or rebuilding a project. Set a fallback thickness and preview the outline, corners, holes, exclusions and first five placements.
- **EasyEDA Standard Edition Offline Reader** ([`easyeda_std.py`](src/pcba_workbench/adapters/easyeda_std.py)): Parses Standard PCB JSON and exported CSV/ZIP packages.
- **Generic Exchange Package** ([`exchange_package.py`](src/pcba_workbench/adapters/exchange_package.py)): Folder or `.zip` containing Gerber RS-274X + Excellon drill + BOM (CSV/XLSX) + PnP CSV, with interactive column preview and custom column remapping.

### Honest Model Library, Custom STEP Verification & Parametric Builder
- **Manufacturer STEP Binding & Deterministic Verification**: Bind local `.step` files by workspace identity or project instance (`sourced_unverified`); promote to `verified` only after SolidCraft closed-solid evaluation passes `<= 0.1 mm` envelope matching against declared manufacturer nominal dimensions plus explicit confirmation.
- **B-09 Parametric Custom Part Builder**: 5 built-in SolidCraft solid templates (`box`, `cylinder`, `board_module` with dual-row headers for core boards/IMUs/OLEDs, `connector_port`, `switch_actuator`) directly from the Inspector or CLI.
- **Versioned Parametric Families (`v1.4.0`)**: Covers 0402–2512 R/C/LED, QFN/DFN, QFP/LQFP, BGA, SOIC/SOP/TSSOP, SOT-23/89/223, TO-220/252/263, SMA/B/C diodes, SMD inductors & electrolytic caps, crystals, tactile/slide switches, single & dual-row pin headers, XH, XT30, terminal blocks, and USB-C.
- **Reference-Protected Cache Manager**: Inspect, delete, and safely purge unreferenced parametric cache entries without touching custom models or historical baselines.

### In-Place Rebuild, Batch Queue & Outputs
- **In-Place Rebuild**: Preserves `model_project_id`, `model/model.sc` path, object names, and custom STEP bindings; backs up prior revisions under `history/`; discards temporary overrides cleanly and itemizes them in `diff-latest.md`.
- **Layer-Selective Generation & Feature Tree Mode**: Toggle Board, Top/Bottom Components, Through-Hole Leads, Ports, and 2D Silkscreen; choose `closed_solid` or replayable `parametric_tree` (`model_script.json` + `parameters.json`).
- **Outputs**: SolidCraft `.sc`, STEP, STL, optional 3MF / OBJ / GLB, optional **SolidWorks COM `.SLDASM/.SLDPRT`** export with mandatory OLE2 binary header validation (`D0 CF 11 E0 A1 B1 1A E1`), orthographic renders, and Markdown/CSV/JSON reports.
- **Board deliverables**: Press `Esc` to return to the board inspector or use `Ctrl+K` to export a GLB or generate a printable offline HTML dossier. It includes published checks, both coverage metrics, revision changes, available renders and BOM traceability. Select each file separately in the delivery bundle.
- **Batch Queue & Tool Doctor**: Multi-project serialized batch regeneration + read-only environment & version detection (SolidCraft / EasyEDA Pro / EasyEDA Std / SolidWorks) with SolidCraft contract self-test.

---

## Architecture

```mermaid
flowchart LR
    subgraph Inputs["L0 Input Adapters"]
        A1["EasyEDA Pro<br/>Bridge / Snapshot"]
        A2["KiCad 6/7/8<br/>.kicad_pcb"]
        A5["Eagle / Fusion<br/>.brd XML"]
        A3["EasyEDA Std<br/>JSON / Package"]
        A4["Generic Package<br/>Gerber+DRL+BOM+PnP"]
    end

    subgraph Core["Deterministic Core Engine (Python 3.11 stdlib)"]
        N["Normalized<br/>DesignSnapshot"]
        M["Model Library & Cache<br/>STEP Verify · B-09 · v1.4.0"]
        G["Geometry & Layer<br/>Placement Math"]
        D["Revision Diff &<br/>Validation Engine"]
    end

    subgraph CAD["CAD Kernel"]
        SC["SolidCraft CLI<br/>.sc · STEP · STL · 3MF · PNG"]
        SW["SolidWorks COM<br/>Optional .SLDASM (B-11)"]
    end

    subgraph UI["Open Interfaces"]
        DK["Native Desktop App<br/>Edge WebView2 / Tkinter"]
        API["Local REST API<br/>& Serial Job Queue"]
        CLI["Open CLI<br/>pcba-workbench"]
    end

    Inputs --> N --> M --> G --> SC
    SC --> D
    SC -.-> SW
    Core <--> API
    API <--> DK
    Core <--> CLI
```

### Layered Skill Taxonomy (`L0`–`L3`)
| Layer | Purpose | Location |
|---|---|---|
| **L0 Adapter** | Thin wrappers around external CAD/EDA formats & CLIs | [`adapters/`](adapters/README.md) |
| **L1 Atomic Skill** | Single deterministic, independently testable capability | [`skills/`](skills/README.md) |
| **L2 Composite Skill** | Sub-deliverable pipeline stage composed from L1 skills | [`skills/`](skills/README.md) |
| **L3 Workflow** | End-to-end user workflow (`generate-pcba`, `rebuild-pcba`) | [`workflows/`](workflows/README.md) |

---

## Quick Start

### 1. Install

```powershell
git clone https://github.com/DARKDECK-spring/pcba-3d-workbench.git
cd pcba-3d-workbench

python -m venv .venv
.\.venv\Scripts\Activate.ps1

# Core CLI & HTTP workbench (zero third-party runtime dependencies)
pip install -e .

# Recommended on Windows: lightweight Edge WebView2 native desktop window
pip install -e ".[desktop]"

# Optional: Excel (.xlsx) BOM support
pip install openpyxl
```

### 2. Check Local Environment

```powershell
pcba-workbench doctor --smoke --json
```

### 3. Run the Synthetic Demo (Generate -> In-Place Rebuild -> Inspect)

```powershell
# Generate v1 from the included public synthetic exchange package
pcba-workbench generate --project phase1-demo --input .\evals\cases\phase1-demo\input_v1

# Rebuild v2 in place on the exact same model/model.sc path and generate diff reports
pcba-workbench rebuild --project phase1-demo --input .\evals\cases\phase1-demo\input_v2

# Inspect coverage, validation, and diff summary
pcba-workbench show --project phase1-demo
```

### 4. Launch the Native Desktop Workbench

Double-click [`Start-PCBA-Desktop.cmd`](Start-PCBA-Desktop.cmd), or run:

```powershell
# Auto-select best desktop backend (Edge WebView2 first, automatic Tkinter fallback)
pcba-workbench desktop --port 8765

# Force a specific backend
pcba-workbench desktop --ui webview --port 8765
pcba-workbench desktop --ui tk --port 8765

# Or run standalone local HTTP server (add --read-only to disable UI write APIs)
pcba-workbench serve --host 127.0.0.1 --port 8765
```

---

## CLI & API Cheatsheet

### Common CLI Commands

```powershell
# Inputs & generation
pcba-workbench generate       --project demo --input .\pkg_or_zip --quality fine --feature-tree parametric_tree
pcba-workbench rebuild        --project demo --input .\pkg_v2_or_zip
pcba-workbench generate-kicad --project kicad-demo --input .\board.kicad_pcb
pcba-workbench generate-eagle --project eagle-demo --input .\board.brd --extra-export glb
pcba-workbench clearance --project demo --hole-keepout-mm 1.0 --json
pcba-workbench export-glb --project demo
pcba-workbench export-dossier --project demo --out .\review.html
pcba-workbench generate-std   --project std-demo   --input .\board.json

# Custom STEP binding, parametric custom builder (B-09) & deterministic verification
pcba-workbench model bind-step --step .\part.step --footprint R1206 --json
pcba-workbench model create-parametric --template board_module --params-json '{"length_mm":28,"width_mm":12}' --footprint "Module:Core" --json
pcba-workbench model verify --model-key <model_key> --nominal-size-mm 3.2 1.6 0.55 --confirm-verified --json

# Cache, history, batch & optional SolidWorks export
pcba-workbench cache list --json
pcba-workbench cache purge --json
pcba-workbench revisions --project demo --json
pcba-workbench diff --project demo --from <revA> --to <revB>
pcba-workbench batch-regenerate --projects demo demo2 --quality fine --json
pcba-workbench export-sld --project demo --json
```

### Key Localhost REST API Endpoints

All mutating endpoints (except the CORS-guarded EasyEDA Pro `POST /api/import`) require a per-session `X-Workbench-Token` obtained from same-origin `GET /api/bootstrap` on `127.0.0.1`. See [ADR-0007](docs/decisions/0007-wave3.md) and [ADR-0008](docs/decisions/0008-wave7.md) for full contracts.

| Endpoint | Purpose |
|---|---|
| `GET /api/bootstrap`, `/api/doctor`, `POST /api/doctor/smoke` | Session bootstrap, tool version probe & SolidCraft contract self-test |
| `GET /api/projects`, `/api/project/<id>`, `/api/project/<id>/scene` | Project catalog, details & full 3D/2D CAD scene manifest |
| `POST /api/projects/preview-input`, `/api/projects/generate`, `/api/project/<id>/rebuild` | Input preview, async generation & in-place rebuild |
| `GET/PUT/DELETE /api/project/<id>/overrides`, `POST /api/project/<id>/regenerate` | Temporary manual overrides & layer/settings regeneration |
| `GET /api/project/<id>/revisions`, `/api/project/<id>/diff`, `POST /api/project/<id>/section-render` | Revision history, arbitrary snapshot diff & B-Rep section renders |
| `GET /api/models/cache`, `/api/models/templates`, `POST /api/models/bind-step\|create-parametric\|verify` | Cache inspection, B-09 parametric builder & STEP verification |
| `POST /api/projects/batch-regenerate`, `GET /api/batches`, `POST /api/project/<id>/export-sld` | Multi-project batch queue & optional SolidWorks COM export |
| `GET /api/project/<id>/clearance?hole_keepout_mm=1.0` | Checks visible envelopes with saved manual placements. The scene includes the default check in `clearance`. |
| `POST /api/project/<id>/export-glb`, `POST /api/project/<id>/export-dossier` | Send an empty object to get file metadata and a download URL. The bundle accepts `glb` and `dossier` for existing exports. |

Preview, generate and rebuild accept `adapter="eagle_brd"` for Eagle 6+ and Fusion Electronics XML boards with rectangular or equal-radius rounded Dimension outlines. Missing thickness triggers a warning and defaults to 1.6 mm.

Each publication includes `reports/clearance.md` and `reports/clearance.json`. These advisory checks use visible axis-aligned envelopes, with a default 0.05 mm tolerance for penetration and overhang. Port overhangs are informational. Export the offline HTML dossier again after publishing a new assembly.

---

## Verification Status & Honesty Policy

Every component instance carries an explicit, auditable status:

| Status | Meaning | Counted in Total Coverage (>= 95% target) | Counted in Verified Coverage |
|---|---|---|---|
| `verified` | Matched to manufacturer/custom STEP and passed deterministic closed-solid & `<= 0.1 mm` envelope check + explicit confirmation | Yes | **Yes** |
| `sourced_unverified` | Manufacturer/custom STEP or parametric custom model imported, pending nominal confirmation | Yes | No |
| `approx_unverified` | Automatically generated parametric envelope from footprint rules | Yes | No |
| `missing` | No geometry available or insufficient identity; shown as a red ghost marker only | **No** | No |

- **Coordinate System**: Right-handed, millimeters, Z-up; XY origin at board outline AABB center; PCB top face at `Z = 0` (`board` occupies `[-thickness, 0]`, top parts `+Z`, bottom parts `-Z`).
- **Accuracy Targets**: Key dimensions `<= 0.1 mm` and rotation `<= 0.5°` (evaluated deterministically for `verified` instances; approximations are reported separately and never used to claim manufacturer accuracy).

---

## Project Structure & Documentation

```text
pcba-3d-workbench/
├── src/pcba_workbench/          # Python 3.11 core engine, adapters, API, desktop shell & web_static UI
├── extensions/easyeda-pcba3d/   # EasyEDA Pro one-click bridge extension source & packager
├── knowledge/                   # Versioned parametric_families.json (v1.4.0)
├── evals/cases/phase1-demo/     # Public synthetic exchange packages (v1 & v2)
├── adapters/ skills/ workflows/ # Open L0-L3 capability cards
├── tests/                       # 103 automated unit, API, CAD & WebView2 integration tests
├── docs/                        # Requirements, architecture, ADRs & desktop/web guides
├── Start-PCBA-Desktop.cmd       # Zero-console Windows launcher
└── pyproject.toml               # Package metadata (stdlib-only core + optional [desktop])
```

- [Requirements Baseline](docs/01-requirements-baseline.md) · [ABCD Scope](docs/02-abcd-scope.md) · [Skill Taxonomy](docs/03-skill-taxonomy.md)
- [MVP Specification](docs/05-mvp-spec.md) · [System Architecture](docs/06-architecture.md) · [Open Questions](docs/04-open-questions.md)
- [Native Desktop Workbench Guide](docs/13-desktop-app.md) · [Local Web Preview Guide](docs/11-web-workbench.md) · [EasyEDA Pro Bridge Guide](docs/12-easyeda-bridge.md)
- [Architecture Decision Records (`docs/decisions/`)](docs/decisions/0008-wave7.md) · [Changelog](CHANGELOG.md) · [Contributing](CONTRIBUTING.md)

---

## Testing

```powershell
# Full regression suite (103 tests on Windows with SolidCraft CLI & Edge WebView2)
python -m unittest discover -s tests -t . -v
```

---

## License

Released under the [MIT License](LICENSE). Copyright (c) 2026 DARKDECK-spring.
