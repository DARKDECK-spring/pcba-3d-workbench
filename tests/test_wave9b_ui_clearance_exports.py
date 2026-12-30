"""Wave 9B offline contracts and a real, isolated Edge WebView2 interaction probe."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

from pcba_workbench.adapters.solidcraft_cli import SolidCraftCLI
from pcba_workbench.desktop_shell import DesktopBridgeAPI
from pcba_workbench.domain import Board, DesignSnapshot, Hole, Instance
from pcba_workbench.pipeline import generate_project_from_snapshot
from pcba_workbench.web import STATIC_DIR, create_server
from tests.test_wave9a_clearance_glb_eagle import ELEMENTS, ROUND

ROOT = Path(__file__).resolve().parents[1]


class PortableTests(unittest.TestCase):
    def test_all_es_modules(self):
        modules = sorted(STATIC_DIR.rglob("*.js"))
        self.assertIn(STATIC_DIR / "app.js", modules)
        for path in modules:
            with self.subTest(module=path.name):
                result = subprocess.run(["node", "--check", "--input-type=module"], input=path.read_bytes(),
                                        capture_output=True, timeout=15)
                self.assertEqual(result.returncode, 0, result.stderr)

    def test_no_external_resources(self):
        for path in STATIC_DIR.rglob("*"):
            if path.suffix in {".js", ".html", ".css", ".svg"}:
                self.assertNotRegex(path.read_bytes(), rb"""(?i)https?://|["'(]\s*//|@font-face""", path.name)

    def test_controls_and_routes(self):
        contracts = {
            "app.js": ("key==='c'", "run('toggleClearance')"),
            "js/state.js": ("showClearance:true",),
            "js/geometry-view.js": ("overlap_bbox", "hole_clearance", "board_overhang", "clearance-marks",
                                    "toggleClearance", "drawClearance", "planClearance"),
            "js/viewport.js": ("focusClearance:", "toggleClearance:", "showClearance"),
            "js/drawer.js": ("干涉与间隙", "基于包络的机械预检", "/clearance?", "hole_keepout_mm", "focusClearance"),
            "js/panels.js": ("预检告警", "btn('clearance'", "on('clearance'"),
            "js/inspector.js": ("/export-glb", "/export-dossier", "glb", "dossier", "exportGlb", "exportDossier"),
            "js/modals.js": ("eagle_brd", "Eagle / Fusion PCB", "GLB (glTF 2.0)", "HTML 工程审查册",
                             "C:'切换干涉高亮", "toggleClearance", "exportGlb", "exportDossier"),
        }
        for path, terms in contracts.items():
            source = (STATIC_DIR / path).read_text(encoding="utf-8")
            for term in terms:
                self.assertIn(term, source, path)

    def test_desktop_open_limited_to_review_route(self):
        with tempfile.TemporaryDirectory() as tmp, patch("os.startfile", create=True) as launch:
            api = DesktopBridgeAPI(tmp, 8765)
            project = Path(tmp) / "projects/demo"
            for name in ("reports/dossier.html", "exports/pcba.glb", "reports/extra.html", "other/dossier.html"):
                path = project / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.touch()
            api.open_path(project / "reports/dossier.html")
            launch.assert_called_once_with("http://127.0.0.1:8765/media/demo/reports/dossier.html")
            api.open_path(project / "exports/pcba.glb")
            for name in ("reports/extra.html", "other/dossier.html"):
                with self.assertRaises(ValueError):
                    api.open_path(project / name)
            self.assertEqual(launch.call_count, 2)


@unittest.skipUnless(sys.platform == "win32", "Windows Edge WebView2")
class DesktopTests(unittest.TestCase):
    def test_webview2_clearance_exports_and_eagle(self):
        with tempfile.TemporaryDirectory(dir=ROOT, prefix="wave9b-") as tmp:
            root = Path(tmp)
            wires = "".join(f'<wire x1="{x}" y1="{y}" x2="{a}" y2="{b}" curve="{r}" layer="20"/>'
                            for x, y, a, b, r in ROUND)
            source = root / "preview.brd"
            elements = ELEMENTS.replace('name="R1"', 'name="R1&lt;img src=x&gt;"')
            source.write_text(f'<eagle version="9.6"><drawing><board><plain>{wires}'
                              '<hole x="20" y="15" drill="2"/></plain>'
                              f'<elements>{elements}</elements></board></drawing></eagle>', encoding="utf-8")
            parts = [Instance(key, key, "top", x, 0, 0, footprint="R1206", supplier_part="C123")
                     for key, x in (("R1", 0), ("R2", -0.6), ("R3", -9.8))]
            snapshot = DesignSnapshot("1.0", "synthetic", "clearance", "", "",
                                      Board(20, 14, 1.6, [Hole(3.5, 0, 2)]), parts).finalize_revision()
            design = root / "synthetic.json"
            design.write_text(json.dumps(snapshot.to_dict()), encoding="utf-8")
            generate_project_from_snapshot(root, "demo", snapshot, design, SolidCraftCLI(), render_views=())
            result = subprocess.run([sys.executable, "-m", "tests.test_wave9b_ui_clearance_exports", str(root)],
                                    env=dict(os.environ, PYTHONIOENCODING="utf-8"), cwd=ROOT, timeout=80,
                                    capture_output=True, encoding="utf-8", errors="replace")
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("Wave 9B WebView2 OK", result.stdout)
            project = root / "projects/demo"
            self.assertEqual((project / "exports/pcba.glb").read_bytes()[:4], b"glTF")
            self.assertIn("已校验覆盖", (project / "reports/dossier.html").read_text(encoding="utf-8"))
            published = json.loads((project / "reports/clearance.json").read_text(encoding="utf-8"))
            self.assertEqual(published["hole_keepout_mm"], 1.0)


def run_probe(root):
    import webview
    from pcba_workbench.desktop_shell import _prepare_winforms

    with create_server(root, 0) as server:
        worker = threading.Thread(target=server.serve_forever, args=(.05,), daemon=True)
        worker.start()
        try:
            # Hidden WebView2 suspends requestAnimationFrame. Let the camera animate without taking focus.
            win = webview.create_window("Wave 9B", f"http://127.0.0.1:{server.server_port}/",
                                        width=1440, height=900, focus=False)
            results = []

            def probe():
                ready = threading.Event()
                try:
                    if win.events.loaded.wait(15) and win.gui.renderer == "edgechromium":
                        code = PROBE.replace("BOARD_PATH", json.dumps(str(root / "preview.brd")))
                        win.evaluate_js(code, lambda value: (results.append(value), ready.set()))
                        ready.wait(45)
                finally:
                    win.destroy()

            with tempfile.TemporaryDirectory(dir=root, ignore_cleanup_errors=True) as profile:
                _prepare_winforms(profile)
                webview.start(probe, gui="edgechromium", storage_path=profile)
            if results != ["OK"]:
                raise RuntimeError(results)
            print("Wave 9B WebView2 OK")
        finally:
            server.shutdown()
            worker.join(5)


PROBE = r"""(async()=>{
  const q=sel=>document.querySelector(sel), click=sel=>q(sel).click();
  const check=(ok,msg)=>{if(!ok)throw Error(msg)};
  const wait=async(fn,msg)=>{
    const until=performance.now()+7000;
    while(performance.now()<until){
      if(fn())return;
      await new Promise(r=>setTimeout(r,75));
    }
    throw Error(msg+' '+(q('#form-error')?.textContent||q('#toast')?.textContent||q('.loading')?.textContent));
  };
  const key=(key,ctrlKey=false)=>document.body.dispatchEvent(new KeyboardEvent('keydown',{key,ctrlKey,bubbles:true}));
  const set=(sel,value,event='input')=>{
    const el=q(sel); el.value=value; el.dispatchEvent(new Event(event,{bubbles:true}));
  };
  function colors(){
    const canvas=q('#overlay'), ctx=canvas.getContext('2d');
    const pixels=ctx.getImageData(0,0,canvas.width,canvas.height).data;
    const inks=['component_overlap','hole_clearance','board_overhang'].map(kind=>
      parseInt(getComputedStyle(canvas).getPropertyValue('--'+kind).trim().slice(1),16));
    const counts=[0,0,0];
    for(let i=0;i<pixels.length;i+=4){
      if(pixels[i+3]<245)continue;
      const j=inks.indexOf((pixels[i]<<16)+(pixels[i+1]<<8)+pixels[i+2]);
      if(j>=0)counts[j]++;
    }
    return counts;
  }
  function bounds(width,height){
    const el=q('#viewport');
    el.style.cssText='flex:none;width:'+width+'px;height:'+height+'px';
    const view=el.getBoundingClientRect();
    const boxes=['.floating','#viewcube','#clip-bar'].map(s=>q(s).getBoundingClientRect());
    for(const [i,a] of boxes.entries()){
      check(a.width>0&&a.height>0&&a.left>=view.left-1&&a.right<=view.right+1&&a.top>=view.top-1&&
        a.bottom<=view.bottom+1,'bounds '+width+' '+height+' '+i);
      for(const b of boxes.slice(i+1))
        check(a.right<=b.left||b.right<=a.left||a.bottom<=b.top||b.bottom<=a.top,'overlap '+width+' '+height);
    }
  }
  try{
    await wait(()=>q('#app[data-ready]')&&q('#mesh')&&!q('.loading'),'WebGL load');
    const ctx=window.__pcbaViewportHooks.context;
    check(ctx().showClearance&&ctx().scene.clearance.summary.warnings===3,'default findings');
    check(q('.clearance-count').textContent==='3','warning count');
    check(colors().every(n=>n>3),'3D inks '+colors());
    key('c'); check(!ctx().showClearance&&colors().every(n=>n===0),'3D off '+colors());
    click('[data-action=toggleClearance]');check(colors().every(n=>n>3),'3D on');
    key('x');
    for(const theme of ['dark','light']){
      if(ctx().theme!==theme)click('[data-action=theme]');
      check(colors().every(n=>n>3),'3D theme '+theme+' '+colors());
      for(const wh of [[360,120],[420,200],[540,300],[760,340],[1100,450]])bounds(...wh);
      q('#viewport').style.cssText='';
    }
    key('x');
    click('.clearance-kpi');
    check(q('#report-body').textContent.includes('基于包络的机械预检')&&q('#report-body').textContent.includes('近似'),'scope');
    check(document.querySelectorAll('#report-body tbody tr').length===3,'3 findings');
    const recalc=async value=>{
      set('[name=hole_keepout_mm]',value);click('#clearance-controls [type=submit]');
      await wait(()=>ctx().scene.clearance.hole_keepout_mm===value,'recalc '+value);
    };
    await recalc(.1);
    check(colors()[1]===0&&q('.clearance-kpi').textContent.includes('2'),'ring removed');
    await recalc(1);
    check(colors()[1]>3,'ring restored');
    click('[data-action=focusClearance][title="定位 R1"]');
    check(ctx().selectedInstanceId==='R1'&&q('#mesh'),'focus 3D');
    await wait(()=>!q('[data-action=angle].active'),'3D camera');
    click('[data-action=mode][data-value="2d"]');
    for(const selector of ['rect.component_overlap','circle.hole_clearance','rect.board_overhang'])
      check(q('#plan '+selector),selector);
    key('C');check(!ctx().showClearance&&!q('.clearance-marks'),'2D off');key('c');
    await recalc(2);
    check(+q('#plan .hole_clearance').getAttribute('r')===3,'2D radius');
    check(q('.clearance-count').textContent==='4'&&q('.clearance-kpi').textContent.includes('4'),'updated count');
    const initial=q('#plan').getAttribute('viewBox');
    click('[data-action=focusClearance][title="定位 R3"]');
    await wait(()=>ctx().selectedInstanceId==='R3'&&q('#plan').getAttribute('viewBox')!==initial,'2D focus');
    click('[data-action=deselect]');
    click('#generation [value=glb]');
    for(const [action,file] of [['exportGlb','pcba.glb'],['exportDossier','dossier.html']]){
      click('#right [data-action='+action+']');
      await wait(()=>q('#deliveries a[download][href$="'+file+'"]'),'export '+file);
      check(q('#deliveries [data-action=open][data-value$="'+file+'"]'),'open '+file);
      const download=await fetch(q('#deliveries a[download][href$="'+file+'"]').href);
      check(download.ok&&+(download.headers.get('content-length'))>100,'download '+file);
    }
    check(q('#generation [value=glb]').checked&&ctx().scene.clearance.hole_keepout_mm===2,'preserve inputs');
    click('#commands [data-action=export]');
    await wait(()=>q('#modal [name=include]'),'bundle');
    for(const kind of ['glb','dossier'])check(q('#modal [value='+kind+']').checked,'bundle '+kind);
    click('#modal [data-action=close]');
    for(const action of ['new','rebuild']){
      click('#commands [data-action='+action+']');
      await wait(()=>q('#modal[open] [name=adapter]'),'wizard');
      set('[name=adapter]','eagle_brd','change');
      check(!q('#thickness').hidden,'thickness');
      set('[name=input_path]',BOARD_PATH);
      set('[name=default_thickness_mm]',2.2);
      click('[data-action=preview]');
      await wait(()=>q('#preview tbody'),'Eagle preview');
      const text=q('#preview').textContent;
      check(['圆角 R2','2.2','孔 1','器件 2','排除 4','R1<img src=x>','C1'].every(s=>text.includes(s)),text);
      check(!q('#preview img'),'escaped refdes');
      click('#modal [data-action=close]');
    }
    key('k',true);
    for(const name of ['clearance','toggleClearance','exportGlb','exportDossier'])
      check(q('#matches [data-action='+name+']'),name);
    click('#matches [data-action=clearance]');
    key('?');check(q('#modal').textContent.includes('切换干涉高亮'),'help');
    return 'OK';
  }catch(e){return String(e)+' '+e.stack}
})()"""


if __name__ == "__main__":
    run_probe(Path(sys.argv[1]))
