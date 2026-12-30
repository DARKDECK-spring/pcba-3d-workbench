import {state as s, layers, instances, changedLayers, on, update, selectInstance, switchTab} from './state.js';
import {queueSnapshot, refresh, loadProject, regenerate, localPath, desktopBridge} from './api.js';
import {$,$$,esc,icon,pct,bar,badge,btn,search,toast,fail,register} from './ui.js';

export const modes={'3d':['3D 视口','cube'],'2d':['2D 摆放与覆盖','plane'],renders:['高清渲染图','camera'],diff:['版本差异与历史','diff']};
export const tabs={bom:['器件清单','table'],reports:['报告与校验','shield'],library:['模型库与缓存','layers'],console:['控制台与环境','console']};
const active=()=>s.projects.find(p=>p.id===s.selectedId);
const rail=(dock,name,sym)=>btn('collapse',name,sym,dock,'rail','展开'+name);
function commands() {
  const p=active();
  $('#commands').innerHTML=`${icon('brand')}<strong>PCBA 3D <span>Workbench</span></strong>
    <span class="crumb" title="${esc(p?.name)}">${icon('right')}<b class="cut">${esc(p?.name||'工作区')}</b></span>
    ${!s.interactive?'<span class="badge approx">只读</span>':''}
    <div class="row group">${btn('new','新建项目','new','','primary write')}
    ${p?btn('rebuild','原地重建','rebuild','','write','原地重建 Ctrl+R')+btn('regenerate','重新生成','run','','write'):''}
    ${btn('batch','批量任务','layers','','write','批量重新生成')}</div>
    ${p?`<div class="row group">${btn('export','导出交付包','export','','write')+btn('folder','打开目录','folder')}</div>`:''}
    <div class="row end">${btn('palette','Ctrl+K','search','','key','命令面板 Ctrl+K')}
    ${btn('doctor','','shield','','','环境自检')+btn('settings','','settings','','','设置与工具路径')}
    ${btn('theme','',s.theme==='dark'?'sun':'moon','','','切换明暗主题')+btn('reset','','layout','','','复位布局')}</div>`;
}
function projects() {
  const q=$('#project-search').value.toLowerCase().trim();
  $('#project-count').textContent=s.projects.length;
  $('#project-list').innerHTML=s.projects.filter(p=>(p.name+' '+p.id).toLowerCase().includes(q)).map(p=>{
    const c=p.coverage,missing=c.counts?.missing;
    return `<button class="project ${s.selectedId===p.id?'active':''}" data-action="project" data-value="${esc(p.id)}" title="${esc(p.name+' · '+p.id)}">
      <span class="row"><i class="dot ${p.validation.overall==='passed'?'verified':p.validation.overall==='failed'?'missing':'approx'}"></i>
      <b class="cut">${esc(p.name)}</b>${missing?`<small class="missing end">缺失 ${esc(missing)}</small>`:''}</span>
      <small class="row">总覆盖 ${pct(c.total_coverage_pct)} <span class="end">已校验 ${pct(c.verified_coverage_pct)}</span></small>
      ${bar(c.total_coverage_pct)}</button>`;
  }).join('')||'<div class="empty">无匹配项目</div>';
}
function context(e) {
  const row=e.target.closest('.project');
  if(!row) return;
  e.preventDefault();
  showContext(e,[['rename','重命名   F2','edit'],['rebuild','原地重建…','rebuild'],['export','导出交付包…','export'],
    ['folder','打开目录','folder'],['delete','删除项目…','trash']].map(([a,l,i])=>btn(a,l,i,row.dataset.value,a==='folder'?'':a==='delete'?'write missing':'write')).join(''));
}
export function componentContext(e,id) {
  const item=instances().find(i=>i.instance_id===id);
  if(!item) return;
  selectInstance(id);
  showContext(e,`<strong class="cut">${esc(item.refdes)}</strong>`+
    btn('focus','聚焦此器件 (F)','fit')+btn('isolate',s.isolatedInstanceId?'退出孤立':'孤立查看','cube')+
    btn('locate','在器件清单中定位','table')+
    btn('parametric','参数化定制外形 (B-09)…','edit','','write')+btn('bind','绑定厂家 STEP…','link','','write')+
    (s.interactive?btn('rotate','临时旋转 +90°','rebuild','','write'):'')+
    (item.override?btn('clearOverride','清除临时覆盖','close','','write'):''));
}
function showContext(e,html) {
  const menu=$('#context');
  menu.innerHTML=html;
  menu.hidden=false;
  menu.style.left=Math.min(innerWidth-menu.offsetWidth-4,e.clientX)+'px';
  menu.style.top=Math.min(innerHeight-menu.offsetHeight-4,e.clientY)+'px';
}
function tree() {
  const root=$('#assembly'),open=new Set($$('details[open]',root).map(el=>el.dataset.key));
  const y=$('.scroll',root)?.scrollTop||0;
  const dirty=changedLayers();
  root.innerHTML=`<h3>${icon('layers')}装配与图层 <small class="end">${dirty.length?'有未应用更改':'本地显隐'}</small></h3>
    <div class="scroll grow">${s.scene?Object.entries(layers).map(([key,[label,sym]])=>{
      const show=s.layerVisibility[key],holes=key==='board';
      const list=holes?s.scene.board.holes:instances().filter(i=>key==='ghosts'?i.status==='missing':key==='silkscreen'||i.layers.includes(key));
      const content=holes?list.map(h=>`<div class="hole">Ø${esc(h.diameter_mm)} · (${esc(h.x_mm)}, ${esc(h.y_mm)})</div>`).join(''):
        list.map(i=>btn('instance',i.refdes+'  '+i.footprint,'',i.instance_id,'leaf '+(s.selectedInstanceId===i.instance_id?'active':''))).join('');
      return `<div class="branch ${show?'':'muted'}"><details data-key="${key}" ${open.has(key)?'open':''}>
        <summary>${icon('right')}${icon(sym)}<span class="cut">${label}</span><small class="end">${list.length}</small></summary>
        ${content||'<small class="hole">无项目</small>'}</details>
        ${btn('eye','',show?'eye':'hidden',key,dirty.includes(key)?'blue':'',(show?'隐藏':'显示')+label)}</div>`;
    }).join(''):'<div class="empty">等待载入设计</div>'}</div>
    ${s.scene?btn('applyLayers','应用图层到 3D 模型','layers','','wide write','应用结构图层与二维丝印设置，幽灵仅供预览'):''}`;
  $('.scroll',root).scrollTop=y;
}
function stage() {
  const d=s.detail, c=d?.coverage, n=c?.counts||{};
  const count=s.scene?.clearance?.summary.warnings||0;
  $('#modes').innerHTML=`<div class="row modes">${Object.entries(modes).map(([k,[l,i]])=>btn('mode',l,i,k,k===s.viewportMode?'active':'')).join('')}</div>
    ${d?`<div class="row metrics"><span title="总覆盖（含自动近似） · ${esc(c.total_covered)}/${esc(c.denominator)}">总覆盖 <b class="blue">${pct(c.total_coverage_pct)}</b></span>
    <span title="自动近似与有来源待校验件均不计入">已校验覆盖 <b>${pct(c.verified_coverage_pct)}</b></span><span class="${n.missing?'missing':''}">缺失 <b>${esc(n.missing??'—')}</b></span>
    ${badge(d.validation.overall)}
    ${count?btn('clearance','预检告警 '+count,'warning','','clearance-kpi','基于包络的机械预检 · 查看干涉与间隙'):''}</div>`:''}`;
  const warnings=[];
  if(n.missing) warnings.push(`${n.missing} 件缺失几何（${instances().filter(i=>i.status==='missing').map(i=>i.refdes).join('、')}）`);
  if(n.approx_unverified) warnings.push(`${n.approx_unverified} 件自动近似，未校验`);
  if(n.sourced_unverified) warnings.push(`${n.sourced_unverified} 件有来源待校验`);
  if(d && !n.verified && !warnings.length) warnings.push('无已校验实例');
  if(d && c.total_target_met===false) warnings.push('总覆盖低于目标');
  const text=warnings.join(' · ')+' · 总覆盖含自动近似';
  $('#notice').innerHTML=warnings.length?`${icon('warning')}<span class="cut" title="${esc(text)}">${esc(text)}</span>${btn('dismiss','','close','','end','关闭提醒')}`:'';
}
const toolStatus={supported:'可用',untested:'未实测',not_detected:'未检测',incompatible:'不兼容',detected_b11_pending:'已检测 · 可选导出'};
export const toolText = t => [t?.version,toolStatus[t?.status]||'待检测'].filter(Boolean).join(' · ');
export function coordinates(x,y) {
  const slot=$('#coords');
  if(slot) slot.textContent=`X: ${Number.isFinite(x)?x.toFixed(2):'—'}   Y: ${Number.isFinite(y)?y.toFixed(2):'—'} mm`;
}
function status() {
  const d=s.detail;
  $('#status').innerHTML=`<button data-action="logs"><i class="dot ${s.online?'verified':'missing'}"></i>EasyEDA 桥接 ${s.online?'监听':'离线'} · ${esc(s.bridge_port)}</button>
    <button data-action="doctor">SolidCraft ${esc(toolText(s.doctor.solidcraft))}</button>
    <span class="cut">${d?esc(active()?.name)+'　/　'+d.design.instances+' 个实例　/　'+esc(d.revisions_count)+' 次修订':'本地工作区'}</span>
    <span id="coords" class="end mono"></span>${btn('help','?','','','','快捷键速查')}`;
  coordinates();
}
const running=j=>['running','queued'].includes(j.status);
export const jobName=j=>({easyeda_import:'EasyEDA 导入',generate:'新建项目',regenerate:'重新生成',rebuild:'原地重建',section_render:'剖切渲染',export_sld:'SolidWorks 原生导出'})[j.kind]||j.kind;
function jobs() {
  const j=s.jobs.find(j=>j.status==='running')||s.jobs.find(running)||s.jobs[0];
  $('#tasks').innerHTML=`<h3>${icon('link')}EasyEDA · 后台任务 ${btn('tab','','console','console','end','控制台')}</h3>
    ${j?`<button class="task" data-action="${j.status==='done'?'project':'tab'}" data-value="${esc(j.status==='done'?j.project_id:'console')}">
    <span class="row">${esc(jobName(j))}<small class="end">${esc(j.stage)} · ${esc(j.progress)}%</small></span>
    ${bar(j.progress)}<small class="cut ${j.error?'missing':''}" title="${esc(j.error||j.message)}">${esc(j.error||j.message||j.status)} · ${esc(j.project_id)}</small></button>`:'<small class="idle">队列空闲 · 等待本机导入</small>'}`;
}
let timer, polling=false, again=false;
async function poll() {
  if(polling) {again=true;return;}
  polling=true;
  try {
    const {jobs,batches}=await queueSnapshot();
    // A submission can finish while an older list request is in flight.
    if(again) return;
    if(!s.online) update({online:true});
    // /jobs only contains the latest 30 entries. Large batches can finish outside that window.
    const allJobs=(list,groups)=>new Map([...groups.flatMap(b=>b.jobs.map(j=>({...j,kind:'regenerate'}))),
      ...list].map(j=>[j.id,j]));
    const before=allJobs(s.jobs,s.batches);
    const finished=[...allJobs(jobs,batches).values()].filter(j=>!running(j)&&before.get(j.id)?.status!==j.status);
    if(JSON.stringify(batches)!==JSON.stringify(s.batches)) update({batches});
    if(JSON.stringify(jobs)!==JSON.stringify(s.jobs)) update({jobs});
    for(const j of finished) toast(j.error||jobName(j)+'完成 · '+j.project_id,!!j.error);
    const done=finished.find(j=>j.status==='done'&&j.kind==='generate')||finished.find(j=>j.status==='done');
    if(done) {
      s.cache=null;
      if(finished.some(j=>j.status==='done'&&j.kind==='section_render'&&j.project_id===s.selectedId)) s.image='section-preview';
      await refresh(done.kind==='generate'?done.project_id:null,
        finished.some(j=>j.project_id===s.selectedId&&j.status==='done'&&['regenerate','rebuild'].includes(j.kind)));
    }
  } catch(err) {
    if(s.online) {update({online:false});fail(err);}
  } finally {
    polling=false;
    timer=setTimeout(poll,again?0:s.jobs.some(running)||s.batches.some(running)?650:2500);
    again=false;
  }
}
export function initPanels() {
  $('#explorer').innerHTML=rail('left','项目','folder')+`<h3>${icon('folder')}项目浏览器 <small id="project-count"></small>
    ${btn('refresh','','rebuild','','end','刷新项目')+btn('collapse','','left','left','','折叠项目区')}</h3>
    ${search('project-search','搜索项目…')}<nav class="scroll" id="project-list"></nav>`;
  $('#project-search').oninput=projects;
  $('#project-list').oncontextmenu=context;
  document.addEventListener('pointerdown',e=>{if(!e.target.closest('#context')) $('#context').hidden=true;});
  document.addEventListener('click',()=>$('#context').hidden=true);
  window.addEventListener('blur',()=>$('#context').hidden=true);
  register({
    project:loadProjectById, refresh:()=>refresh(), instance:selectInstance,
    folder:id=>desktopBridge.openPath(localPath('',id||s.selectedId)),
    regenerate:()=>regenerate(), tab:switchTab, mode:viewportMode=>update({viewportMode}),
    eye:key=>update({layerVisibility:{...s.layerVisibility,[key]:!s.layerVisibility[key]}}),
    applyLayers:()=>{const {ghosts,...layer_selection}=s.layerVisibility;return regenerate({layer_selection});},
    dismiss:()=>$('#notice').hidden=true
  });
  on('projects',projects);
  on('project',()=>{ $('#notice').hidden=false; projects();commands();tree();stage();status(); });
  on('selectedInstanceId',()=>{ $('#context').hidden=true; tree(); });
  on('project',()=>$('#context').hidden=true);
  on('layerVisibility',tree);
  on('theme',commands);
  on('viewportMode',stage);
  on('clearance',stage);
  on('online',status);
  on('doctor',status);
  on('jobs',jobs);
  for(const event of ['queued','refreshQueue']) on(event,()=>{clearTimeout(timer);poll();});
  jobs();commands();status();
  timer=setTimeout(poll,1200);
}
async function loadProjectById(id) {
  if(id && id!==s.selectedId) await loadProject(id);
}
