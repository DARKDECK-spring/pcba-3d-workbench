"""Native desktop workbench (Tkinter, no browser/web UI required).

A single native window gives access to the local project store, KPIs, report tabs, image
previews of the generated renders, per-instance status, and a read-only view of artifacts.
It embeds the same localhost bridge server used by the EasyEDA extension on port 8765, so
``pcba-workbench desktop`` is enough for the one-click EDA -> STEP/SC workflow.
"""
from __future__ import annotations

import json
import os
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, simpledialog, ttk
from typing import Any

from . import __version__
from .bridge import JobManager
from .errors import ProjectError, WorkbenchError
from .web import create_server, WorkbenchHTTPServer, list_projects, project_detail, rename_project

# palette
BG = "#eef2f6"
CARD = "#ffffff"
INK = "#0f172a"
MUTED = "#64748b"
LINE = "#dbe3ee"
SIDEBAR = "#0b1220"
SIDEBAR_2 = "#111c30"
BLUE = "#2563eb"
GREEN = "#047857"
AMBER = "#b45309"
RED = "#b91c1c"
WHITE = "#ffffff"
CN = "Microsoft YaHei UI"
MONO = "Cascadia Code"
VIEWS = [("iso", "等轴测"), ("three-view", "三视图"), ("top", "俯视"), ("front", "主视"), ("left", "左视"), ("bottom", "底视")]
REPORT_LABELS = {"coverage.md": "覆盖率报告", "validation.md": "校验报告", "missing-unvalidated.md": "缺失与未校验清单", "diff-latest.md": "最新差异"}


def _pct(v: Any) -> str:
    try:
        return f"{float(v):.2f}%"
    except (TypeError, ValueError):
        return "—"


def _open_path(path: Path) -> None:
    try:
        os.startfile(str(path))  # type: ignore[attr-defined]
    except Exception:
        pass


class WorkbenchDesktop(tk.Tk):
    def __init__(self, workspace_dir: str | Path, port: int = 8765, start_bridge: bool = True,
                 *, knowledge_path=None, solidcraft_cli=None) -> None:
        super().__init__()
        self.workspace = Path(workspace_dir).expanduser().resolve()
        self.port_requested = port
        self.bridge_server: WorkbenchHTTPServer | None = None
        self.bridge_manager: JobManager | None = None
        self.bridge_port: int | None = None
        self.bridge_status = "本地桥接：未启动"
        self.projects: list[dict[str, Any]] = []
        self.project_ids: list[str] = []
        self.detail: dict[str, Any] | None = None
        self.selected_id: str | None = None
        self.current_view = "iso"
        self._render_photo_ref: tk.PhotoImage | None = None
        self._render_path: Path | None = None
        self._instance_all: list[dict[str, Any]] = []
        self._report_text_cache: dict[str, str] = {}
        self._notified_jobs: set[str] = set()
        self._job_state_seen: tuple[str, str] | None = None
        self.title(f"PCBA 3D Workbench {__version__} — 桌面工作台")
        self.geometry("1360x880")
        self.minsize(1080, 720)
        self.configure(bg=BG)
        self._style()
        self._build()
        if start_bridge:
            self._start_bridge(port, knowledge_path=knowledge_path, solidcraft_cli=solidcraft_cli)
        self.refresh_projects()
        self.poll_jobs()
        self.protocol("WM_DELETE_WINDOW", self.on_close)

    # --------------------------------------------------------------- bridge
    def _start_bridge(self, port: int, **options) -> None:
        try:
            server = create_server(self.workspace, port, desktop_mode=True, **options)
        except ProjectError as exc:
            self.bridge_status = str(exc)
            return
        self.bridge_server = server
        self.bridge_manager = server.job_manager
        self.bridge_port = int(server.server_address[1])
        self.bridge_status = f"本地桥接：http://127.0.0.1:{self.bridge_port} · 运行中"
        threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.15}, daemon=True, name="pcba3d-bridge-http").start()

    def on_close(self) -> None:
        try:
            if self.bridge_server is not None:
                self.bridge_server.shutdown()
                self.bridge_server.server_close()
        except Exception:
            pass
        try:
            self.destroy()
        except Exception:
            pass

    # ---------------------------------------------------------------- style
    def _style(self) -> None:
        st = ttk.Style(self)
        try:
            st.theme_use("clam")
        except tk.TclError:
            pass
        st.configure("TNotebook", background=BG, borderwidth=0, tabmargins=(0, 6, 0, 0))
        st.configure("TNotebook.Tab", font=(CN, 10, "bold"), padding=(16, 8), background="#e2e8f0", foreground="#475569")
        st.map("TNotebook.Tab", background=[("selected", "#ffffff")], foreground=[("selected", BLUE)])
        st.configure("Treeview", font=(CN, 9), rowheight=27, background=WHITE, fieldbackground=WHITE, foreground="#334155")
        st.configure("Treeview.Heading", font=(CN, 9, "bold"), background="#f1f5f9", foreground="#475569", relief="flat")
        st.map("Treeview", background=[("selected", "#dbeafe")], foreground=[("selected", "#0f172a")])

    def _button(self, parent: tk.Misc, text: str, command: Any, primary: bool = False, small: bool = False, **kw: Any) -> tk.Button:
        bg = BLUE if primary else WHITE
        fg = WHITE if primary else INK
        return tk.Button(parent, text=text, command=command, bg=bg, fg=fg, activebackground="#1d4ed8" if primary else "#e2e8f0",
                         activeforeground=WHITE if primary else INK, relief="flat", bd=0, highlightthickness=1,
                         highlightbackground=BLUE if primary else LINE, font=(CN, 9 if small else 10, "bold" if primary else "normal"),
                         padx=10 if small else 14, pady=5 if small else 7, cursor="hand2", **kw)

    # ------------------------------------------------------------------ UI
    def _build(self) -> None:
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)
        self._build_sidebar()
        main = tk.Frame(self, bg=BG)
        main.grid(row=0, column=1, sticky="nsew")
        main.grid_columnconfigure(0, weight=1)
        main.grid_rowconfigure(3, weight=1)
        self._build_header(main)
        self._build_kpis(main)
        self._build_tabs(main)
        self.status_var = tk.StringVar(value="")
        status = tk.Frame(self, bg="#0f172a", height=27)
        status.grid(row=1, column=0, columnspan=2, sticky="ew")
        self.status_label = tk.Label(status, textvariable=self.status_var, bg="#0f172a", fg="#cbd5e1", font=(CN, 9), anchor="w", padx=14)
        self.status_label.pack(fill="x", pady=4)
        self._update_status_bar()

    def _build_sidebar(self) -> None:
        sb = tk.Frame(self, bg=SIDEBAR, width=286)
        sb.grid(row=0, column=0, sticky="nsew")
        sb.grid_propagate(False)
        sb.grid_rowconfigure(4, weight=1)
        brand = tk.Frame(sb, bg=SIDEBAR)
        brand.grid(row=0, column=0, sticky="ew", padx=18, pady=(18, 10))
        tk.Label(brand, text="◈", bg="#1e3a8a", fg="#93c5fd", font=("Segoe UI Symbol", 21), width=2).pack(side="left", padx=(0, 10))
        block = tk.Frame(brand, bg=SIDEBAR)
        block.pack(side="left")
        tk.Label(block, text="PCBA 3D Workbench", bg=SIDEBAR, fg="#f8fafc", font=(CN, 12, "bold")).pack(anchor="w")
        tk.Label(block, text="桌面工作台 · 本地运行", bg=SIDEBAR, fg="#7c8ba1", font=(CN, 8)).pack(anchor="w", pady=(2, 0))
        tk.Label(sb, text="项目", bg=SIDEBAR, fg="#7f8ea4", font=(CN, 9, "bold"), anchor="w").grid(row=1, column=0, sticky="ew", padx=20, pady=(12, 4))
        self.project_list = tk.Listbox(sb, bg=SIDEBAR, fg="#e2e8f0", selectbackground="#1d4ed8", selectforeground="#ffffff",
                                        bd=0, highlightthickness=0, activestyle="none", font=(CN, 10), exportselection=False,
                                        selectmode="browse", height=12)
        self.project_list.grid(row=2, column=0, sticky="nsew", padx=12, pady=(0, 4))
        self.project_list.bind("<<ListboxSelect>>", self._on_project_list_select)
        self.project_list.bind("<Button-3>", self._on_project_context_menu)
        self.project_list.bind("<Button-2>", self._on_project_context_menu)
        self.project_list.bind("<F2>", self._on_f2_rename)
        wrap = tk.Frame(sb, bg=SIDEBAR)
        wrap.grid(row=4, column=0, sticky="nsew")
        self.sidebar_detail = tk.Label(wrap, text="", bg=SIDEBAR, fg="#94a3b8", font=(CN, 9), justify="left", anchor="nw", wraplength=250, padx=20, pady=6)
        self.sidebar_detail.pack(fill="x", anchor="n")
        self.job_frame = tk.Frame(sb, bg="#113052", highlightthickness=1, highlightbackground="#1e40af")
        self.job_title = tk.Label(self.job_frame, text="EasyEDA 导入", bg="#113052", fg="#bfdbfe", font=(CN, 9, "bold"), anchor="w")
        self.job_title.pack(fill="x", padx=10, pady=(8, 0))
        self.job_text = tk.Label(self.job_frame, text="", bg="#113052", fg="#93c5fd", font=(CN, 9), anchor="w", justify="left", wraplength=236)
        self.job_text.pack(fill="x", padx=10, pady=(2, 8))
        self.job_frame.bind("<Button-1>", self._on_job_click)
        self.job_title.bind("<Button-1>", self._on_job_click)
        self.job_text.bind("<Button-1>", self._on_job_click)
        tk.Label(sb, text="只读预览界面 · 扩展通过本地桥接发送 PCB\n自动近似件标记为未校验；总覆盖 ≠ 精度通过", bg=SIDEBAR, fg="#64748b", font=(CN, 8), justify="left", anchor="w", wraplength=250).grid(row=5, column=0, sticky="ew", padx=20, pady=12)

    def _build_header(self, main: tk.Frame) -> None:
        head = tk.Frame(main, bg=BG)
        head.grid(row=0, column=0, sticky="ew", padx=26, pady=(18, 10))
        head.grid_columnconfigure(0, weight=1)
        left = tk.Frame(head, bg=BG)
        left.grid(row=0, column=0, sticky="w")
        self.eyebrow = tk.Label(left, text="", bg=BG, fg=MUTED, font=(CN, 9), anchor="w")
        self.eyebrow.pack(anchor="w")
        title_row = tk.Frame(left, bg=BG)
        title_row.pack(anchor="w", pady=(2, 0))
        self.title_label = tk.Label(title_row, text="—", bg=BG, fg=INK, font=(CN, 20, "bold"))
        self.title_label.pack(side="left")
        self.badge_label = tk.Label(title_row, text="", bg="#fef3c7", fg=AMBER, font=(CN, 9, "bold"), padx=8, pady=2)
        self.badge_label.pack(side="left", padx=(12, 0))
        self.rev_label = tk.Label(left, text="", bg=BG, fg=MUTED, font=(CN, 9), anchor="w")
        self.rev_label.pack(anchor="w", pady=(3, 0))
        actions = tk.Frame(head, bg=BG)
        actions.grid(row=0, column=1, sticky="e")
        self._button(actions, "打开项目目录", self.open_project_dir).pack(side="left", padx=4)
        self._button(actions, "打开 STEP", self.open_step).pack(side="left", padx=4)
        self._button(actions, "复制 STEP 路径", self.copy_step_path).pack(side="left", padx=4)
        self._button(actions, "刷新", self.refresh_projects, primary=True).pack(side="left", padx=(4, 0))
        self.banner = tk.Label(main, text="", bg="#fffbeb", fg="#78350f", font=(CN, 9), justify="left", anchor="w", padx=12, pady=8, wraplength=980)
        self.banner.grid(row=1, column=0, sticky="ew", padx=26, pady=(0, 8))

    def _build_kpis(self, main: tk.Frame) -> None:
        self.kpi_frame = tk.Frame(main, bg=BG)
        self.kpi_frame.grid(row=2, column=0, sticky="nsew", padx=20, pady=(0, 8))
        self.kpi_frame.grid_columnconfigure(0, weight=1)
        cards = tk.Frame(self.kpi_frame, bg=BG)
        cards.pack(fill="x")
        self.kpi: dict[str, dict[str, tk.Label]] = {}
        specs = [("total", "总覆盖（含自动近似）"), ("verified", "已校验覆盖"), ("missing", "缺失实例"), ("validation", "校验结果")]
        for i, (key, label) in enumerate(specs):
            cards.grid_columnconfigure(i, weight=1)
            card = tk.Frame(cards, bg=CARD, highlightbackground=LINE, highlightthickness=1)
            card.grid(row=0, column=i, sticky="ew", padx=(0 if i == 0 else 6, 0 if i == 3 else 6))
            tk.Label(card, text=label, bg=CARD, fg=MUTED, font=(CN, 9), anchor="w").pack(fill="x", padx=12, pady=(9, 0))
            val = tk.Label(card, text="—", bg=CARD, fg=BLUE, font=(CN, 20, "bold"), anchor="w")
            val.pack(fill="x", padx=12, pady=(0, 0))
            sub = tk.Label(card, text="", bg=CARD, fg=MUTED, font=(CN, 8), anchor="w")
            sub.pack(fill="x", padx=12, pady=(0, 10))
            self.kpi[key] = {"value": val, "sub": sub}

    def _build_tabs(self, main: tk.Frame) -> None:
        self.notebook = ttk.Notebook(main)
        self.notebook.grid(row=3, column=0, sticky="nsew", padx=20, pady=(0, 12))
        self.tab_model = tk.Frame(self.notebook, bg=CARD)
        self.tab_instances = tk.Frame(self.notebook, bg=CARD)
        self.tab_reports = tk.Frame(self.notebook, bg=CARD)
        self.tab_files = tk.Frame(self.notebook, bg=CARD)
        self.notebook.add(self.tab_model, text="模型预览")
        self.notebook.add(self.tab_instances, text="逐实例")
        self.notebook.add(self.tab_reports, text="报告")
        self.notebook.add(self.tab_files, text="文件与导出")
        self._build_model_tab()
        self._build_instances_tab()
        self._build_reports_tab()
        self._build_files_tab()

    def _build_model_tab(self) -> None:
        w = self.tab_model
        w.grid_columnconfigure(0, weight=1)
        w.grid_rowconfigure(1, weight=1)
        bar = tk.Frame(w, bg="#f8fafc")
        bar.grid(row=0, column=0, columnspan=2, sticky="ew")
        self.view_buttons: dict[str, tk.Button] = {}
        for i, (key, label) in enumerate(VIEWS):
            b = tk.Button(bar, text=label, command=lambda k=key: self.show_render(k), bg="#e2e8f0", fg="#475569", activebackground="#bfdbfe",
                          relief="flat", bd=0, font=(CN, 9), padx=10, pady=4, cursor="hand2")
            b.pack(side="left", padx=(8 if i == 0 else 3, 3), pady=7)
            self.view_buttons[key] = b
        self.open_render_button = self._button(bar, "用系统看图器打开", self.open_current_render, small=True)
        self.open_render_button.pack(side="right", padx=8, pady=5)
        self.image_label = tk.Label(w, bg="#0b1220", text="", fg="#94a3b8", font=(CN, 11), compound="center")
        self.image_label.grid(row=1, column=0, sticky="nsew", padx=(10, 6), pady=(0, 8))
        self.image_label.bind("<Configure>", lambda e: self._render_image())
        self.image_caption = tk.Label(w, text="", bg=CARD, fg=MUTED, font=(CN, 9), anchor="w")
        self.image_caption.grid(row=2, column=0, sticky="ew", padx=14, pady=(0, 8))
        side = tk.Frame(w, bg="#f8fafc", highlightbackground=LINE, highlightthickness=1, width=340)
        side.grid(row=1, column=1, rowspan=2, sticky="nsew", padx=(0, 10), pady=(0, 10))
        side.grid_propagate(False)
        tk.Label(side, text="模型信息", bg="#f8fafc", fg=INK, font=(CN, 10, "bold"), anchor="w").pack(fill="x", padx=12, pady=(10, 4))
        self.info_text = tk.Text(side, bg="#f8fafc", fg="#334155", font=(CN, 9), wrap="word", bd=0, highlightthickness=0, padx=12, pady=4, spacing1=3, spacing3=3, cursor="arrow")
        self.info_text.pack(fill="both", expand=True)
        self.info_text.tag_configure("h", foreground=INK, font=(CN, 9, "bold"))
        self.info_text.tag_configure("warn", foreground=AMBER)
        self.info_text.tag_configure("bad", foreground=RED)
        self.info_text.tag_configure("muted", foreground=MUTED)
        self.info_text.configure(state="disabled")

    def _build_instances_tab(self) -> None:
        w = self.tab_instances
        w.grid_columnconfigure(0, weight=1)
        w.grid_rowconfigure(1, weight=1)
        top = tk.Frame(w, bg="#f8fafc")
        top.grid(row=0, column=0, columnspan=2, sticky="ew")
        tk.Label(top, text="筛选：", bg="#f8fafc", fg=MUTED, font=(CN, 9)).pack(side="left", padx=(10, 4), pady=8)
        self.filter_var = tk.StringVar()
        entry = tk.Entry(top, textvariable=self.filter_var, font=(CN, 10), relief="solid", bd=1, highlightthickness=0, width=42)
        entry.pack(side="left", padx=4, pady=7, ipady=3)
        self.filter_var.trace_add("write", lambda *_: self._fill_instances())
        self.instance_count_label = tk.Label(top, text="", bg="#f8fafc", fg=MUTED, font=(CN, 9))
        self.instance_count_label.pack(side="left", padx=12)
        cols = ("refdes", "footprint", "status", "model", "reason", "key")
        heads = {"refdes": "位号", "footprint": "封装", "status": "状态", "model": "家族 / 模型", "reason": "依据 / 原因", "key": "模型键"}
        widths = {"refdes": 60, "footprint": 180, "status": 110, "model": 180, "reason": 370, "key": 180}
        self.inst_tree = ttk.Treeview(w, columns=cols, show="headings", selectmode="browse")
        for c in cols:
            self.inst_tree.heading(c, text=heads[c])
            self.inst_tree.column(c, width=widths[c], minwidth=50, anchor="w", stretch=(c == "reason"))
        vsb = ttk.Scrollbar(w, orient="vertical", command=self.inst_tree.yview)
        self.inst_tree.configure(yscrollcommand=vsb.set)
        self.inst_tree.grid(row=1, column=0, sticky="nsew", padx=(10, 0), pady=(0, 10))
        vsb.grid(row=1, column=1, sticky="ns", padx=(0, 10), pady=(0, 10))
        self.inst_tree.tag_configure("approx", foreground=AMBER)
        self.inst_tree.tag_configure("missing", foreground=RED)
        self.inst_tree.tag_configure("verified", foreground=GREEN)
        self.inst_tree.tag_configure("sourced", foreground="#6d28d9")

    def _build_reports_tab(self) -> None:
        w = self.tab_reports
        w.grid_columnconfigure(1, weight=1)
        w.grid_rowconfigure(0, weight=1)
        left = tk.Frame(w, bg="#f8fafc")
        left.grid(row=0, column=0, sticky="ns", padx=(10, 8), pady=10)
        tk.Label(left, text="报告", bg="#f8fafc", fg=INK, font=(CN, 10, "bold"), anchor="w").pack(fill="x", padx=8, pady=(8, 4))
        self.report_list = tk.Listbox(left, width=26, font=(CN, 10), activestyle="none", relief="flat", bg="#f8fafc", highlightthickness=0, selectbackground="#dbeafe", selectforeground=BLUE, exportselection=False)
        self.report_list.pack(padx=4, pady=4, fill="y", expand=True)
        self.report_list.bind("<<ListboxSelect>>", self._on_report_select)
        self.open_report_button = self._button(left, "用记事本打开", self._open_current_report, small=True)
        self.open_report_button.pack(fill="x", padx=4, pady=(4, 8))
        right = tk.Frame(w, bg=WHITE)
        right.grid(row=0, column=1, sticky="nsew", padx=(0, 10), pady=10)
        right.grid_rowconfigure(1, weight=1)
        right.grid_columnconfigure(0, weight=1)
        self.report_title = tk.Label(right, text="选择报告", bg=WHITE, fg=INK, font=(CN, 10, "bold"), anchor="w")
        self.report_title.grid(row=0, column=0, sticky="ew", padx=12, pady=(10, 4))
        self.report_text = tk.Text(right, wrap="word", font=(CN, 9), bg=WHITE, fg="#334155", bd=0, highlightthickness=0, padx=12, pady=6)
        self.report_text.grid(row=1, column=0, sticky="nsew")
        sb = ttk.Scrollbar(right, orient="vertical", command=self.report_text.yview)
        self.report_text.configure(yscrollcommand=sb.set)
        sb.grid(row=1, column=1, sticky="ns")
        self.report_text.configure(state="disabled")

    def _build_files_tab(self) -> None:
        w = self.tab_files
        w.grid_columnconfigure(0, weight=1)
        box = tk.Frame(w, bg="#f8fafc", highlightbackground=LINE, highlightthickness=1)
        box.grid(row=0, column=0, sticky="ew", padx=14, pady=14)
        tk.Label(box, text="项目导出与文件", bg="#f8fafc", fg=INK, font=(CN, 11, "bold"), anchor="w").pack(fill="x", padx=14, pady=(12, 4))
        self.files_summary = tk.Label(box, text="", bg="#f8fafc", fg="#334155", font=(CN, 10), justify="left", anchor="w")
        self.files_summary.pack(fill="x", padx=14, pady=(2, 8))
        row = tk.Frame(box, bg="#f8fafc")
        row.pack(fill="x", padx=14, pady=(0, 12))
        self._button(row, "打开项目目录", self.open_project_dir).pack(side="left", padx=(0, 6))
        self._button(row, "打开 STEP", self.open_step).pack(side="left", padx=6)
        self._button(row, "打开 STEP 目录", lambda: self._open_export_dir("exports")).pack(side="left", padx=6)
        self._button(row, "打开渲染图目录", lambda: self._open_export_dir("renders")).pack(side="left", padx=6)
        self._button(row, "复制 STEP 路径", self.copy_step_path).pack(side="left", padx=6)
        note = ("• pcba.step：可直接用 SolidWorks 等 CAD 打开；当前不是原生 SLDASM/SLDPRT（尚未接入 SW API）。\n"
                "• pcba.sc：SolidCraft 原生模型。  • pcba.stl：供预览/网格查看。\n"
                "• 模型状态以“覆盖率/校验/缺失”为准：自动近似件未与厂家数据核对，不能当作装配干涉/生产依据。")
        tk.Label(box, text=note, bg="#f8fafc", fg=MUTED, font=(CN, 9), justify="left", anchor="w").pack(fill="x", padx=14, pady=(0, 12))
        self.files_listbox = tk.Listbox(w, font=(MONO, 9), bg=WHITE, fg="#334155", relief="flat", highlightthickness=1, highlightbackground=LINE, activestyle="none")
        self.files_listbox.grid(row=1, column=0, sticky="nsew", padx=14, pady=(0, 14))
        w.grid_rowconfigure(1, weight=1)

    # -------------------------------------------------------------- loading
    def refresh_projects(self, select_id: str | None = None) -> None:
        keep = select_id or self.selected_id
        self.projects = list_projects(self.workspace)
        self.project_list.delete(0, "end")
        self.project_ids = []
        for p in self.projects:
            cov = p.get("coverage") or {}
            counts = cov.get("counts") or {}
            label = f"{p['name']}   {_pct(cov.get('total_coverage_pct'))} · 缺失 {counts.get('missing', 0)}"
            self.project_list.insert("end", label)
            self.project_ids.append(p["id"])
        target = None
        if keep and keep in self.project_ids:
            target = keep
        elif self.project_ids:
            target = self.project_ids[0]
        if target:
            idx = self.project_ids.index(target)
            self.project_list.selection_clear(0, "end")
            self.project_list.selection_set(idx)
            self.project_list.activate(idx)
            self.project_list.see(idx)
            self.show_project(target)
        else:
            self.detail = None
            self.selected_id = None
            self.title_label.configure(text="尚无已生成项目")
            self.eyebrow.configure(text="PLACEHOLDER")
            self.banner.configure(text="请先在终端运行：pcba-workbench generate / generate-snapshot，或用 EasyEDA 扩展发送当前 PCB。")
            self.sidebar_detail.configure(text="")
            self._update_status_bar()

    def _on_project_list_select(self, _event: Any = None) -> None:
        sel = self.project_list.curselection()
        if sel:
            pid = self.project_ids[sel[0]]
            if pid != self.selected_id:
                self.show_project(pid)

    def _on_f2_rename(self, _event: Any = None) -> str:
        if self.selected_id:
            self._prompt_rename(self.selected_id)
        return "break"

    def _on_project_context_menu(self, event: Any) -> str:
        """Right-click a project row: select it and open the native context menu."""
        try:
            idx = self.project_list.nearest(event.y)
        except Exception:
            return "break"
        if idx is None or idx < 0 or idx >= len(self.project_ids):
            return "break"
        pid = self.project_ids[idx]
        self.project_list.selection_clear(0, "end")
        self.project_list.selection_set(idx)
        self.project_list.activate(idx)
        if pid != self.selected_id:
            self.show_project(pid)
        menu = tk.Menu(self, tearoff=0, font=(CN, 10))
        menu.add_command(label="重命名项目…", command=lambda: self._prompt_rename(pid))
        menu.add_separator()
        menu.add_command(label="打开项目目录", command=self.open_project_dir)
        try:
            menu.tk_popup(int(event.x_root), int(event.y_root))
        finally:
            try:
                menu.grab_release()
            except Exception:
                pass
        return "break"

    def _prompt_rename(self, project_id: str) -> None:
        current = next((str(p.get("name") or p.get("id")) for p in self.projects if p.get("id") == project_id), project_id)
        new_name = simpledialog.askstring(
            "重命名项目",
            "输入新的项目名称（显示名称）：\n内部项目 ID、文件夹、历史和已有链接保持不变。",
            initialvalue=current, parent=self,
        )
        if new_name is None:
            return
        try:
            result = rename_project(self.workspace, project_id, new_name)
        except Exception as exc:
            messagebox.showerror("重命名失败", str(exc), parent=self)
            return
        self.refresh_projects(project_id)
        self.status_var.set(f"已重命名：{result.get('old_name')}  →  {result.get('name')}（内部项目 ID 保持 {project_id}）")

    def show_project(self, project_id: str) -> None:
        try:
            self.detail = project_detail(self.workspace, project_id)
        except Exception as exc:
            messagebox.showerror("加载失败", str(exc))
            return
        self.selected_id = project_id
        if project_id in self.project_ids:
            idx = self.project_ids.index(project_id)
            self.project_list.selection_clear(0, "end")
            self.project_list.selection_set(idx)
        self.current_view = "iso"
        self._fill_header()
        self._fill_kpis()
        self._fill_sidebar_detail()
        self._fill_preview_buttons()
        self._render_image()
        self._fill_info()
        self._instance_all = (self.detail.get("coverage") or {}).get("instances") or []
        self._fill_instances()
        self._fill_reports()
        self._fill_files()
        self._update_status_bar()

    def _fill_header(self) -> None:
        d = self.detail or {}
        p = d.get("project") or {}
        b = d.get("baseline") or {}
        v = d.get("validation") or {}
        overall = v.get("overall") or "unknown"
        text = {"passed": "通过", "passed_with_warnings": "通过 · 有警告", "failed": "未通过"}.get(overall, overall)
        bg, fg = {"passed": ("#dcfce7", GREEN), "passed_with_warnings": ("#fef3c7", AMBER), "failed": ("#fee2e2", RED)}.get(overall, ("#e2e8f0", MUTED))
        self.title_label.configure(text=b.get("project_name") or p.get("name") or self.selected_id)
        self.eyebrow.configure(text=f"项目  /  {p.get('source_adapter', '—')}  /  {(d.get('design') or {}).get('revision_kind', b.get('revision_kind', '—'))}")
        self.badge_label.configure(text=text, bg=bg, fg=fg)
        self.rev_label.configure(text=f"修订 {b.get('revision_id', '—')}    /    模型项目 {b.get('model_project_id', '—')}")
        cov = d.get("coverage") or {}
        counts = cov.get("counts") or {}
        missing = [i for i in (cov.get("instances") or []) if i.get("status") == "missing"]
        issues = []
        if float(cov.get("total_coverage_pct") or 0) < float(cov.get("total_target_pct") or 95):
            issues.append("总覆盖未达目标")
        if missing:
            issues.append("缺失 " + "、".join(str(i.get("refdes")) for i in missing))
        if float(cov.get("verified_coverage_pct") or 0) < 100:
            issues.append(f"已校验覆盖 {_pct(cov.get('verified_coverage_pct'))}")
        if v.get("summary", {}).get("failed"):
            issues.append(f"{v['summary']['failed']} 项校验失败")
        if issues:
            self.banner.configure(text="状态提醒：" + "；".join(issues) + "。总覆盖包含自动近似件；未与厂家数据核对，不能作为装配干涉/生产依据。", bg="#fffbeb", fg="#78350f")
        else:
            self.banner.configure(text="所有实例均已通过厂家数据验证，且校验通过。", bg="#eff6ff", fg="#1e3a8a")

    def _fill_kpis(self) -> None:
        d = self.detail or {}
        cov = d.get("coverage") or {}
        counts = cov.get("counts") or {}
        v = d.get("validation") or {}
        s = v.get("summary") or {}
        total = float(cov.get("total_coverage_pct") or 0)
        ver = float(cov.get("verified_coverage_pct") or 0)
        k = self.kpi
        k["total"]["value"].configure(text=_pct(total), fg=BLUE if cov.get("total_target_met") else AMBER)
        k["total"]["sub"].configure(text=f"{cov.get('total_covered', '—')} / {cov.get('denominator', '—')} 个实例已建模 · 自动近似 {counts.get('approx_unverified', 0)}")
        k["verified"]["value"].configure(text=_pct(ver), fg=GREEN if ver >= 100 else AMBER)
        k["verified"]["sub"].configure(text=f"已验证 {counts.get('verified', 0)} · 有来源待验证 {counts.get('sourced_unverified', 0)} · 不计入近似件")
        miss = int(counts.get("missing") or 0)
        k["missing"]["value"].configure(text=str(miss), fg=RED if miss else GREEN)
        refs = "、".join(str(i.get("refdes")) for i in (cov.get("instances") or []) if i.get("status") == "missing")
        k["missing"]["sub"].configure(text=(f"{refs} 无几何" if refs else "全部实例已有模型绑定"))
        overall = v.get("overall") or "unknown"
        vlabel = {"passed": "通过", "passed_with_warnings": "通过 · 有警告", "failed": "未通过"}.get(overall, overall)
        k["validation"]["value"].configure(text=vlabel, fg=GREEN if overall == "passed" else (RED if overall == "failed" else AMBER), font=(CN, 15, "bold"))
        k["validation"]["sub"].configure(text=f"通过 {s.get('passed', '—')} · 失败 {s.get('failed', '—')} · 警告/未评估 {s.get('warnings', '—')}（共 {s.get('total', '—')} 项）")

    def _fill_sidebar_detail(self) -> None:
        d = self.detail or {}
        b = d.get("baseline") or {}
        cov = d.get("coverage") or {}
        counts = cov.get("counts") or {}
        self.sidebar_detail.configure(text=f"状态：已验证 {counts.get('verified', 0)} · 近似 {counts.get('approx_unverified', 0)} · 缺失 {counts.get('missing', 0)}\n生成：{b.get('generated_at', '—')}")

    def _fill_preview_buttons(self) -> None:
        renders = self._render_paths()
        for key, btn in self.view_buttons.items():
            if key in renders:
                btn.configure(state="normal", bg="#dbeafe" if key == self.current_view else "#e2e8f0", fg=BLUE if key == self.current_view else "#475569")
            else:
                btn.configure(state="disabled", bg="#f1f5f9", fg="#94a3b8")
        if self.current_view not in renders:
            self.current_view = "iso" if "iso" in renders else (next(iter(renders), "iso"))

    def _render_paths(self) -> dict[str, Path]:
        pid = self.selected_id
        if not pid:
            return {}
        rdir = self.workspace / "projects" / pid / "renders"
        return {k: rdir / f"{k}.png" for k, _ in VIEWS if (rdir / f"{k}.png").is_file()}

    def show_render(self, key: str) -> None:
        if key not in self._render_paths():
            return
        self.current_view = key
        self._fill_preview_buttons()
        self._render_image()

    def _render_image(self) -> None:
        key = self.current_view
        path = self._render_paths().get(key)
        if path is None:
            self._render_photo_ref = None
            self.image_label.configure(image="", text="此项目没有可用渲染图。")
            self.image_caption.configure(text="")
            return
        try:
            photo = tk.PhotoImage(file=str(path))
        except Exception as exc:
            self.image_label.configure(image="", text=f"无法加载图像：{exc}")
            return
        avail_w = max(200, self.image_label.winfo_width() - 12)
        avail_h = max(160, self.image_label.winfo_height() - 12)
        factor = max(1, min(6, int(max(photo.width() / avail_w, photo.height() / avail_h) + 0.9999)))
        shown = photo.subsample(factor, factor) if factor > 1 else photo
        self._render_photo_ref = shown
        self._render_path = path
        self.image_label.configure(image=shown, text="")
        labels = dict(VIEWS)
        self.image_caption.configure(text=f"{labels.get(key, key)} · {path.name} · 原始 {photo.width()}×{photo.height()}（当前按 1/{factor} 显示；点击“用系统看图器打开”可看原图）")

    def open_current_render(self) -> None:
        path = self._render_paths().get(self.current_view)
        if path:
            _open_path(path)

    def _fill_info(self) -> None:
        d = self.detail or {}
        b = d.get("baseline") or {}
        p = d.get("project") or {}
        des = d.get("design") or {}
        bd = des.get("board") or {}
        cov = d.get("coverage") or {}
        counts = cov.get("counts") or {}
        t = self.info_text
        t.configure(state="normal")
        t.delete("1.0", "end")
        def line(label: str, value: str, tag: str | None = None) -> None:
            t.insert("end", f"{label}：", "h")
            t.insert("end", f"{value}\n", tag or ())
        line("板框 / 厚度", f"{bd.get('width_mm', '—')} × {bd.get('height_mm', '—')} × {bd.get('thickness_mm', '—')} mm")
        outline = f"圆角 R{float(bd.get('corner_radius_mm') or 0):.1f} mm" if (bd.get("outline_kind") == "rounded_rectangle" or float(bd.get("corner_radius_mm") or 0) > 0) else str(bd.get("outline_kind") or "—")
        line("轮廓 / 安装孔", f"{outline} · {bd.get('hole_count', '—')} 孔")
        line("器件实例", f"{des.get('instances', '—')} 个（顶 {des.get('top_instances', '—')} / 底 {des.get('bottom_instances', '—')}）")
        line("源适配器", str(p.get("source_adapter") or "—"))
        line("源名称", str(des.get("source_name") or "—"))
        line("修订号", str(b.get("revision_id") or "—"))
        line("模型项目", str(b.get("model_project_id") or "—"))
        line("生成时间", str(b.get("generated_at") or "—"))
        line("生成耗时", f"{float((b.get('timings') or {}).get('compute_total_wall_seconds') or 0):.2f} s")
        t.insert("end", "\n状态分布\n", "h")
        line("已验证 / 待验证", f"{counts.get('verified', 0)} / {counts.get('sourced_unverified', 0)}")
        line("自动近似", str(counts.get("approx_unverified", 0)), "warn")
        line("缺失", str(counts.get("missing", 0)), "bad" if counts.get("missing") else ())
        missing = [i for i in (cov.get("instances") or []) if i.get("status") == "missing"]
        if missing:
            t.insert("end", "\n缺失实例（未进入装配）\n", "h")
            for i in missing:
                t.insert("end", f"• {i.get('refdes')} · {i.get('footprint')}\n", "bad")
            t.insert("end", "缺失件没有几何；整板干涉检查前需补齐真实模型。\n", "muted")
        diff = d.get("diff")
        if diff:
            t.insert("end", "\n最近差异\n", "h")
            t.insert("end", "设计快照与上一版一致（0 项变化）。\n" if diff.get("identical") else f"新增 {diff.get('counts', {}).get('added', 0)} · 删除 {diff.get('counts', {}).get('removed', 0)} · 移动 {diff.get('counts', {}).get('moved', 0)} · 旋转 {diff.get('counts', {}).get('rotated', 0)}\n")
        t.configure(state="disabled")

    def _fill_instances(self) -> None:
        q = (self.filter_var.get() if hasattr(self, "filter_var") else "").strip().lower()
        rows = []
        for i in self._instance_all:
            hay = " ".join(str(i.get(k, "")) for k in ("refdes", "footprint", "status", "family", "label", "reason", "model_key", "manufacturer_part", "supplier_part")).lower()
            if q and q not in hay:
                continue
            rows.append(i)
        self.inst_tree.delete(*self.inst_tree.get_children())
        for i in rows:
            st = str(i.get("status") or "")
            tag = {"approx_unverified": "approx", "missing": "missing", "verified": "verified", "sourced_unverified": "sourced"}.get(st, "")
            label = {"approx_unverified": "自动近似", "missing": "缺失", "verified": "已验证", "sourced_unverified": "有来源待验证"}.get(st, st)
            self.inst_tree.insert("", "end", values=(i.get("refdes", ""), i.get("footprint", ""), label, i.get("label") or i.get("family") or "—", i.get("reason") or "—", i.get("model_key") or "—"), tags=(tag,))
        self.instance_count_label.configure(text=f"显示 {len(rows)} / {len(self._instance_all)} 个实例")

    def _fill_reports(self) -> None:
        self.report_list.delete(0, "end")
        self._report_names: list[str] = []
        rdir = self.workspace / "projects" / (self.selected_id or "") / "reports"
        for name, label in REPORT_LABELS.items():
            if (rdir / name).is_file():
                self.report_list.insert("end", label)
                self._report_names.append(name)
        if self._report_names:
            self.report_list.selection_set(0)
            self._load_report(self._report_names[0])
        else:
            self.report_title.configure(text="暂无报告")
            self.report_text.configure(state="normal")
            self.report_text.delete("1.0", "end")
            self.report_text.insert("end", "此项目还没有文本报告。")
            self.report_text.configure(state="disabled")

    def _on_report_select(self, _event: Any = None) -> None:
        sel = self.report_list.curselection()
        if sel and getattr(self, "_report_names", None):
            self._load_report(self._report_names[sel[0]])

    def _report_path(self, name: str) -> Path:
        return self.workspace / "projects" / (self.selected_id or "") / "reports" / name

    def _load_report(self, name: str) -> None:
        self._current_report = name
        path = self._report_path(name)
        try:
            text = path.read_text(encoding="utf-8-sig")
        except Exception as exc:
            text = f"无法读取报告：{exc}"
        self.report_title.configure(text=REPORT_LABELS.get(name, name) + f"  ·  {path.name}")
        self.report_text.configure(state="normal")
        self.report_text.delete("1.0", "end")
        if len(text) > 180000:
            text = text[:180000] + "\n\n…（报告较长，此处仅显示前 180000 字符；可点“用记事本打开”查看全文）"
        self.report_text.insert("end", text)
        self.report_text.configure(state="disabled")
        self.report_text.yview_moveto(0)

    def _open_current_report(self) -> None:
        name = getattr(self, "_current_report", None)
        if name:
            _open_path(self._report_path(name))

    def _fill_files(self) -> None:
        pid = self.selected_id or ""
        pdir = self.workspace / "projects" / pid
        lines = []
        total = 0
        for rel in ("model/model.sc", "exports/pcba.step", "exports/pcba.stl", "renders/iso.png", "renders/three-view.png", "renders/top.png", "renders/front.png", "renders/left.png", "renders/bottom.png"):
            f = pdir / rel
            if f.is_file():
                size = f.stat().st_size
                lines.append(f"{rel:<32} {size:>12,} B")
                total += size
        self.files_summary.configure(text=f"项目目录：{pdir}\n已发现导出/渲染文件合计 {total / 1024 / 1024:.2f} MB（{len(lines)} 个文件）")
        self.files_listbox.delete(0, "end")
        for ln in lines:
            self.files_listbox.insert("end", "  " + ln)

    # --------------------------------------------------------------- actions
    def _project_path(self) -> Path | None:
        return (self.workspace / "projects" / self.selected_id) if self.selected_id else None

    def open_project_dir(self) -> None:
        p = self._project_path()
        if p:
            _open_path(p)

    def _open_export_dir(self, sub: str) -> None:
        p = self._project_path()
        if p and (p / sub).exists():
            _open_path(p / sub)

    def open_step(self) -> None:
        p = self._project_path()
        if p and (p / "exports" / "pcba.step").is_file():
            _open_path(p / "exports" / "pcba.step")

    def copy_step_path(self) -> None:
        p = self._project_path()
        if p:
            path = str(p / "exports" / "pcba.step")
            self.clipboard_clear()
            self.clipboard_append(path)
            self.status_var.set(f"已复制 STEP 路径：{path}")

    # ----------------------------------------------------------------- jobs
    def poll_jobs(self) -> None:
        try:
            manager = self.bridge_manager
            job = manager.list(1)[0] if manager else None
            if job:
                status = job.get("status")
                frame_bg = "#113052" if status in ("queued", "running") else ("#0f3d2e" if status == "done" else "#451a1a")
                fg = "#93c5fd" if status in ("queued", "running") else ("#6ee7b7" if status == "done" else "#fca5a5")
                self.job_frame.configure(bg=frame_bg, highlightbackground="#1e40af" if status in ("queued", "running") else ("#166534" if status == "done" else "#7f1d1d"))
                for w in (self.job_title, self.job_text):
                    w.configure(bg=frame_bg)
                self.job_title.configure(text=f"EasyEDA 导入   ·   {'生成中…' if status in ('queued', 'running') else ('已完成' if status == 'done' else '失败')}")
                if status == "done":
                    jr = job.get("result") or {}
                    cov = jr.get("coverage") or {}
                    self.job_text.configure(text=f"{job.get('project_id')}\n总覆盖 {_pct(cov.get('total_coverage_pct'))} · 已校验 {_pct(cov.get('verified_coverage_pct'))} · 点击打开", fg=fg)
                elif status == "error":
                    self.job_text.configure(text=(job.get("error") or "生成失败")[:180], fg=fg)
                else:
                    self.job_text.configure(text=f"{job.get('project_id')} · 正在处理，请稍候…", fg=fg)
                if not self.job_frame.winfo_ismapped():
                    self.job_frame.grid(row=3, column=0, sticky="ew", padx=12, pady=6)
                state = (str(job.get("id")), str(status))
                if state != self._job_state_seen:
                    self._job_state_seen = state
                    if status == "done":
                        if job.get("id") not in self._notified_jobs:
                            self._notified_jobs.add(str(job.get("id")))
                            self.refresh_projects(job.get("project_id"))
                        self.title(f"PCBA 3D Workbench {__version__} — EasyEDA 导入完成：{job.get('project_id')}")
                    elif status == "error" and job.get("id") not in self._notified_jobs:
                        self._notified_jobs.add(str(job.get("id")))
                        messagebox.showwarning("EasyEDA 导入失败", str(job.get("error") or "未知错误"))
            else:
                if self.job_frame.winfo_ismapped():
                    self.job_frame.grid_remove()
        except Exception:
            pass
        # reschedule; use 1.2 s if running, else 2.5 s
        delay = 2500
        try:
            if self.bridge_manager:
                jobs = self.bridge_manager.list(1)
                if jobs and jobs[0].get("status") in ("queued", "running"):
                    delay = 1200
        except Exception:
            pass
        self.after(delay, self.poll_jobs)

    def _on_job_click(self, _event: Any = None) -> None:
        manager = self.bridge_manager
        if not manager:
            return
        jobs = manager.list(1)
        if jobs and jobs[0].get("status") == "done":
            self.refresh_projects(jobs[0].get("project_id"))

    def _update_status_bar(self) -> None:
        self.status_var.set(f"{self.bridge_status}    ·    桌面界面只读（EasyEDA 扩展可写入导入任务）    ·    {self.workspace}")


def main(workspace_dir: str | Path | None = None, port: int = 8765, ui: str = "auto",
         *, knowledge_path=None, solidcraft_cli=None) -> int:
    if workspace_dir is None:
        from .cli import _default_workspace
        workspace_dir = _default_workspace()
    options = {k: v for k, v in dict(knowledge_path=knowledge_path, solidcraft_cli=solidcraft_cli).items()
               if v is not None}
    if ui != "tk":
        try:
            from .desktop_shell import run_webview_desktop
            return run_webview_desktop(workspace_dir, port=port, **options)
        except ProjectError:
            raise
        except Exception as exc:
            if ui == "webview":
                raise WorkbenchError(f"WebView2 初始化失败 {exc}") from exc
            if sys.stderr:
                print(f"WebView2 不可用，改用 Tkinter。{exc}", file=sys.stderr)
    app = WorkbenchDesktop(workspace_dir, port=port, **options)
    if os.environ.get("PCBA_WORKBENCH_DESKTOP_SMOKE"):
        app.withdraw()
        def _smoke_close() -> None:
            print(json.dumps({"backend": "tk", "projects": len(app.projects), "selected": app.selected_id, "tabs": app.notebook.tabs() and len(app.notebook.tabs())}, ensure_ascii=False))
            app.on_close()
        app.after(800, _smoke_close)
    app.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
