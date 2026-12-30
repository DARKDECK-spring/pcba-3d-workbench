"""Local tool inventory. Only the SolidCraft command-line adapter executes a program."""
from __future__ import annotations

import ctypes
import json
import math
import os
import shutil
import tempfile
import time
from pathlib import Path
from typing import Any

from .adapters.easyeda_pro import discover_lceda_pro
from .adapters.solidcraft_cli import SolidCraftCLI
from .domain import Board, Hole, utc_now
from .errors import ProjectError, ToolError, WorkbenchError
from .geometry import build_board_script, expected_board_volume_mm3
from .renders import _read_png


def load_settings(workspace_dir: str | Path) -> dict[str, Any]:
    path = Path(workspace_dir).expanduser() / "settings.json"
    settings = dict(solidcraft_cli="", lceda_pro="", lceda_std="", solidworks="", theme="system",
                    default_exports=["step", "stl"], export_quality="standard", last_verified_versions={})
    if path.is_file():
        try:
            data = json.loads(path.read_text(encoding="utf-8-sig"))
        except ValueError as exc:
            raise ProjectError(f"无法解析 {path}") from exc
        if not isinstance(data, dict) or not isinstance(data.get("last_verified_versions", {}), dict):
            raise ProjectError(f"设置格式错误 {path}")
        settings.update(data)
    return settings


def save_settings(workspace_dir: str | Path, data: dict[str, Any]) -> None:
    workspace = Path(workspace_dir).expanduser()
    workspace.mkdir(parents=True, exist_ok=True)
    settings = load_settings(workspace) | data
    with tempfile.TemporaryDirectory(dir=workspace) as tmp:
        path = Path(tmp) / "settings.json"
        path.write_text(json.dumps(settings, ensure_ascii=False, indent=2, default=os.fspath), encoding="utf-8")
        os.replace(path, workspace / path.name)


def _file_version(path: Path) -> str | None:
    """Read the fixed file version resource, without loading the application."""
    if os.name != "nt":
        return None
    api = ctypes.windll.version
    size = api.GetFileVersionInfoSizeW(str(path), None)
    if not size:
        return None
    buf = ctypes.create_string_buffer(size)
    ptr = ctypes.POINTER(ctypes.c_uint32)()
    length = ctypes.c_uint()
    if (api.GetFileVersionInfoW(str(path), 0, size, buf)
            and api.VerQueryValueW(buf, "\\", ctypes.byref(ptr), ctypes.byref(length))
            and length.value >= 16 and ptr[0] == 0xFEEF04BD):
        return ".".join(map(str, (*divmod(ptr[2], 65536), *divmod(ptr[3], 65536))))
    return None


def _find_app(name: str, configured: str, candidates: list[Path]) -> Path | None:
    if configured:
        candidate = Path(configured).expanduser()
        candidates = [candidate / name if candidate.is_dir() else candidate]
    else:
        found = shutil.which(name)
        if found:
            candidates.insert(0, Path(found))
        if os.name == "nt":
            import winreg
            for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
                try:
                    key = rf"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\{name}"
                    with winreg.OpenKey(hive, key) as handle:
                        candidates.insert(0, Path(winreg.QueryValueEx(handle, "")[0].strip('"')))
                except OSError:
                    pass
    return next((p.resolve() for p in candidates if p.is_file()), None)


def discover_solidworks(configured=None):
    program_files = Path(os.environ.get("ProgramFiles", r"C:\Program Files"))
    return _find_app("SLDWORKS.exe", configured, [
        program_files / "SOLIDWORKS Corp" / "SOLIDWORKS" / "SLDWORKS.exe",
        *Path("D:/").glob("SW*/SOLIDWORKS/SLDWORKS.exe")])


def _inventory(path: Path | None, *, sw: bool = False) -> dict[str, Any]:
    if not path:
        return {"status": "not_detected", "path": None, "version": None}
    version = _file_version(path)
    result = {"path": str(path), "version": version, "status": "untested"}
    if not sw:
        package = path.parent / "resources" / "app" / "package.json"
        try:
            build = json.loads(package.read_text(encoding="utf-8-sig"))["version"]
            if isinstance(build, str):
                result.update(package_version=build, version=build)
        except (OSError, ValueError, KeyError, TypeError):
            pass
    return result


def _smoke(cli: SolidCraftCLI, workspace: Path) -> dict[str, Any]:
    start = time.perf_counter()
    board = Board(10, 8, 2, [Hole(0, 0, 2)])
    expected = expected_board_volume_mm3(board)
    result = {"status": "failed", "expected_volume_mm3": expected}
    try:
        workspace.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="doctor-", dir=workspace) as tmp:
            root = Path(tmp)
            script = root / "probe.json"
            design = root / "probe.sc"
            script.write_text(json.dumps(build_board_script(board)), encoding="utf-8")
            cli.run_script(script, cwd=root, save=design, outs=[root / "probe.step", root / "probe.stl"])
            bodies = cli.eval_path(design, root / "probe.eval.json")["bodies"]
            if len(bodies) != 1:
                raise ToolError("自检应只有一个板体")
            volume = float(bodies[0]["volume_mm3"])
            result.update(volume_mm3=volume, closed=bodies[0]["closed"])
            if not result["closed"] or not math.isclose(volume, expected, abs_tol=0.01):
                raise ToolError("自检板体未封闭或孔体积偏差过大")
            png = root / "probe.png"
            cli.snapshot(design, png, width=480, height=360, timeout_s=60)
            width, rows = _read_png(png)
            if (width, len(rows)) != (480, 360) or not all((root / f"probe.{ext}").stat().st_size
                                                           for ext in ("step", "stl")):
                raise ToolError("快照尺寸或导出文件错误")
            result["status"] = "passed"
    except (WorkbenchError, OSError, ValueError, TypeError, KeyError) as exc:
        result["error"] = str(exc)
    result["elapsed_seconds"] = round(time.perf_counter() - start, 4)
    return result


def detect_environment(workspace_dir: str | Path, run_smoke: bool = False, *,
                       solidcraft_cli: str | None = None, lceda_pro: str | None = None) -> dict[str, Any]:
    workspace = Path(workspace_dir).expanduser().resolve()
    settings = load_settings(workspace)
    program_files = Path(os.environ.get("ProgramFiles", r"C:\Program Files"))
    local = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "Programs"
    pro = lceda_pro or settings["lceda_pro"]
    try:
        pro_path = _find_app("lceda-pro.exe", pro, []) if pro else discover_lceda_pro()
    except ToolError:
        pro_path = None
    std_path = _find_app("lceda.exe", settings["lceda_std"], [
        base / app / exe for base in (program_files, local)
        for app, exe in (("LCEDA", "lceda.exe"), ("嘉立创EDA", "lceda.exe"), ("EasyEDA", "easyeda.exe"))])
    sw_path = discover_solidworks(settings["solidworks"])
    sc = {"path": None, "version": None, "version_changed": False, "status": "not_detected",
          "smoke": {"status": "not_run"}}
    result = {"solidcraft": sc, "lceda_pro": _inventory(pro_path),
              "lceda_std": _inventory(std_path), "solidworks": _inventory(sw_path, sw=True)}
    verified = settings["last_verified_versions"]
    configured = solidcraft_cli or settings["solidcraft_cli"]
    try:
        if configured and not Path(configured).expanduser().is_file():
            raise ToolError(f"SolidCraft CLI 路径不存在 {configured}")
        cli = SolidCraftCLI(configured, timeout_s=60)
        sc["path"] = str(cli.executable)
        version = cli.version()
        if not version or version == "unknown":
            raise ToolError("未能读取 SolidCraft CLI 版本")
        last = verified.get("solidcraft") or verified.get("solidcraft_cli")
        sc.update(version=version, version_changed=bool(last and last != version),
                  status="supported" if version in ("0.44.1", last) else "untested")
        prior = settings.get("last_smoke", {})
        if prior.get("version") == version and prior.get("status") == "failed":
            sc["status"] = "incompatible"
        if run_smoke:
            smoke = sc["smoke"] = _smoke(cli, workspace)
            if smoke["status"] == "passed":
                sc["status"] = "supported"
                verified["solidcraft"] = version
            else:
                sc["status"] = "incompatible"
            save_settings(workspace, {"last_verified_versions": verified,
                                      "last_smoke": dict(smoke, version=version, checked_at=utc_now())})
    except (ToolError, OSError) as exc:
        sc.update(status="incompatible" if sc["path"] else "not_detected", error=str(exc))
    return result
