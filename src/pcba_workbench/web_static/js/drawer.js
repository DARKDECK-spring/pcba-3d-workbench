import {state as s, instances, switchTab, on, update, emit, selectInstance} from './state.js';
import {api,post,project} from './api.js';
import {tabs,jobName,toolText} from './panels.js';
import {size} from './inspector.js';
import {renderMarkdown} from './markdown.js';
import {$,$$,btn,display,esc,side,badge,table,options,search,register,run,bar,fail,toast,statuses} from './ui.js';

const cols={refdes:'位号',status:'模型状态',side:'板面',footprint:'封装',manufacturer_part:'MPN',supplier_part:'LCSC',
  x_mm:'X / mm',y_mm:'Y / mm',rotation_deg:'旋转 °',manufacturer:'厂家',family:'器件族',model_key:'模型键',source:'来源',reason:'备注'};
const defaults=()=>({q:'',status:'',side:'',sort:'refdes',dir:1});
let filter=defaults(), report='',checkFilter='',library='models', consoleTab='tools';
const collator=new Intl.Collator('zh-CN',{numeric:true});
function filtered() {
  const f=filter,q=f.q.trim().toLowerCase();
  return instances().filter(i=>(!f.status||i.status===f.status)&&(!f.side||i.side===f.side)&&
    (!q||[i.instance_id,i.value,i.label,statuses[i.status],...Object.keys(cols).map(k=>i[k])].join(' ').toLowerCase().includes(q)))
    .sort((a,b)=>f.dir*(typeof a[f.sort]==='number'?a[f.sort]-b[f.sort]:collator.compare(a[f.sort]||'',b[f.sort]||'')));
}
function csv() {
  const quote=v=>{
    let text=String(v??'');
    if(typeof v==='string' && /^[\s]*[=+\-@]/.test(text)) text="'"+text;
    return '"'+text.replaceAll('"','""')+'"';
  };
  const rows=[['实例 ID',...Object.values(cols)],...filtered().map(i=>[i.instance_id,...Object.keys(cols).map(k=>i[k])])];
  const a=document.createElement('a');
  a.href=URL.createObjectURL(new Blob(['\uFEFF',rows.map(row=>row.map(quote).join(',')).join('\r\n')],{type:'text/csv;charset=utf-8'}));
  a.download=s.selectedId+'-bom.csv';
  a.click();
  setTimeout(()=>URL.revokeObjectURL(a.href),3000);
}
function highlight(scroll=false) {
  for(const tr of $$('#bom tr[data-value]')) {
    const active=tr.dataset.value===s.selectedInstanceId;
    tr.classList.toggle('active',active);
    if(active&&scroll) tr.scrollIntoView({block:'nearest',inline:'nearest'});
  }
}
function drawRows(resetScroll=false) {
  const rows=filtered();
  const box=$('#bom');
  $('#bom-count').textContent=rows.length+' / '+instances().length;
  box.innerHTML=`<table><thead><tr>${Object.entries(cols).map(([k,l])=>`<th>${btn('sort',l,filter.sort===k?(filter.dir>0?'up':'down'):'',k)}</th>`).join('')}</tr></thead>
    <tbody>${rows.map(i=>`<tr data-action="instance" data-value="${esc(i.instance_id)}">${Object.keys(cols).map(k=>
    `<td class="${typeof i[k]==='number'?'numeric':''}" title="${esc(typeof i[k]==='number'?String(+Number(i[k]).toFixed(4)):i[k])}">${k==='status'?badge(i[k]):k==='side'?side(i[k]):display(i[k])}</td>`).join('')}</tr>`).join('')}</tbody></table>
    ${rows.length?'':'<div class="empty">没有匹配的器件</div>'}`;
  if(resetScroll) box.scrollLeft=0;
  highlight();
}
function segments(action,items,current) {
  return `<div class="row segment">${Object.entries(items).map(([k,l])=>btn(action,l,'',k,k===current?'active':'')).join('')}</div>`;
}
function bom(root) {
  root.innerHTML=`<div class="row tools">${search('bom-search','搜索位号、封装、料号…',filter.q)}
    ${segments('filter',{'':'全部',...statuses,approx_unverified:'自动近似'},filter.status)}
    <select id="side">${options({'':'全部板面',top:'顶层',bottom:'底层'},filter.side)}</select>
    <small class="end" id="bom-count"></small>${btn('csv','CSV','download','','','导出筛选结果 CSV')}</div>
    <div id="bom" class="scroll grow"></div>`;
  $('#bom-search').oninput=e=>{filter.q=e.target.value;drawRows(true);};
  $('#side').onchange=e=>{filter.side=e.target.value;drawRows(true);};
  $('#bom').ondblclick=e=>{
    const row=e.target.closest('tr[data-value]');
    if(row) { selectInstance(row.dataset.value); run('focus'); }
  };
  drawRows();
}
const findingNames={component_overlap:'器件干涉',hole_clearance:'安装孔间隙',board_overhang:'板边悬挑'};
const directions={left:'左',right:'右',top:'上',bottom:'下'};
function reading(f) {
  if(f.kind==='component_overlap') return `最小穿透 ${display(f.min_penetration_mm)} · XYZ ${display(f.penetration_mm)}`;
  if(f.kind==='hole_clearance') {
    const h=f.hole;
    return `${f.intrudes_hole?'侵占孔区':'净距'} ${display(f.clearance_mm)} · Ø${display(h.diameter_mm)} ${display([h.x_mm,h.y_mm])}`;
  }
  return Object.entries(f.overhang_mm).map(([side,value])=>esc(directions[side])+' '+display(value)).join(' · ');
}
function clearancePanel(body) {
  const scene=s.scene, data=scene.clearance;
  if(!data) {body.textContent='此项目暂无预检数据';return;}
  const stats={overlaps:'碰撞',hole_violations:'孔隙违规',overhangs:'悬挑',evaluated_instances:'已评估实例'};
  const rows=data.findings.map(f=>[
    f.severity==='warn'?badge('warn'):'<span class="badge blue"><i></i>提示</span>',
    `<span class="${f.severity==='info'?'blue':esc(f.kind)}">${esc(findingNames[f.kind])}</span>`,
    esc(f.refs?.join(' / ')||f.refdes),reading(f),
    f.involves_approx?'<span class="approx">含近似 · 未校验</span>':'否',
    (f.instance_ids||[f.instance_id]).map((id,index,ids)=>btn('focusClearance',index?f.refs[index]:'定位','fit',
      JSON.stringify([id,...ids.filter(other=>other!==id)]),'blue','定位 '+(f.refs?.[index]||f.refdes))).join('')
  ]);
  body.innerHTML=`<form id="clearance-controls" class="row wrap">
    <div class="row wrap">${Object.entries(stats).map(([k,label])=>
      `<span class="stat">${label} <b>${display(data.summary[k])}</b></span>`).join('')}</div>
    <label class="row">孔安全间隙 mm<input name="hole_keepout_mm" required min="0" step="any" type="number" value="${esc(data.hole_keepout_mm)}">
      </label><button class="primary" type="submit">重算</button>
    </form>
    <small class="clearance-note">基于包络的机械预检 · 已发布图层与已保存摆放 · 近似件未经厂家精度校验</small>
    ${rows.length?table(['级别','类型','位号','实测值 / mm','涉及近似件','操作'],rows):
      `<div class="empty">${data.summary.evaluated_instances?'当前阈值下未发现包络冲突':'无可评估的可见模型包络'}</div>`}`;
  const form=$('#clearance-controls',body);
  form.onsubmit=async e=>{
    e.preventDefault();
    const field=form.elements.hole_keepout_mm;
    if(!form.reportValidity()||form.hasAttribute('aria-busy')) return;
    const query=new URLSearchParams({hole_keepout_mm:field.value});
    form.setAttribute('aria-busy','true');
    field.disabled=true;
    try {
      const result=await api(project('/clearance?'+query));
      if(s.scene!==scene||!form.isConnected) return;
      scene.clearance=result;
      emit('clearance',result);
      clearancePanel(body);
      toast('已重算 · 当前视图预检告警 '+result.summary.warnings);
    } catch(err) {fail(err);}
    finally {field.disabled=false; form.removeAttribute('aria-busy');}
  };
}
async function reports(root) {
  const row=s.detail.reports.find(r=>r.name===report);
  if(!row&&report!=='clearance') report='';
  root.innerHTML=`<div class="row tools">${segments('report',{'':'校验检查项',clearance:'干涉与间隙',...Object.fromEntries(s.detail.reports.map(r=>[r.name,r.label]))},report)}
    ${report==='clearance'?'':row?`<a class="end" download href="${esc(row.url)}">下载 Markdown</a>`:
    `<select id="check-filter" class="end">${options({'':'全部结果',fail:'失败',warn:'警告',not_evaluated:'未评估',pass:'通过'},checkFilter)}</select>`}</div>
    <div class="scroll grow" id="report-body"></div>`;
  const body=$('#report-body');
  if(report==='clearance') return clearancePanel(body);
  if(row) {
    body.classList.add('markdown');
    body.innerHTML=renderMarkdown(await api(row.url));
    return;
  }
  $('#check-filter').onchange=e=>{checkFilter=e.target.value;draw();};
  function draw() {
    const checks=s.detail.validation.checks.filter(c=>!checkFilter||c.status===checkFilter);
    body.innerHTML=table(['结果','检查项','预期','实际','误差','容差','单位','测量来源','说明'],checks.map(c=>
      [badge(c.status),...[c.name,c.expected,c.actual,c.error,c.tolerance,c.unit,c.measured_from,c.note].map(display)]));
  }
  draw();
}
async function models(root) {
  root.innerHTML='<div class="scroll grow"></div>';
  const box=root.firstElementChild;
  const data=s.cache||await api('/api/models/cache');
  if(!box.isConnected) return;
  s.cache=data;
  box.insertAdjacentHTML('beforebegin',`<div class="row tools">${segments('library',{models:'全部缓存 '+data.models.length,
    custom_models:'自定义模型 '+data.custom_models.length,families:'参数化族 v'+(data.families[0]?.version||'—')},library)}
    ${btn('cacheRefresh','','rebuild','','end','刷新缓存')+btn('parametric','新建参数化件','cube','library','write')+btn('bindGlobal','导入 STEP','new','','write')+btn('purge','清理未引用缓存','trash','','write')}</div>`);
  if(library==='families') {
    box.innerHTML=table(['参数化族','版本','封装匹配规则','规则参数'],data.families.map(({family,version,footprint_regex,...rest})=>
      [display(family),display(version),display(footprint_regex),display(rest)]));
  } else {
    box.innerHTML=table(['模型','状态','包络 / mm','体数','操作','来源','模型键'],data[library].map(m=>[
      display(m.label||m.family),badge(m.status),size(m.bbox_mm?.min,m.bbox_mm?.max),display(m.body_count),
      (m.source_kind==='manufacturer_step'?btn('verify','校验','shield',m.model_key,'write'):'')+
      (m.workspace_bound?btn('unbindGlobal','解绑','',m.model_key,'write'):'')+btn('cacheDelete','','trash',m.model_key,'write','删除缓存'),
      display(m.source),display(m.model_key)]));
  }
}
function history() {
  const box=$('#jobs');
  if(!box) return;
  const labels={queued:'排队中',running:'运行中',done:'已完成',error:'有失败'};
  const cards=s.batches.map(b=>`<section title="${esc(b.created_at)}">
    <div class="row"><b>${esc('批次 '+b.batch_id.slice(0,8))}</b>
    <span class="end ${b.failed?'missing':'blue'}">${esc(labels[b.status]||b.status)} · ${esc(b.progress)}%</span></div>
    ${bar(b.progress)}<small>${esc('共 '+b.total+' 项　成功 '+b.succeeded+'　失败 '+b.failed)}</small></section>`).join('');
  const offset=$('.batches',box)?.scrollLeft||0;
  box.innerHTML=(cards?`<div class="batches scroll">${cards}</div>`:'')+table(['任务','项目','状态','阶段','进度','消息','创建时间'],s.jobs.map(j=>
    [display(jobName(j)),j.status==='done'?btn('project',j.project_id,'folder',j.project_id):display(j.project_id),
      ...[j.status,j.stage,j.progress+'%',j.error||j.message,j.created_at].map(display)]));
  if(cards) $('.batches',box).scrollLeft=offset;
}
export const toolsList={solidcraft:'SolidCraft',lceda_pro:'EasyEDA Pro',lceda_std:'EasyEDA Std',solidworks:'SolidWorks'};
async function diagnostics(root) {
  root.innerHTML=`<div class="row tools">${segments('console',{tools:'环境探测',jobs:'任务历史',logs:'EasyEDA 桥接日志'},consoleTab)}
    ${consoleTab==='tools'?btn('settings','工具路径','settings','','end')+btn('smoke','运行 SolidCraft 契约自检','shield','','write'):
    btn('console','刷新','rebuild',consoleTab,'end')}</div><div class="scroll grow" id="${consoleTab}"></div>`;
  if(consoleTab==='jobs') history();
  // Capture the element before awaiting so a tab change cannot redirect the result.
  else if(consoleTab==='logs') {
    const log=$('#logs');
    log.textContent=(await api('/api/bridge/log')).lines.join('\n')||'暂无日志';
    log.scrollTop=log.scrollHeight;
  }
  else {
    const sc=s.doctor.solidcraft;
    $('#tools').innerHTML=`<div class="probes">${Object.entries(toolsList).map(([k,l])=>{
      const t=s.doctor[k];
      return `<div><b>${l}</b><p>${esc(toolText(t))}</p><small>${display(t?.path)}</small></div>`;
    }).join('')}</div><p class="inset">SolidCraft 契约 · ${display(sc.smoke?.status)}　${esc(sc.error||sc.smoke?.error)}</p>`;
  }
}
async function render() {
  const root=$('#drawer');
  $('#tabs').innerHTML=Object.entries(tabs).map(([k,[l,i]])=>btn('tab',l+(k==='bom'?' '+instances().length:''),i,k,k===s.bottomTab?'active':'')).join('')
    +btn('collapse','','down','bottom','end','展开 / 折叠抽屉');
  if(!s.detail && ['bom','reports'].includes(s.bottomTab)) {
    root.innerHTML='<div class="empty">请先新建或选择项目</div>';return;
  }
  try { await ({bom,reports,library:models,console:diagnostics})[s.bottomTab](root); }
  catch(err) { fail(err); }
}
export function initDrawer() {
  on('project',({changed})=>{if(changed){filter=defaults();report='';}render();});
  on('bottomTab',render);
  on('selectedInstanceId',()=>highlight(true));
  on('jobs',history);
  on('batches',history);
  register({
    clearance:()=>{report='clearance';switchTab('reports');},
    locate:()=>{
      if(!filtered().some(i=>i.instance_id===s.selectedInstanceId)) filter=defaults();
      switchTab('bom');
      highlight(true);
    },
    jobHistory:()=>{consoleTab='jobs';switchTab('console');},
    csv,sort:k=>{filter.dir=filter.sort===k?-filter.dir:1;filter.sort=k;drawRows();},
    filter:v=>{filter.status=v;render();},report:v=>{report=v;render();},library:v=>{library=v;render();},
    cacheRefresh:()=>{s.cache=null;return render();},console:v=>{consoleTab=v;render();if(v==='jobs') emit('refreshQueue');},
    logs:()=>{consoleTab='logs';switchTab('console');},
    async doctor() {
      consoleTab='tools';switchTab('console');
      update({doctor:(await api('/api/doctor')).doctor});
      if(s.bottomTab==='console') await render();
    },
    async smoke() {
      toast('正在运行 SolidCraft 契约自检…');
      const {doctor}=await post('/api/doctor/smoke');
      update({doctor});
      const sc=doctor.solidcraft;
      toast(sc.smoke.status==='passed'?'契约自检通过':sc.error||sc.smoke.error||'自检未通过',sc.smoke.status!=='passed');
      if(s.bottomTab==='console') render();
    }
  });
}
