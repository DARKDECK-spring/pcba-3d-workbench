"""Offline Wave 8 integration tests using a disposable workspace."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch
from urllib.request import urlopen

from pcba_workbench.bridge import JobManager
from pcba_workbench.web import STATIC_DIR, create_server
from pcba_workbench.workbench_api import preview_input
from tests.test_wave7_pro_features import ROUND, FOOTPRINTS
from tests.web_fixtures import prepare_project

ROOT = Path(__file__).resolve().parents[1]


class Wave8Tests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(dir=ROOT, prefix="wave8-")))

    def test_modules_and_routes(self):
        modules = list(STATIC_DIR.rglob("*.js"))
        for path in modules:
            with self.subTest(module=path.name):
                result = subprocess.run(["node", "--check", path], capture_output=True, timeout=15)
                self.assertEqual(result.returncode, 0, result.stderr)
        source = "\n".join(p.read_text(encoding="utf-8") for p in modules)
        for route in ("/api/models/templates", "/api/models/create-parametric", "kicad_pcb",
                      "/api/projects/batch-regenerate", "/api/batches", "/export-sld"):
            self.assertIn(route, source)

    def test_grid_geometry_and_animation(self):
        code = """
        import assert from 'node:assert/strict';
        import {MeshViewer} from './js/stl.js';
        let points, callback;
        const gl={createBuffer:()=>1,bindBuffer(){},bufferData:(_,data)=>points=data,deleteBuffer(){}};
        const v=Object.assign(Object.create(MeshViewer.prototype),{gl,loaded:true,render(){},onViewChange(){},
          yaw:Math.PI*2-.1,pitch:.5,dist:10,baseDist:60,target:[1,2,3],center:[0,0,0],radius:12});
        v.setBoard({width_mm:80,height_mm:60,thickness_mm:1.25});
        assert.deepEqual(v.gridCounts,[44,44,2,2]);
        assert(points.every((n,i)=>i%3===2?n===-1.25:n%5===0));
        globalThis.requestAnimationFrame=fn=>{callback=fn;return 42};
        globalThis.cancelAnimationFrame=id=>{assert.equal(id,42);callback=null};
        v.setView('right');
        callback(performance.now()+110);
        assert(v.yaw>6.2 && v.yaw<Math.PI*2 && v.dist>35 && v.dist<60);
        assert(v.pitch>0 && v.pitch<.25 && v.target[0]>0 && v.target[0]<.5);
        callback(performance.now()+230);
        assert.deepEqual(v.target,v.center);
        v.focusOn([3,4,5],10);
        callback(performance.now()+230);
        assert.deepEqual(v.target,[3,4,5]);
        v.setView('top');v.dispose();assert.equal(callback,null);
        """
        subprocess.run(["node", "--input-type=module", "-e", code], cwd=STATIC_DIR, check=True, timeout=15)

    def test_offline_files(self):
        with create_server(self.root, 0) as server:
            thread = threading.Thread(target=server.serve_forever, args=(.05,), daemon=True)
            thread.start()
            try:
                for path in STATIC_DIR.rglob("*"):
                    if not path.is_file():
                        continue
                    name = path.relative_to(STATIC_DIR).as_posix()
                    url = "/" if name == "index.html" else "/static/" + name
                    with urlopen(f"http://127.0.0.1:{server.server_port}{url}", timeout=10) as response:
                        self.assertEqual(response.status, 200)
                        body = response.read()
                        self.assertEqual(body, path.read_bytes())
                        self.assertNotRegex(body, rb'''(?i)https?://|["'(]\s*//''', name)
            finally:
                server.shutdown()
                thread.join(5)

    def test_standard_thickness_preview_and_queue(self):
        path = self.root / "std.json"
        data = {"head": {"docType": "3"}, "shape": ["TRACK~1~10~~0 0 100 0 100 80 0 80 0 0~id1",
                "LIB~40~30~package\x60R1206~90~~gge1~2#@$TEXT~P~40~30~1~0~~4~~4~R1~M"]}
        path.write_text(json.dumps(data))
        self.assertEqual(preview_input(path, "easyeda_std", default_thickness_mm=2.1)["board_thickness_mm"], 2.1)
        path.write_text(json.dumps(dict(data, board_thickness_mm=1.2)))
        self.assertEqual(preview_input(path, "easyeda_std", default_thickness_mm=2.1)["board_thickness_mm"], 1.2)
        with patch.object(JobManager, "_enqueue", return_value={}) as enqueue:
            manager = JobManager(self.root)
            self.addCleanup(manager.close)
            for submit in (manager.submit_generate, manager.submit_rebuild):
                submit("sample", path, "easyeda_std", default_thickness_mm=2.1)
                self.assertEqual(enqueue.call_args.args[1]["default_thickness_mm"], 2.1)

    @unittest.skipUnless(sys.platform == "win32", "Windows WebView2")
    def test_webview2_interactions(self):
        prepare_project(self.root, cad=True)
        (self.root / "test.kicad_pcb").write_text(f"(kicad_pcb (version 20240108) {ROUND} {FOOTPRINTS})")
        result = subprocess.run([sys.executable, "-m", "tests.test_wave8_ui_integration", str(self.root)],
                                env=dict(os.environ, PCBA_WORKBENCH_DESKTOP_SMOKE="1", PYTHONIOENCODING="utf-8"),
                                cwd=ROOT, timeout=80, capture_output=True, encoding="utf-8", errors="replace")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("Wave 8 WebView2 OK", result.stdout)


def run_probe(root):
    import webview
    from pcba_workbench.desktop_shell import _prepare_winforms

    with create_server(root, 0) as server, patch.object(server.job_manager, "_execute", return_value={}) as execute, \
            patch("pcba_workbench.doctor.discover_solidworks", return_value=Path(sys.executable)):
        thread = threading.Thread(target=server.serve_forever, args=(.05,), daemon=True)
        thread.start()
        results = []
        win = webview.create_window("Wave 8", f"http://127.0.0.1:{server.server_port}/",
                                    width=1280, height=800, hidden=True)

        def probe():
            ready = threading.Event()
            try:
                if win.events.loaded.wait(15) and win.gui.renderer == "edgechromium":
                    code = PROBE.replace("PCB_PATH", json.dumps(str(root / "test.kicad_pcb")))
                    win.evaluate_js(code, lambda value: (results.append(value), ready.set()))
                    ready.wait(45)
            finally:
                win.destroy()

        try:
            with tempfile.TemporaryDirectory(dir=root, ignore_cleanup_errors=True) as profile:
                _prepare_winforms(profile)
                webview.start(probe, gui="edgechromium", storage_path=profile)
            if results != ["OK"]:
                raise RuntimeError(results)
            jobs = [call.args[0] for call in execute.call_args_list]
            if [j["kind"] for j in jobs] != ["regenerate", "export_sld"] or jobs[0]["options"]["export_quality"] != "fine":
                raise RuntimeError(jobs)
            print("Wave 8 WebView2 OK")
        finally:
            server.shutdown()
            thread.join(5)


PROBE = r"""(async()=>{
  const q=s=>document.querySelector(s), click=s=>q(s).click(), check=(v,msg)=>{if(!v) throw Error(msg)};
  const wait=async(fn,msg)=>{
    for(let i=0;i<120;i++){if(fn())return;await new Promise(r=>setTimeout(r,80))}
    throw Error(msg+' '+(q('#form-error')?.textContent||q('.loading')?.textContent||q('#toast')?.textContent));
  };
  const key=(key,ctrlKey=false)=>document.body.dispatchEvent(new KeyboardEvent('keydown',{key,ctrlKey,bubbles:true}));
  const set=(name,value,event='input')=>{
    const el=q('#modal [name='+name+']');el.value=value;el.dispatchEvent(new Event(event,{bubbles:true}));
  };
  try {
    await wait(()=>q('#app[data-ready]') && q('#mesh') && !q('.loading'),'WebGL');
    check(q('#mesh').getContext('webgl').getError()===0,'GL error');
    const ctx=window.__pcbaViewportHooks.context;
    check(ctx().showGrid,'default grid');key('g');check(!ctx().showGrid,'grid toggle');key('g');key('x');
    for(const width of [420,760,1100]){
      q('#viewport').style.width=width+'px';
      const boxes=['.floating','#viewcube','#clip-bar'].map(s=>q(s).getBoundingClientRect());
      for(const [j,a] of boxes.entries()){
        check(a.width && a.right<=q('#viewport').getBoundingClientRect().right+1,'bounds '+width);
        for(const b of boxes.slice(j+1))check(a.right<=b.left||b.right<=a.left||a.bottom<=b.top||b.bottom<=a.top,'overlap '+width);
      }
    }
    q('#viewport').style.width='';key('x');
    const mesh=q('#mesh'), rect=mesh.getBoundingClientRect();
    let hit;
    for(let y=0;y<rect.height && !hit;y+=5)for(let x=0;x<rect.width;x+=5){
      const point={clientX:Math.round(rect.left+x),clientY:Math.round(rect.top+y),bubbles:true};
      mesh.dispatchEvent(new PointerEvent('pointermove',point));
      if(!q('.pick-tip').hidden){hit=point;break}
    }
    check(hit && q('.pick-tip').textContent.includes('mm'),'3D hover');
    mesh.dispatchEvent(new PointerEvent('contextmenu',{...hit,button:2}));
    check(!q('#context').hidden && q('.pick-tip').hidden,'3D menu');
    key('Escape');
    click('#bom tbody tr');key('i');
    check(ctx().isolatedInstanceId && q('[data-shade=xray].active') && q('.isolation button'),'isolate 3D');
    click('[data-action=mode][data-value="2d"]');
    check(q('#plan .dim') && q('#plan .selected'),'isolate 2D');
    click('.isolation button');
    q('#plan [data-inst] polygon').dispatchEvent(new MouseEvent('contextmenu',{bubbles:true}));
    check(!q('#context').hidden && q('#context [data-action=rotate]'),'context');
    click('#context [data-action=locate]');check(q('#bom tr.active'),'locate');
    click('[data-action=mode][data-value=renders]');
    q('#bom tbody tr').dispatchEvent(new MouseEvent('dblclick',{bubbles:true}));
    check(q('#mesh') && ctx().selectedInstanceId,'BOM focus');
    click('#right [data-action=parametric]');
    await wait(()=>q('#parameters input'),'templates');
    check(q('[name=template]').options.length===5,'template count');
    set('template','board_module','change');set('length_mm',28);set('width_mm',12);
    check(q('#envelope').textContent.includes('28 × 12 × 8.6'),q('#envelope').textContent);
    set('header_rows',0);check(q('#envelope').textContent.includes('× 3.1'),'empty standoff');
    click('[name=confirm_verified]');click('#modal [type=submit]');
    await wait(()=>q('#form-error').textContent.includes('来源'),'evidence');
    click('[name=confirm_verified]');click('#modal [type=submit]');
    await wait(()=>!q('#modal').open,'create');
    check(ctx().scene.instances.find(i=>i.instance_id===ctx().selectedInstanceId).custom_binding,'binding');
    for(const action of ['new','rebuild']){
      click('#commands [data-action='+action+']');
      await wait(()=>q('#modal [name=adapter]'),'wizard');
      set('adapter','kicad_pcb','change');set('input_path',PCB_PATH);set('default_thickness_mm',2.2);
      click('[data-action=preview]');
      await wait(()=>q('#preview tbody'),'preview');
      const text=q('#preview').textContent;
      check(['圆角 R2','2.2','排除','U1'].every(x=>text.includes(x)),text);
      click('#modal [data-action=close]');
    }
    key('k',true);
    for(const a of ['parametric','batch','exportSld','toggleGrid','exitIsolation'])
      check(q('#matches [data-action='+a+']'),a);
    click('#matches [data-action=batch]');click('[data-action=invertProjects]');click('[data-action=allProjects]');
    set('export_quality','fine','change');click('#modal [type=submit]');
    await wait(()=>q('#jobs .batches')?.textContent.includes('100%'),'batch');
    click('#commands [data-action=export]');
    await wait(()=>q('#modal [data-action=exportSld]'),'export dialog');
    click('#modal [data-action=exportSld]');
    check(q('#modal').textContent.includes('COM'),'confirmation');
    click('#modal [type=submit]');
    await wait(()=>q('#jobs')?.textContent.includes('SolidWorks 原生导出'),'SLD');
    return 'OK';
  } catch(e){return String(e)+' '+e.stack}
})()"""


if __name__ == "__main__" and os.environ.get("PCBA_WORKBENCH_DESKTOP_SMOKE") == "1":
    run_probe(Path(sys.argv[1]))
