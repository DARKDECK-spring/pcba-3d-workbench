"""Optional Windows WebView2 host. No webview or .NET imports on the core path."""
from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
import threading
from importlib import metadata
from pathlib import Path
from urllib.parse import urlsplit

from .doctor import load_settings, save_settings
from .errors import WorkbenchError
from .web import create_server


class DesktopBridgeAPI:
    def __init__(self, workspace_dir, port, window=None):
        self._workspace = Path(workspace_dir).resolve()
        self._port = port
        self._window = window
        self._layout = None

    def remember_layout(self, layout):
        """Mirror the private WebView's localStorage until normal window close."""
        self._check_page()
        sizes = ("left", "right", "bottom")
        flags = ("leftClosed", "rightClosed", "bottomClosed")
        if (not isinstance(layout, dict) or set(layout) != set(sizes + flags)
                or any(type(layout[k]) is not int or not 100 <= layout[k] <= 10000 for k in sizes)
                or any(type(layout[k]) is not bool for k in flags)):
            raise ValueError("无效的停靠面板布局")
        self._layout = layout

    def _check_page(self):
        if self._window is not None:
            url = urlsplit(self._window.get_current_url() or "")
            if (url.scheme, url.netloc, url.path) != ("http", f"127.0.0.1:{self._port}", "/"):
                raise PermissionError("只允许本机工作台主页使用桌面接口")

    def _invoke(self, action):
        # pywebview dispatches JS API calls on worker threads. Native dialogs and
        # the clipboard need the owning WinForms STA thread.
        from System import Action
        result = []
        self._window.native.Invoke(Action(lambda: result.append(action())))
        return result[0]

    def _pick(self, title, filters=None):
        self._check_page()

        def show():
            from System.Windows.Forms import DialogResult, FolderBrowserDialog, OpenFileDialog
            dialog = FolderBrowserDialog() if filters is None else OpenFileDialog()
            try:
                if filters is None:
                    dialog.Description = title
                else:
                    dialog.Title = title
                    dialog.Filter = filters
                if dialog.ShowDialog(self._window.native) == DialogResult.OK:
                    return str(dialog.SelectedPath if filters is None else dialog.FileName)
                return None
            finally:
                dialog.Dispose()

        return self._invoke(show)

    def pick_folder(self, title="选择文件夹"):
        return self._pick(title)

    def pick_file(self, title="选择文件", filetypes=None):
        filters = []
        for item in filetypes or ["所有文件 (*.*)"]:
            if isinstance(item, (tuple, list)):
                label, pattern = item
            else:
                match = re.fullmatch(r"(.+?)\s*\((.+)\)", item)
                label, pattern = match.groups() if match else (item, item)
            filters.extend([label, pattern.replace(" ", ";")])
        return self._pick(title, "|".join(filters))

    def _path(self, path):
        self._check_page()
        if not path or str(path).replace("/", "\\").startswith("\\\\"):
            raise ValueError("请指定本机路径")
        return Path(path).expanduser().resolve(strict=True)

    def open_path(self, path):
        target = self._path(path)
        if target.suffix.lower() == ".html" and target.is_file():
            # Open only the single published review through the CSP-protected media route.
            project = target.parent.parent
            if (project.parent != self._workspace / "projects" or target != project / "reports/dossier.html"
                    or not re.fullmatch(r"[a-z0-9][a-z0-9-]*", project.name)):
                raise ValueError("只允许打开项目的工程审查册")
            os.startfile(f"http://127.0.0.1:{self._port}/media/{project.name}/reports/dossier.html")
            return True
        if not target.is_dir() and target.suffix.lower() not in {".sc", ".step", ".stp", ".stl", ".3mf", ".png", ".glb"}:
            raise ValueError("只允许打开模型、渲染图或文件夹")
        os.startfile(str(target))
        return True

    def reveal_in_explorer(self, path):
        target = self._path(path)
        subprocess.Popen(["explorer.exe", "/select,", str(target)])
        return True

    def copy_text(self, text):
        self._check_page()

        def copy():
            from System.Windows.Forms import Clipboard
            if text:
                Clipboard.SetText(str(text))
            else:
                Clipboard.Clear()
            return True

        return self._invoke(copy)

    def get_desktop_info(self):
        self._check_page()
        try:
            version = metadata.version("pywebview")
        except metadata.PackageNotFoundError:
            version = None
        return dict(backend="webview2", pywebview_version=version, workspace=str(self._workspace), port=self._port)


def _geometry(workspace):
    saved = load_settings(workspace).get("window_geometry") or {}
    return dict(width=max(1120, int(saved.get("width", 1440))), height=max(720, int(saved.get("height", 900))),
                x=saved.get("x"), y=saved.get("y"), maximized=bool(saved.get("maximized")))


def _save_geometry(workspace, window, layout=None):
    form = window.native
    state = str(form.WindowState)
    bounds = form.Bounds if state == "Normal" else form.RestoreBounds
    scale = getattr(form, "DeviceDpi", 96) / 96
    geometry = dict(width=round(bounds.Width / scale), height=round(bounds.Height / scale),
                    x=round(bounds.X / scale), y=round(bounds.Y / scale), maximized=state == "Maximized")
    updates = dict(window_geometry=geometry)
    if layout is not None:
        updates["dock_layout"] = layout
    save_settings(workspace, updates)


def _prepare_winforms(profile):
    """Use the normal .NET Framework backend unless its Python.NET loader fails."""
    try:
        import clr
        return
    except RuntimeError as exc:
        if "Python.Runtime.Loader.Initialize" not in str(exc):
            raise

    # Some Windows volumes are classified as Internet-zone by .NET Framework.
    # Prefer a local Desktop CLR over changing the machine's trust settings.
    import ast
    import importlib.util
    import sys
    import pythonnet
    from clr_loader import find_runtimes
    import webview.platforms

    runtimes = [rt for rt in find_runtimes() if rt.name == "Microsoft.WindowsDesktop.App"]
    if not runtimes:
        raise WorkbenchError("无法加载 Python.NET，未检测到 .NET Desktop Runtime")
    config = Path(profile) / "desktop.runtimeconfig.json"
    with config.open("w", encoding="utf-8") as stream:
        max(runtimes, key=lambda rt: rt.version_info).write_config(stream)
    pythonnet.set_runtime("coreclr", runtime_config=config)
    import clr
    clr.AddReference("Microsoft.Win32.SystemEvents")

    # pywebview 5/6 reflects a private Framework-only type when importing
    # OpenFolderDialog. Our bridge uses FolderBrowserDialog directly. Only omit
    # that incompatible helper in this process, leaving site-packages intact.
    spec = importlib.util.find_spec("webview.platforms.winforms")
    source = spec.loader.get_source(spec.name)
    if "FileDialogNative+IFileDialog" not in source:
        return
    tree = ast.parse(source)
    tree.body = [node for node in tree.body
                 if not (isinstance(node, ast.ClassDef) and node.name == "OpenFolderDialog")]
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    try:
        exec(compile(tree, spec.origin, "exec"), vars(module))
    except Exception:
        sys.modules.pop(spec.name, None)
        raise
    webview.platforms.winforms = module


def run_webview_desktop(workspace_dir, port=8765, *, knowledge_path=None, solidcraft_cli=None):
    import webview

    workspace = Path(workspace_dir).expanduser().resolve()
    smoke = os.environ.get("PCBA_WORKBENCH_DESKTOP_SMOKE") == "1"
    server = create_server(workspace, port, desktop_mode=True, knowledge_path=knowledge_path,
                           solidcraft_cli=solidcraft_cli)
    thread = threading.Thread(target=server.serve_forever, args=(0.1,), daemon=True)
    thread.start()
    try:
        port = server.server_port
        api = DesktopBridgeAPI(workspace, port)
        url = f"http://127.0.0.1:{port}/?desktop=1"
        webview.settings["ALLOW_DOWNLOADS"] = True
        window = webview.create_window("PCBA 3D Workbench", url, js_api=api, min_size=(1120, 720),
                                       hidden=smoke, text_select=True, **_geometry(workspace))
        api._window = window
        result = {}

        def closing():
            if not smoke:
                with server.job_manager.write_lock:
                    _save_geometry(workspace, window, api._layout)

        def check_loaded():
            try:
                if not window.events.loaded.wait(20):
                    raise WorkbenchError("WebView2 加载超时")
                if getattr(window.gui, "renderer", None) != "edgechromium":
                    raise WorkbenchError("未能初始化 Edge WebView2")
                if smoke:
                    info = []
                    ready = threading.Event()

                    def received(data):
                        info.append(data)
                        ready.set()

                    window.evaluate_js("window.pywebview.api.get_desktop_info()", received)
                    if not ready.wait(5) or info[0] != api.get_desktop_info():
                        raise WorkbenchError("桌面桥接调用失败")
                    # Wait for the ES module graph and the initial project, not just HTML.
                    ready.clear()
                    window.evaluate_js("""
                        (async () => {
                            for (let i=0; i<120; i++) {
                                if (document.querySelector('#app[data-ready="true"]')) {
                                    const hooks = window.__pcbaViewportHooks;
                                    const rows = document.querySelectorAll('#project-list .project');
                                    if (!hooks || !document.querySelector('#commands [data-action=new]') ||
                                        (rows.length && !hooks.context().scene)) return -1;
                                    return rows.length;
                                }
                                await new Promise(resolve => setTimeout(resolve, 100));
                            }
                            return -1;
                        })()
                    """, received)
                    count = info[-1] if ready.wait(15) else -1
                    if type(count) is not int or count < 0:
                        raise WorkbenchError("页面、原生桥接或本机 API 未就绪")
                    result.update(backend="webview2", projects=count, port=port, status="ok")
            except Exception as exc:
                result["error"] = str(exc)
            finally:
                if smoke or "error" in result:
                    window.destroy()

        window.events.closing += closing
        # pywebview may delete its entire private profile on exit. Give it a
        # distinct, disposable directory, never the workspace itself.
        with tempfile.TemporaryDirectory(dir=workspace, prefix=".webview-", ignore_cleanup_errors=True) as profile:
            _prepare_winforms(profile)
            webview.start(check_loaded, gui="edgechromium", storage_path=profile)
        if "error" in result or (smoke and result.get("status") != "ok"):
            raise WorkbenchError(result.get("error", "WebView2 冒烟未完成"))
        if smoke:
            print(json.dumps(result, ensure_ascii=False))
        return 0
    finally:
        server.shutdown()
        thread.join()
        server.server_close()
