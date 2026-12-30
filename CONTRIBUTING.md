# Contributing to PCBA 3D Workbench

Thank you for your interest in **PCBA 3D Workbench**! This project is an open, local-first engineering tool for mechanical nominal 3D PCBA reconstruction, in-place revision updates, and honest verification traceability.

## Development Setup

```powershell
# Clone the repository
git clone https://github.com/DARKDECK-spring/pcba-3d-workbench.git
cd pcba-3d-workbench

# Create a Python 3.11+ virtual environment
python -m venv .venv
.\.venv\Scripts\Activate.ps1

# Install in editable mode (core has zero mandatory third-party dependencies)
pip install -e .

# Optional: install lightweight Edge WebView2 desktop shell support (Windows)
pip install -e ".[desktop]"
```

> **Note:** Full CAD geometry generation and integration tests use [SolidCraft CLI](https://solidcraft.dev) (`solidcraft-cli`). Pure-Python parsing, geometry math, REST API, and offline asset tests run without a CAD kernel.

## Running Tests

### Portable tests (no CAD binary required — matches GitHub Actions CI)

```powershell
python -m compileall -q src tests extensions/easyeda-pcba3d/build_eext.py
python -m unittest -v tests.test_exchange_parser tests.test_easyeda_adapter tests.test_geometry tests.test_workbench_web
```

### Full regression suite (Windows + SolidCraft CLI + WebView2)

```powershell
python -m unittest discover -s tests -t . -v
```

### Frontend JS syntax check

```powershell
Get-ChildItem src\pcba_workbench\web_static -Recurse -Filter *.js | ForEach-Object { node --check $_.FullName }
```

## Architecture & Engineering Principles

1. **Deterministic Geometry Only**: Coordinates, board outlines, drill holes, transforms, diffs, and dimensional checks must be computed by deterministic code or the CAD kernel — never guessed heuristically.
2. **Honest Provenance & Verification**: Never label a parametric approximation (`approx_unverified`) or unverified import (`sourced_unverified`) as `verified`. Promotion to `verified` requires deterministic closed-solid B-Rep checks within `<= 0.1 mm` against declared manufacturer nominal dimensions plus explicit confirmation.
3. **Offline-First & Lightweight**: Keep core runtime dependencies minimal (`dependencies = []` in `pyproject.toml`) and keep `web_static/` 100% self-contained with zero external CDN links or remote fonts.
4. **Layered Capability Taxonomy (`L0`–`L3`)**:
   - `adapters/` (**L0**): Thin wrappers for external tools and formats (`exchange-package`, `easyeda-pro`, `kicad-pcb`, `solidcraft-cli`, `solidworks-com`).
   - `skills/` (**L1/L2**): Atomic and composite capabilities with explicit input/output contracts and skill cards.
   - `workflows/` (**L3**): End-to-end user workflows (`generate-pcba`, `rebuild-pcba`).
   - `knowledge/` & `evals/`: Versioned parametric rules and synthetic test fixtures.
5. **Privacy & Fixture Safety**: Never commit real proprietary PCB designs, `.epro2` archives, local machine paths, credentials, or `workspace/` artifacts. Use synthetic fixtures under `evals/` and temporary directories (`tempfile.TemporaryDirectory`) in tests.

## Pull Request Checklist

- [ ] Changes stay within the project's mechanical-nominal scope (no electrical/FEA simulation or solid solder/copper-trace bloat).
- [ ] New or modified features include automated unit tests and pass `unittest`.
- [ ] Frontend changes pass `node --check` and offline asset tests (no external URLs).
- [ ] Relevant docs (`README.md`, `README.zh-CN.md`, `CHANGELOG.md`, ADRs, or Skill/Adapter cards) are updated.
