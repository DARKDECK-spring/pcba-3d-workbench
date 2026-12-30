"""L0 adapter for the installed SolidCraft CLI (Phase 1 verified against 0.44.1).

Only the narrow command surface validated by the Phase 0 spike is wrapped here.
Commands and arguments were read from `solidcraft-cli --help` / `commands` on 0.44.1.
The doctor module probes the contract. This class normalises subprocess failures into ToolError.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

from ..errors import ToolError

CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def discover_solidcraft_cli(explicit: str | Path | None = None) -> Path:
    candidates: list[Path] = []
    if explicit:
        candidates.append(Path(explicit).expanduser())
    env = os.environ.get("PCBA_WORKBENCH_SOLIDCRAFT_CLI") or os.environ.get("SOLIDCRAFT_CLI")
    if env:
        candidates.append(Path(env).expanduser())
    which = shutil.which("solidcraft-cli")
    if which:
        candidates.append(Path(which))
    candidates.extend(
        [
            Path(r"E:\SolidCraft\solidcraft-cli.exe"),
            Path(r"C:\Program Files\SolidCraft\solidcraft-cli.exe"),
        ]
    )
    for c in candidates:
        if c.is_file():
            return c.resolve()
    raise ToolError(
        "未找到 SolidCraft CLI。请安装 SolidCraft 0.44.1+ 或通过 --solidcraft / "
        "PCBA_WORKBENCH_SOLIDCRAFT_CLI 指定 solidcraft-cli.exe 路径。"
    )


class SolidCraftCLI:
    def __init__(self, executable: str | Path | None = None, timeout_s: int = 300):
        self.executable = discover_solidcraft_cli(executable)
        if self.executable.name.lower() in {"sldworks.exe", "lceda.exe", "lceda-pro.exe", "solidcraft.exe", "easyeda.exe"}:
            raise ToolError("请选择 SolidCraft CLI，禁止运行图形程序")
        self.timeout_s = timeout_s
        self._version: str | None = None

    def _invoke(self, args: list[str], cwd: Path | None = None, timeout_s: int | None = None) -> subprocess.CompletedProcess[str]:
        cmd = [str(self.executable), *args]
        try:
            proc = subprocess.run(
                cmd,
                cwd=str(cwd) if cwd else None,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout_s or self.timeout_s,
                creationflags=CREATE_NO_WINDOW,
            )
        except FileNotFoundError as exc:
            raise ToolError(f"SolidCraft CLI 不存在：{self.executable}") from exc
        except subprocess.TimeoutExpired as exc:
            raise ToolError(f"SolidCraft CLI 超时（>{timeout_s or self.timeout_s}s）：{' '.join(args[:3])}") from exc
        if proc.returncode != 0:
            stderr = (proc.stderr or "").strip()
            stdout = (proc.stdout or "").strip()
            detail = stderr or stdout or "无输出"
            raise ToolError(
                f"SolidCraft CLI 失败（exit={proc.returncode}）：{' '.join(args[:4])}\n{detail[:3000]}"
            )
        return proc

    def version(self) -> str:
        if self._version is None:
            proc = self._invoke(["--version"])
            text = (proc.stdout or proc.stderr or "").strip()
            line = text.splitlines()[-1].strip() if text else "unknown"
            self._version = line.removeprefix("solidcraft-cli ").strip() or "unknown"
        return self._version

    def info(self) -> dict[str, Any]:
        return {"executable": str(self.executable), "version": self.version()}

    def run_script(
        self,
        script: Path,
        cwd: Path,
        *,
        in_design: Path | None = None,
        save: Path | None = None,
        outs: list[Path] | None = None,
        json_out: Path | None = None,
        results: bool = True,
        quiet: bool = True,
        timeout_s: int | None = None,
        quality: str | None = None,
    ) -> Any:
        """Run a SolidCraft JSON command script and return parsed --json-out (if requested)."""
        args = ["run", str(script)]
        if quality:
            args += ["--quality", quality]
        if in_design is not None:
            args += ["--in", str(in_design)]
        if save is not None:
            args += ["--save", str(save)]
        for out in outs or []:
            args += ["--out", str(out)]
        if results:
            args.append("--results")
        if json_out is not None:
            args += ["--json-out", str(json_out)]
        if quiet:
            args.append("--quiet")
        self._invoke(args, cwd=cwd, timeout_s=timeout_s)
        if json_out is not None:
            result_path = json_out if json_out.is_absolute() else (cwd / json_out)
            if not result_path.is_file():
                raise ToolError(f"SolidCraft 成功退出但未写出结果 JSON：{result_path}")
            try:
                return json.loads(result_path.read_text(encoding="utf-8"))
            except json.JSONDecodeError as exc:
                raise ToolError(f"SolidCraft 结果 JSON 无法解析：{result_path}: {exc}") from exc
        return None

    def eval_path(self, path: Path, json_out: Path | None = None, *, timeout_s: int | None = None) -> dict[str, Any]:
        args = ["eval", str(path)]
        if json_out is not None:
            args += ["--json-out", str(json_out)]
        self._invoke(args, timeout_s=timeout_s)
        if json_out is None:
            raise ValueError("json_out is required in this wrapper")
        if not json_out.is_file():
            raise ToolError(f"SolidCraft eval 未写出结果：{json_out}")
        try:
            return json.loads(json_out.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise ToolError(f"SolidCraft eval 结果无法解析：{json_out}: {exc}") from exc

    def snapshot(
        self,
        design: Path,
        out_png: Path,
        *,
        view: str = "iso",
        width: int = 1600,
        height: int = 1200,
        no_grid: bool = True,
        no_axes: bool = True,
        timeout_s: int | None = None,
        section: str | None = None,
        body_styles: list[str] | None = None,
        camera: dict[str, Any] | None = None,
        quality: str | None = None,
    ) -> dict[str, Any]:
        args = ["snapshot", "--in", str(design), "--out", str(out_png), "--width", str(width), "--height", str(height)]
        args += ["--camera", json.dumps(camera, separators=(",", ":"))] if camera is not None else ["--view", view]
        if section:
            args += ["--section", section]
        for style in body_styles or []:
            args += ["--body", style]
        if quality:
            args += ["--quality", {"standard": "normal", "finest": "ultra"}.get(quality, quality)]
        if no_grid:
            args.append("--no-grid")
        if no_axes:
            args.append("--no-axes")
        proc = self._invoke(args, timeout_s=timeout_s or max(self.timeout_s, 180))
        if not out_png.is_file() or out_png.stat().st_size == 0:
            raise ToolError(f"SolidCraft snapshot 未生成图片：{out_png}\n{(proc.stdout or proc.stderr or '')[:1000]}")
        return {"path": str(out_png), "bytes": out_png.stat().st_size, "view": "camera" if camera is not None else view,
                "width": width, "height": height}
