import {state as s, on, selected, selectInstance} from './state.js';
import {api,post,project,desktopBridge,localPath,loadProject,regenerate} from './api.js';
import {$,esc,icon,display,bytes,side,badge,btn,check,options,toast,register,fail,num} from './ui.js';

export function generationFields(data) {
  const extra=data.extra_exports||data.default_exports||[];
  return `<label>特征树<select name="feature_tree_mode">${options({closed_solid:'封闭实体',parametric_tree:'保留参数化特征树'},data.feature_tree_mode)}</select></label>
    <label>导出质量<select name="export_quality">${options({standard:'标准',fine:'精细',finest:'最高'},data.export_quality)}</select></label>
    <div class="row wrap">扩展格式 <div class="row end">${['3mf','obj','glb'].map(k=>check('extra_exports',k.toUpperCase(),extra.includes(k),k)).join('')}</div></div>`;
}
export const generationOptions=f=>({feature_tree_mode:f.get('feature_tree_mode'),export_quality:f.get('export_quality'),extra_exports:f.getAll('extra_exports')});
export const size=(lo,hi)=>lo&&hi?hi.map((v,i)=>num(v-lo[i])).join(' × '):'—';
const props=values=>`<dl>${Object.entries(values).map(([k,v])=>k==='说明'&&v?`<dt>${k}</dt><dd class="prose">${display(v)}</dd>`:`<dt>${k}</dt><dd>${display(v)}</dd>`).join('')}</dl>`;
const section=(title,i,body,extra='')=>`<section><h3>${icon(i)}${title}${extra}</h3><div class="inset">${body}</div></section>`;
function timing(t={}) {
  const stages={parse:'解析输入',resolve_models:'解析模型',board:'生成板体',assembly:'装配导出',glb:'GLB 打包',eval:'几何校验',render:'渲染视图'};
  const total=t.compute_total_wall_seconds;
  let start=0;
  return section('生成耗时','time',Object.entries(stages).map(([k,label])=>{
    const v=t[k+'_seconds'];
    if(!Number.isFinite(v)) return '';
    const fraction=100*v/(total||1);
    const row=`<div class="timing">${label}<span><i style="margin-left:${start}%;width:${fraction}%"></i></span><b>${v.toFixed(2)} s</b></div>`;
    start+=fraction;
    return row;
  }).join(''),`<small class="end">${num(total)} s</small>`);
}
export function fileTools(path) {
  const url='/media/'+encodeURIComponent(s.selectedId)+'/'+path.split('/').map(encodeURIComponent).join('/');
  return `<div class="row end file-tools">${btn('open','','open',path,'','系统打开')+btn('reveal','','folder',path,'','在资源管理器定位')+btn('copy','','copy',path,'','复制路径')}
    <a href="${esc(url)}" title="下载" download>${icon('download')}</a></div>`;
}
export function sldReason() {
  const sw=s.doctor.solidworks;
  if(!sw?.path || sw.status==='not_detected') return '未检测到 SolidWorks';
  if(sw.status==='incompatible') return 'SolidWorks 版本不兼容';
  return s.interactive?'':'只读模式';
}
export const sldButton=()=>btn('exportSld','导出 SolidWorks .SLDASM','export',s.selectedId,'write','导出 SolidWorks .SLDASM',sldReason());
function deliveries(d) {
  const files=d.files.filter(f=>['sc','step','stl','3mf','obj','glb','dossier','sldasm'].includes(f.kind));
  return files.map(f=>`<div class="row file"><b>${esc(f.name)}</b><small>${bytes(f.bytes)}</small>${fileTools(f.path)}</div>`).join('');
}
async function quickExport(id,endpoint) {
  if(!id||id!==s.selectedId) throw Error('请重新选择导出项目');
  const detail=s.detail;
  const result=await post(project(endpoint,id),{});
  const fresh=await api(project('',id));
  if(detail!==s.detail) return;
  Object.assign(detail,{files:fresh.files,downloads:fresh.downloads});
  const target=$('#deliveries');
  if(target) target.innerHTML=deliveries(detail);
  toast('已生成 '+(result.format==='glb'?'pcba.glb':'dossier.html')+' · '+bytes(result.bytes));
}
function board(d) {
  const b=d.design.board;
  return section('板级参数','plane',props({
    '板框 / mm':b.width_mm+' × '+b.height_mm,'板厚 / mm':b.thickness_mm,
    '轮廓':b.corner_radius_mm?'圆角 R'+b.corner_radius_mm:b.outline_kind,'孔数':b.hole_count,
    '顶层 / 底层':d.design.top_instances+' / '+d.design.bottom_instances,
    '修订':d.baseline.revision_id,'临时覆盖':Object.keys(d.manual_overrides).length+' 项'
  }),`<small class="end">${esc(d.design.instances)} 个实例</small>`)
    +section('生成设置','settings',`<form id="generation" class="fields">${generationFields(d)}
      ${btn('applySettings','应用并重新生成','run','','primary write')}</form>`)
    +timing(d.baseline.timings)
    +section('交付物','file',`<div id="deliveries">${deliveries(d)}</div>
      <div class="quick-exports row wrap">
      ${btn('exportGlb','导出 GLB 3D','cube',s.selectedId,'write','从已发布 STL 打包 GLB',
            d.files.some(f=>f.kind==='stl')?'':'缺少已发布 STL')}
      ${btn('exportDossier','生成 HTML 审查册','file',s.selectedId,'write','使用已发布的板级数据、预检和渲染图')}
      </div>${sldButton()}`);
}
function component(i) {
  const m=i.custom_binding, o=i.override, p=i.effective_pose;
  const pinned=s.detail.custom_bindings[i.instance_id];
  const original=props({'实例 ID':i.instance_id,'板面':side(i.side),'MPN':i.manufacturer_part,'LCSC':i.supplier_part,
    '厂家':i.manufacturer,'封装':i.footprint,'参数':i.value,'设计 XY / mm':[num(i.x_mm),num(i.y_mm)].join(' , '),
    '设计旋转':num(i.rotation_deg)+'°','局部包络 / mm':i.is_placeholder_bbox?'无尺寸 · 仅占位':size(i.local_bbox_min,i.local_bbox_max),
    '模型键':i.model_key,'来源':i.source,'说明':i.reason,'已发布实体':i.visible_in_model?'已生成':'未生成'});
  const editor=`<form class="fields" id="override">
    <div class="row triple">${[['dx_mm','ΔX mm'],['dy_mm','ΔY mm'],['drot_deg','ΔRot °']].map(([k,l])=>
      `<label>${l}<input name="${k}" type="number" step="any" value="${esc(o?.[k]??0)}" required></label>`).join('')}</div>
    <label>备注<input name="note" value="${esc(o?.note)}"></label>
    <small>场景 XY · ${num(p.x_mm)}, ${num(p.y_mm)} mm　${num(p.rotation_deg)}°</small>
    <div class="row">${btn('saveOverride','保存临时覆盖','','','write')+btn('clearOverride','清除此项','','','write')}</div>
    ${btn('applyOverride','应用到 3D 模型','run','','write primary')}
    <small>应用会保存当前编辑并重新生成全部已保存覆盖。清除后需重新生成实体。</small></form>`;
  return section('器件溯源','chip',`<div class="row identity"><strong>${esc(i.refdes)}</strong>${badge(i.status)}</div>${original}`)
    +section('临时摆放','edit',editor,'<small class="end approx">临时 · 重建时丢弃</small>')
    +section(esc('厂家 STEP / 自定义模型'),'cube',`${m?`<div class="row">${pinned?'项目绑定':'全局匹配'} ${badge(m.status)}</div>
      <p>${display(m.error||m.source||m.model_key)}</p>`:''}
      ${btn('parametric','参数化定制外形','cube','',i.status==='missing'?'primary write':'write')}
      <div class="row wrap">${btn('bind',m?'替换绑定':'绑定本地 STEP','link','','write')}
      ${m&&!m.error?btn('verify','尺寸校验','shield',m.model_key,'write'):''}
      ${pinned?btn('unbind','解绑','',pinned,'write'):''}</div>
      <p class="muted">绑定或校验后重新生成，才会更新实体和覆盖率。全局匹配可在模型库解绑。</p>`);
}
function render() {
  const el=$('#right'),i=selected();
  const scroll=$('.scroll',el);
  const y=scroll?.dataset.id===(i?.instance_id||'')?scroll.scrollTop:0;
  el.innerHTML=btn('collapse','属性','settings','right','rail','展开检查器')+
    `<h3>${icon('settings')}属性检查器<span class="end"></span>
    ${i?btn('deselect','返回板级','left'):''}${btn('collapse','','right','right','','折叠检查器')}</h3>
    <div class="scroll grow" data-id="${esc(i?.instance_id)}">${i?component(i):s.detail?board(s.detail):'<div class="empty">未选中项目</div>'}</div>`;
  $('.scroll',el).scrollTop=y;
  const form=$('#override');
  if(form) form.onsubmit=e=>{e.preventDefault();saveOverride().catch(fail);};
}
async function saveOverride(apply=false) {
  const form=$('#override'),i=selected(),id=s.selectedId;
  if(!s.interactive||!form.reportValidity()) return;
  const data=new FormData(form);
  const values={instance_id:i.instance_id,note:data.get('note')};
  for(const key of ['dx_mm','dy_mm','drot_deg']) values[key]=Number(data.get(key));
  const changed=['dx_mm','dy_mm','drot_deg','note'].some(k=>values[k]!== (i.override?.[k]??(k==='note'?'':0)));
  if(changed) await api(project('/overrides',id),'PUT',values);
  if(id===s.selectedId) await loadProject(id);
  if(apply) await submitForProject(id);
  else toast(changed?'临时覆盖已保存 · 实体待重新生成':'没有更改');
}
async function submitForProject(id) {
  // Do not apply a different project's saved overrides if the selection changed.
  if(id!==s.selectedId) throw Error('项目已切换，请返回原项目重新生成');
  await regenerate();
}
export function initInspector() {
  on('project',render);
  on('doctor',()=>{if(!selected()) render();});
  on('selectedInstanceId',render);
  register({
    deselect:()=>selectInstance(null),
    exportGlb:id=>quickExport(id,'/export-glb'),
    exportDossier:id=>quickExport(id,'/export-dossier'),
    open:path=>{
      const url='/media/'+s.selectedId+'/'+path.split('/').map(encodeURIComponent).join('/');
      if(path==='reports/dossier.html'&&!window.pywebview?.api) {
        window.open(url,'_blank','noopener,noreferrer');
        return;
      }
      return desktopBridge.openPath(localPath(path),url);
    },
    reveal:path=>desktopBridge.revealInExplorer(localPath(path)),
    copy:path=>desktopBridge.copyText(localPath(path)),
    applySettings:()=>regenerate(generationOptions(new FormData($('#generation')))),
    saveOverride:()=>saveOverride(),applyOverride:()=>saveOverride(true),
    async rotate() {
      const i=selected(),id=s.selectedId;
      if(!i) return toast('请先选中一个器件');
      await api(project('/overrides',id),'PUT',{
        instance_id:i.instance_id,drot_deg:((i.override?.drot_deg||0)+270)%360-180,
        note:i.override?.note||'临时旋转 +90°'
      });
      if(s.selectedId===id) await loadProject(id);
      toast('已临时旋转 '+i.refdes+' +90°（重建时丢弃）');
    },
    async clearOverride() {
      const id=s.selectedId;
      await api(project('/overrides?instance_id='+encodeURIComponent(selected().instance_id)),'DELETE');
      if(s.selectedId===id) await loadProject(id);
      toast('已清除临时覆盖 · 重新生成后更新实体');
    }
  });
}
