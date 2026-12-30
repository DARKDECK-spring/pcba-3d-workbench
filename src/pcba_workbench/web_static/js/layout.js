import {state as s,on} from './state.js';
import {$,$$,register,fail} from './ui.js';

const defaults={left:272,right:312,bottom:236,leftClosed:false,rightClosed:false,bottomClosed:false};
let layout={...defaults};
const clamp=(n,min,max)=>Math.min(Math.max(n,min),Math.max(min,max));
function paint() {
  const w=$('#workspace');
  const budget=Math.max(0,w.clientWidth-420);
  const sizes={left:layout.leftClosed?30:Math.max(210,layout.left),
    right:layout.rightClosed?30:Math.max(244,layout.right),
    bottom:layout.bottomClosed?34:clamp(layout.bottom,146,w.clientHeight-220)};
  const excess=Math.max(0,sizes.left+sizes.right-budget);
  const spare=(layout.leftClosed?0:sizes.left-210)+(layout.rightClosed?0:sizes.right-244);
  for(const k of ['left','right','bottom']) {
    const closed=layout[k+'Closed'];
    if(k!=='bottom' && !closed && spare>0) {
      sizes[k]-=Math.min(excess/spare,1)*(sizes[k]-(k==='left'?210:244));
    }
    w.style.setProperty('--'+k,Math.round(sizes[k])+'px');
    $('#'+k).classList.toggle('closed',closed);
  }
}
function save() {
  paint();
  try { localStorage.setItem('pcba.layout',JSON.stringify(layout)); } catch {}
  window.pywebview?.api?.remember_layout({...layout}).catch(fail);
}
function openDock(k) {
  if(layout[k+'Closed']) {layout[k+'Closed']=false; save();}
}
export function initLayout() {
  let saved=s.settings.dock_layout;
  try { saved=JSON.parse(localStorage.getItem('pcba.layout'))||saved; } catch {}
  for(const [key,v] of Object.entries(defaults)) {
    const n=saved?.[key];
    if(typeof v==='boolean'?typeof n==='boolean':Number.isInteger(n)&&n>=100&&n<=10000) layout[key]=n;
  }
  paint();
  window.addEventListener('resize',paint);
  on('openDock',openDock);
  register({
    collapse:k=>{layout[k+'Closed']=!layout[k+'Closed'];save();},
    reset:()=>{layout={...defaults}; save();}
  });
  for(const divider of $$('.split')) {
    const k=divider.dataset.split;
    divider.ondblclick=()=>{layout[k]=defaults[k];layout[k+'Closed']=false;save();};
    divider.onpointerdown=e=>{
      if(e.button!==0) return;
      divider.setPointerCapture(e.pointerId);
      openDock(k);
      document.body.classList.add('dragging');
      const w=$('#workspace').getBoundingClientRect();
      const opposite=k==='left'?'right':'left';
      const otherWidth=$('#'+opposite).clientWidth;
      divider.onpointermove=ev=>{
        layout[k]=Math.round(k==='bottom'?clamp(w.bottom-ev.clientY,146,w.height-220):
          clamp(k==='left'?ev.clientX-w.left:w.right-ev.clientX,k==='left'?210:244,w.width-otherWidth-420));
        paint();
      };
      divider.onlostpointercapture=()=>{
        divider.onpointermove=null;
        document.body.classList.remove('dragging');
        save();
      };
    };
  }
}
