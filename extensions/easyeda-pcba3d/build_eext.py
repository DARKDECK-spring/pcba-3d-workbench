"""Build the EasyEDA Pro .eext archive for the PCBA 3D Workbench bridge extension.

.eext is a zip of the extension manifest + entry bundle + logo (see official pro-api-sdk
packaging): the manifest entry ``./dist/index`` resolves to ``dist/index.js``; the bundle
is a plain IIFE assigning ``var edaEsbuildExportName = (...)();``.
"""
from __future__ import annotations

import json
import shutil
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def main() -> None:
    manifest = json.loads((ROOT / "extension.json").read_text(encoding="utf-8"))
    version = manifest["version"]
    name = manifest["name"]
    dist = ROOT / "dist"
    dist.mkdir(exist_ok=True)
    shutil.copyfile(ROOT / "src" / "index.js", dist / "index.js")
    out_dir = ROOT / "build" / "dist"
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / f"{name}_v{version}.eext"
    files = ["extension.json", "dist/index.js", "images/logo.png", "README.md"]
    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for rel in files:
            p = ROOT / rel
            if not p.is_file():
                raise SystemExit(f"missing extension file: {rel}")
            z.write(p, rel)
    # Also keep a stable, version-less copy next to the versioned archive for easy import.
    stable = out_dir / f"{name}.eext"
    shutil.copyfile(out, stable)
    print(f"built {out} ({out.stat().st_size} bytes)")
    print(f"copy  {stable}")


if __name__ == "__main__":
    main()
