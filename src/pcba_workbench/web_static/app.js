import {state as s, update, selectInstance} from './js/state.js';
import {api, bootstrap, refresh} from './js/api.js';
import {$, register, run, fail} from './js/ui.js';
import {initLayout} from './js/layout.js';
import {initPanels} from './js/panels.js';
import {initInspector} from './js/inspector.js';
import {initDrawer} from './js/drawer.js';
import {initModals} from './js/modals.js';
import {initViewport} from './js/viewport.js';
import {MeshViewer} from './js/stl.js';
import {envelopeMode,drawOverlay} from './js/geometry-view.js';

class STLViewer extends MeshViewer {
  get preview() { return envelopeMode(); }
  drawOverlay(mvp, view) { drawOverlay(this,mvp,view); }
}
function theme(value) {
  document.documentElement.dataset.theme=value;
  update({theme:value});
}
register({
  async theme() {
    theme(s.theme==='dark'?'light':'dark');
    try { localStorage.setItem('pcba.theme',s.theme); } catch {}
    if(s.interactive) s.settings=(await api('/api/settings','PUT',{theme:s.theme})).settings;
  }
});
function shortcut(e) {
  if(e.isComposing) return;
  const key=e.key.toLowerCase();
  const typing=e.target.matches('input,textarea,select,[contenteditable]');
  if(e.ctrlKey&&['k','r'].includes(key)) e.preventDefault();
  if($('#modal').open) return;
  if(key==='escape') {
    if(!$('#context').hidden) $('#context').hidden=true;
    else if(typing) e.target.blur();
    else selectInstance(null);
    return;
  }
  if(e.repeat) return;
  if(e.ctrlKey&&key==='k') run('palette');
  else if(!typing) {
    if(key==='?') run('help');
    if(s.detail && !e.ctrlKey && !e.altKey) {
      const views={'1':'iso','2':'top','3':'bottom','4':'front','5':'left','6':'right'};
      if(views[key]) run('angle',views[key]);
      else if(key==='f') run('focus');
      else if(key==='m') run('toggleMeasure');
      else if(key==='x') run('toggleClip');
      else if(key==='g') run('toggleGrid');
      else if(key==='c'&&!e.metaKey) run('toggleClearance');
      else if(key==='i') run('isolate');
    }
    if(s.interactive&&s.detail) {
      if(key==='f2') {e.preventDefault();run('rename');}
      if(e.ctrlKey&&key==='r') run('rebuild');
    }
  }
}
async function boot() {
  await bootstrap();
  let preferred=s.settings.theme;
  try {preferred=localStorage.getItem('pcba.theme')||preferred;} catch {}
  theme(preferred==='light'?'light':'dark');
  initLayout();
  initPanels();
  initDrawer();
  initInspector();
  initModals();
  initViewport(STLViewer);
  document.addEventListener('keydown',shortcut);
  await refresh(new URLSearchParams(location.hash.slice(1)).get('project'));
  $('#app').dataset.ready='true';
}
boot().catch(err=>{
  $('#viewport').textContent='工作区载入失败 · '+err.message;
  fail(err);
});
