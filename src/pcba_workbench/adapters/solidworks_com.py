"""Optional Windows COM conversion. No SolidWorks process is started during discovery."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import time
from contextlib import ExitStack
from pathlib import Path

from ..doctor import discover_solidworks
from ..errors import ToolError

OLE2_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"


def verify_ole2_solidworks_file(path):
    """Check the container signature, not the internal model geometry."""
    try:
        with Path(path).open("rb") as stream:
            if stream.read(8) != OLE2_MAGIC:
                raise ToolError(f"SolidWorks 文件为空或不是 OLE2 复合文档，拒绝伪装的 STEP：{path}")
    except OSError as exc:
        raise ToolError(f"SolidWorks 输出缺失或无法读取：{path}") from exc
    return True


_COM_SCRIPT = r"""
param([string]$StepPath, [string]$AssemblyPath)
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$sw = $null
$owned = $false
$previous = $null
$imported = $null
$before = @()
$folder = Split-Path -Parent $AssemblyPath
$prefix = [IO.Path]::GetFileNameWithoutExtension($AssemblyPath)
$saved = @{}
function Get-DocumentKind($doc) {
    # Avoid System.Object.GetType hiding the IModelDoc2 dispatch method.
    return $doc.GetType().InvokeMember('GetType', 'InvokeMethod', $null, $doc, $null)
}
function Save-NativeDocument($doc, $destination) {
    if ($before -contains $doc) { throw 'Refusing to save an existing document' }
    $code = 0
    $warn = 0
    $ok = $doc.Extension.SaveAs3($destination, 0, 1, $null, $null, [ref]$code, [ref]$warn)
    if (!$ok -or $code -ne 0) { throw "SaveAs3 failed ($code, $warn): $destination" }
}
function Save-Children($assembly) {
    foreach ($component in $assembly.GetComponents($true)) {
        $child = $component.GetModelDoc2()
        if (!$child -or $before -contains $child) { throw 'Unresolved or already open component' }
        if ($saved.ContainsKey($child)) { continue }
        $kind = Get-DocumentKind $child
        if ($kind -eq 2) { Save-Children $child }
        elseif ($kind -ne 1) { throw 'Unsupported component type' }
        $ext = if ($kind -eq 1) { 'SLDPRT' } else { 'SLDASM' }
        $name = '{0}-ref-{1:D5}.{2}' -f $prefix, ($saved.Count+1), $ext
        $file = Join-Path $folder $name
        Save-NativeDocument $child $file
        $saved[$child] = $file
    }
}
try {
    try { $sw = [Runtime.InteropServices.Marshal]::GetActiveObject('SldWorks.Application') }
    catch {
        $existing = @(Get-Process -Name SLDWORKS -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Id)
        $sw = New-Object -ComObject SldWorks.Application
        $owned = $existing -notcontains $sw.GetProcessID() -and !$sw.UserControl -and $sw.GetDocumentCount() -eq 0
        if ($owned) { $sw.Visible = $false }
    }
    $previous = $sw.ActiveDoc
    $before = @($sw.GetDocuments())
    foreach ($open in $before) {
        if ($open -and ([IO.Path]::GetFileNameWithoutExtension($open.GetTitle()) -eq $prefix -or
            $open.GetTitle().StartsWith("$prefix-ref-"))) { throw 'Conflicting document already open' }
    }
    $code = 0
    $doc = $sw.LoadFile4($StepPath, '', $null, [ref]$code)
    if (!$doc -or $before -contains $doc) { throw "LoadFile4 did not create a document ($code)" }
    $imported = $doc
    if ($code -ne 0 -or (Get-DocumentKind $doc) -ne 2) {
        throw "Expected a STEP assembly ($code). Check STEP import and 3D Interconnect settings."
    }
    Save-Children $doc
    if (!$saved.Count) { throw 'No assembly components' }
    Save-NativeDocument $doc $AssemblyPath
    foreach ($component in $doc.GetComponents($false)) {
        if ($saved.Values -notcontains $component.GetPathName()) { throw 'Unresolved native reference' }
    }
} finally {
    try {
        if ($imported) { $sw.CloseDoc($imported.GetTitle()) }
    } finally {
        if ($owned -and !$sw.UserControl -and $sw.GetDocumentCount() -eq 0) { $sw.ExitApp() }
        elseif ($previous) {
            $code = 0
            $null = $sw.ActivateDoc3($previous.GetTitle(), $false, 2, [ref]$code)
        }
    }
}
"""


def _publish(files, folder, backup):
    with ExitStack() as undo:
        for src in files:
            dst = folder / src.name
            if dst.is_symlink():
                raise ToolError(f"拒绝覆盖链接 {dst}")
            if dst.exists():
                if not dst.is_file():
                    raise ToolError(f"SolidWorks 输出路径不可写 {dst}")
                shutil.copyfile(dst, backup / src.name)
                undo.callback(os.replace, backup / src.name, dst)
            else:
                undo.callback(dst.unlink, missing_ok=True)
            src.replace(dst)
            if dst.suffix.lower() in (".sldasm", ".sldprt"):
                verify_ole2_solidworks_file(dst)
        undo.pop_all()


def export_step_to_sldasm(step_path, out_sldasm_path, *, solidworks_exe=None, timeout_s=180, runner=None):
    start = time.monotonic()
    step = Path(step_path).expanduser().resolve()
    out = Path(out_sldasm_path).expanduser().absolute()
    if not step.is_file() or not step.stat().st_size or step.suffix.lower() not in (".step", ".stp"):
        raise ToolError(f"STEP 输入不存在、为空或扩展名错误：{step}")
    if out.suffix.lower() != ".sldasm" or out.resolve() != out:
        raise ToolError("请选择本机 .SLDASM 输出路径")
    if not discover_solidworks(solidworks_exe):
        raise ToolError("未检测到 SolidWorks，请检查本机安装和设置中的 SLDWORKS.exe 路径")
    try:
        out.parent.mkdir(parents=True, exist_ok=True)
        # Keep the complete set together. Superseded or partial files cannot satisfy this run.
        with tempfile.TemporaryDirectory(dir=out.parent, prefix=".sld-") as tmp:
            folder = Path(tmp)
            script = folder / "convert.ps1"
            script.write_text(_COM_SCRIPT, encoding="utf-8-sig")
            target = folder / out.name
            before = step.stat()
            cmd = ["powershell.exe", "-NoProfile", "-NonInteractive", "-STA", "-File",
                   str(script), str(step), str(target)]
            proc = (runner or subprocess.run)(cmd, capture_output=True, text=True, encoding="utf-8",
                                              errors="replace", timeout=timeout_s,
                                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            if proc.returncode:
                raise ToolError(f"SolidWorks COM 导出失败 ({proc.returncode})：{(proc.stderr or proc.stdout or '')[:1500]}")
            verify_ole2_solidworks_file(target)
            refs = sorted(f for f in folder.iterdir() if f != target and f.suffix.lower() in {".sldprt", ".sldasm"})
            parts = [str(out.parent / p.name) for p in refs if p.suffix.lower() == ".sldprt"]
            if not parts:
                raise ToolError("SolidWorks 未输出关联的 .SLDPRT 零件")
            for ref in refs:
                verify_ole2_solidworks_file(ref)
            if step.stat().st_mtime_ns != before.st_mtime_ns:
                raise ToolError("导出期间 STEP 已更新，请重新导出")
            index = target.with_suffix(".sld-index.json")
            index.write_text(json.dumps(dict(step_mtime_ns=before.st_mtime_ns, step_bytes=before.st_size,
                                             references=[p.name for p in refs])), encoding="utf-8")
            backup = folder / "previous"
            backup.mkdir()
            _publish([*refs, target, index], out.parent, backup)
    except subprocess.TimeoutExpired as exc:
        raise ToolError(f"SolidWorks COM 超时（{timeout_s}s），请检查导入选项或许可窗口") from exc
    except (OSError, subprocess.SubprocessError) as exc:
        raise ToolError(f"SolidWorks 导出失败：{exc}") from exc
    return dict(sldasm=str(out), sldprt_files=parts, bytes=out.stat().st_size,
                verified_ole2=True, elapsed_seconds=round(time.monotonic()-start, 3))
