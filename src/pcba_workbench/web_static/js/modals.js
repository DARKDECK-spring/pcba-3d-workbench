import {state as s, layers, selected, instances} from './state.js';
import {api,post,project,submit,refresh,desktopBridge,loadProject,batchRegenerate} from './api.js';
import {generationFields,generationOptions,sldButton,sldReason} from './inspector.js';
import {toolsList} from './drawer.js';
import {tabs,modes} from './panels.js';
import {$,$$,btn,num,display,esc,options,table,check,search,toast,register,run} from './ui.js';

const dialog=$('#modal'), form=$('#dialog-form');
const current=()=>s.projects.find(p=>p.id===s.selectedId);
const input=(name,label,v='',req=false)=>`<label>${esc(label)}<input name="${esc(name)}" value="${esc(v)}" ${req?'required':''}></label>`;
function pathField(name,label,value='',kind='file',required=true) {
  return `<label>${label}<span class="row path"><input name="${name}" value="${esc(value)}" placeholder="本机路径" ${required?'required':''}>
    ${kind!=='folder'?btn('pick','','file',name,'','选择文件'):''}
    ${kind!=='file'?btn('pickFolder','','folder',name,'','选择文件夹'):''}</span></label>`;
}
function close() {
  if(!form.hasAttribute('aria-busy')) dialog.close();
}
function modal(title,body,ok,handler,cls='') {
  if(dialog.open) dialog.close();
  $('#toast').hidden=true;
  dialog.className=cls;
  dialog.setAttribute('role','dialog');
  dialog.setAttribute('aria-modal','true');
  form.innerHTML=`<h2 class="row">${esc(title)}${btn('close','','close','','end','关闭')}</h2>
    <div class="scroll dialog-body fields">${body}</div><div id="form-error" role="alert"></div>
    ${ok?`<div class="row actions">${btn('close','取消','','','end')}<button type="submit" class="primary">${esc(ok)}</button></div>`:''}`;
  form.onsubmit=async e=>{
    e.preventDefault();
    if(!handler||form.hasAttribute('aria-busy')) return;
    const data=new FormData(form);
    form.setAttribute('aria-busy','true');
    $('#form-error').textContent='';
    try {
      await handler(data);
      dialog.close();
    } catch(err) {
      $('#form-error').textContent=err.message;
    } finally { form.removeAttribute('aria-busy'); }
  };
  dialog.showModal();
  ($('input:not([type=checkbox])',form)||$('select',form)||$('button',form))?.focus();
}
dialog.oncancel=e=>{if(form.hasAttribute('aria-busy')) e.preventDefault();};
dialog.addEventListener('close',()=>document.body.append($('#toast')));
function confirmAction(title,message,handler,ok='确认') {
  modal(title,`<p class="warning-text">${esc(message)}</p>`,ok,handler,'confirm');
}
async function pick(name,folder) {
  const field=form.elements.namedItem(name);
  const path=await (folder?desktopBridge.pickFolder():desktopBridge.pickFile());
  if(path && field.isConnected) { field.value=path;field.dispatchEvent(new Event('input',{bubbles:true})); }
}
function mapping() {
  const result={};
  for(const el of $$('[data-column]',form)) {
    if(el.value) (result[el.dataset.role]??={})[el.dataset.column]=el.value;
  }
  return result;
}
function source(data) {
  const payload={input_path:data.get('input_path').trim(),adapter:data.get('adapter'),column_mapping:mapping()};
  const thickness=data.get('default_thickness_mm');
  if(thickness) {
    if(!(Number(thickness)>0)) throw Error('默认板厚必须大于 0 mm');
    payload.default_thickness_mm=Number(thickness);
  }
  return payload;
}
const mappingNames=['Designator','Footprint','Manufacturer','Manufacturer Part','Supplier Part','Value','Comment','DNP'];
async function preview() {
  if(!form.elements.input_path.reportValidity()||!form.elements.default_thickness_mm.reportValidity()) return;
  $('#form-error').textContent='';
  const payload=source(new FormData(form));
  const out=$('#preview');
  const {preview:p}=await post('/api/projects/preview-input',payload);
  if(!out.isConnected||JSON.stringify(source(new FormData(form)))!==JSON.stringify(payload)) return;
  const b=p.board||p.outline||{};
  const samples=Array.isArray(p.samples)?p.samples:p.samples?.instances||p.sample_instances||[];
  const excluded=p.excluded_instances?.length??p.excluded_count;
  const fields={refdes:'位号',footprint:'封装',side:'板面',x_mm:'X / mm',y_mm:'Y / mm',rotation_deg:'旋转 °'};
  out.innerHTML=`<div class="preview-summary">板框 ${display(b.width_mm)} × ${display(b.height_mm)} mm
    ${b.corner_radius_mm?esc(' · 圆角 R'+b.corner_radius_mm+' mm'):''}　板厚 ${display(p.board_thickness_mm??b.thickness_mm)} mm　
    孔 ${display(p.holes?.length??b.holes?.length)}　器件 ${display(p.instance_count)}
    ${excluded!=null?esc('　排除 '+excluded+' 项'):''}</div>
    ${p.holes?.length?`<details><summary>孔位与孔径 · mm</summary>${table(['X','Y','Ø'],p.holes.map(h=>[h.x_mm,h.y_mm,h.diameter_mm].map(display)))}</details>`:''}
    ${(p.warnings||[]).map(w=>`<p class="approx">${esc(w)}</p>`).join('')}
    ${samples.length?`<h4>${esc('样例实例 · 前 5 行')}</h4><div class="scroll">${table(Object.values(fields),
      samples.slice(0,5).map(row=>Object.keys(fields).map(k=>display(row[k]))))}</div>`:''}
    ${Object.entries(p.headers||{}).filter(([role])=>role!=='instances').map(([role,headers])=>{
      const mapping=p.column_mapping?.[role]||{};
      const keys=role==='instances'?[]:[...mappingNames,...(role==='pnp'?['Mid X','Mid Y','Rotation','Layer']:[])];
      return `<h4>${esc(role.toUpperCase())} · 前 5 行</h4>
        <div class="scroll">${table(headers,(p.samples[role]||[]).slice(0,5).map(row=>headers.map(h=>display(row[h]))))}</div>
        ${keys.length?`<details open><summary>列名映射</summary><div class="mapping">${keys.map(k=>`<label>${k}<select data-role="${esc(role)}" data-column="${k}">
          ${options({'':'自动识别',...Object.fromEntries(headers.map(h=>[h,h]))},payload.column_mapping[role]?.[k]||mapping[k])}</select></label>`).join('')}</div></details>`:''}`;
    }).join('')}`;
}
function wizard(rebuild) {
  const id=s.selectedId, d=rebuild?s.detail:s.settings;
  const overrides=Object.values(d.manual_overrides||{});
  const adapter=rebuild?current()?.source_adapter:'exchange_package';
  const adapters={exchange_package:'交换包 · 文件夹 / ZIP',easyeda_std:'嘉立创标准版 · JSON / 交换包',
    kicad_pcb:'KiCad 原生 PCB · .kicad_pcb',eagle_brd:'Eagle / Fusion PCB · .brd (XML)',snapshot:'EDA 快照 · design.json'};
  modal(rebuild?'原地重建 · '+current().name:'新建项目',`${rebuild?
    `<div class="warning-text">重建将以新版 PCB 替换当前装配。${overrides.length?`将丢弃 ${overrides.length} 项临时覆盖（${esc(overrides.map(o=>o.refdes).join('、'))}），并记录到差异报告。`:'当前没有临时覆盖。'}保留厂家 STEP 绑定。</div>`:input('project_name','项目名（含英文或数字）','',true)}
    <h4>01　设计输入</h4><label>输入类型<select name="adapter">${options(adapters,adapter)}</select></label>
    ${pathField('input_path','输入路径','','both')}
    <label id="thickness">${esc('默认板厚 (mm)')}<input type="number" step="any" min="0" name="default_thickness_mm" placeholder="${esc('留空按文件值，缺省 1.6 mm')}"></label>
    <div id="source-dir">${pathField('source_dir','快照归档目录（可选）','','folder',false)}</div>
    <div class="row">${btn('preview','预览输入','search')}<small>修改映射后可重新预览</small></div>
    <div id="preview"></div><h4>02　生成选项</h4>
    <div class="row wrap">${Object.keys(layers).filter(k=>k!=='ghosts').map(k=>check('layers',layers[k][0],d.layer_selection?.[k]??k!=='silkscreen',k)).join('')}</div>
    ${generationFields(d)}`,rebuild?'确认原地重建':'创建并生成',data=>{
    const payload={...source(data),...generationOptions(data),
      layer_selection:Object.fromEntries($$('[name=layers]',form).map(el=>[el.value,el.checked]))};
    if(!rebuild) payload.project_name=data.get('project_name').trim();
    if(rebuild && id!==s.selectedId) throw Error('活动项目已切换，请重新打开重建向导');
    if(payload.adapter==='snapshot'&&data.get('source_dir').trim()) payload.source_dir=data.get('source_dir').trim();
    return submit(rebuild?project('/rebuild',id):'/api/projects/generate',payload);
  },'wizard');
  const reset=()=>{
    const type=form.elements.adapter.value;
    $('#preview').replaceChildren();
    $('#source-dir').hidden=type!=='snapshot';
    $('#thickness').hidden=form.elements.default_thickness_mm.disabled=!['kicad_pcb','easyeda_std','eagle_brd'].includes(type);
  };
  form.elements.adapter.onchange=reset;
  form.elements.default_thickness_mm.oninput=reset;
  form.elements.input_path.oninput=reset;
  reset();
}
function exportBundle() {
  const id=s.selectedId, kinds=new Set(s.detail.files.map(f=>f.kind));
  modal('导出交付包 · '+current().name,`${pathField('target_dir','目标目录',s.workspace+'/deliveries/'+id+'-'+s.detail.baseline.revision_id,'folder')}
    <small>选择工作台内独立目录。已有同名文件时停止导出。</small><div class="row wrap">
    ${Object.entries({sc:'SolidCraft .sc',step:'STEP',stl:'STL','3mf':'3MF',obj:'OBJ',glb:'GLB (glTF 2.0)',
      dossier:'HTML 工程审查册',renders:'渲染图',reports:'报告 (MD / CSV / JSON)'}).map(([k,label])=>
      check('include',label+(kinds.has(k)?'':' · 未生成'),kinds.has(k),k)).join('')}</div>
    <h4>${esc('独立导出到项目 exports 目录')}</h4>${sldButton()}
    <small>${esc('迁移原生装配时，请同时复制同目录关联零件。')}</small>`,'导出交付包',async f=>{
    const r=await post(project('/export-bundle',id),{target_dir:f.get('target_dir'),include:f.getAll('include')});
    toast(`已导出 ${r.files.length} 项至 ${r.target_dir}`+(r.unavailable.length?' · 未生成 '+r.unavailable.join(', '):''));
  });
}
function exportSld(id) {
  if(sldReason()) throw Error(sldReason());
  if(!id||id!==s.selectedId) throw Error('活动项目已切换，请重新选择导出项目');
  confirmAction('导出 SolidWorks .SLDASM · '+current().name,
    '将通过本机 SolidWorks COM 导入当前 STEP，需有效授权。保留已有窗口并尝试恢复活动文档，导入期间可能短暂切换焦点。',
    async ()=>{
      await submit(project('/export-sld',id),{});
      run('jobHistory');
    },'确认导出');
}
function batch() {
  if(!s.projects.length) return toast('工作区暂无可重新生成的项目');
  modal('批量重新生成',`<div class="row">${btn('allProjects','全选')+btn('invertProjects','反选')}
    <small class="end" id="batch-count"></small></div>
    <div class="batch-projects scroll">${s.projects.map(p=>`<label class="row">
      <input type="checkbox" name="project_ids" value="${esc(p.id)}" ${s.selectedId===p.id?'checked':''}>
      <span class="cut" title="${esc(p.name)}">${esc(p.name)}</span><small class="end cut">${esc(p.id)}</small></label>`).join('')}</div>
    <h4>${esc('统一生成设置')}</h4>${generationFields(s.settings)}
    <small>${esc('按列表顺序更新各项目交付物，沿用当前设计和已保存的临时覆盖。失败后继续下一项。')}</small>`,
    '加入队列',async data=>{
      const ids=data.getAll('project_ids');
      if(!ids.length) throw Error('请至少选择一个项目');
      await batchRegenerate(ids,generationOptions(data));
      run('jobHistory');
    });
  const boxes=$$('[name=project_ids]',form);
  const count=()=>$('#batch-count').textContent='已选 '+boxes.filter(b=>b.checked).length+' / '+boxes.length;
  $('.batch-projects',form).onchange=count;
  for(const name of ['allProjects','invertProjects']) {
    $('[data-action='+name+']',form).onclick=()=>{
      for(const box of boxes) box.checked=name==='allProjects'||!box.checked;
      count();
    };
  }
  count();
}
const templateNames={
  box:'矩形壳体',cylinder:'圆柱体',board_module:'带排针子板模块',
  connector_port:'带插口连接器',switch_actuator:'带拨柄开关'
};
const parameterNames={
  length_mm:'主体长度',width_mm:'主体宽度',height_mm:'主体高度',diameter_mm:'直径',standoff_z_mm:'底部间距',
  board_thickness_mm:'板厚',top_component_height_mm:'板上器件高',header_rows:'排针行数',pins_per_row:'每行针数',
  pitch_mm:'针距',row_spacing_mm:'排距',pin_length_below_mm:'针脚下伸',port_direction:'端口方向',
  collar_length_mm:'插口外伸',pin_count:'针数',housing_height_mm:'壳体高度',
  actuator_length_mm:'拨柄长度',actuator_width_mm:'拨柄宽度',actuator_height_mm:'拨柄高度'
};
function parameterField(key,rule) {
  const label=(parameterNames[key]||key)+(key.endsWith('_mm')?' / mm':'')+(rule.required?' *':'');
  const attrs=`name="${esc(key)}" data-param ${rule.required?'required':''}`;
  if(rule.choices) return `<label>${esc(label)}<select ${attrs}>${options(
    {'':'请选择',...Object.fromEntries(rule.choices.map(v=>[v,v]))},rule.default)}</select></label>`;
  const auto=key==='row_spacing_mm';
  return `<label>${esc(label)}<input type="number" ${attrs} step="${rule.type==='integer'?'1':'any'}"
    min="${esc(rule.minimum??rule.exclusiveMinimum)}" ${rule.maximum!=null?`max="${esc(rule.maximum)}"`:''}
    value="${esc(auto?'':rule.default)}" placeholder="${esc(auto?'自动 · 板宽 − 5':rule.required?'必填':rule.default)}"></label>`;
}

// Match custom_models._recipe. An empty standoff is not a solid.
function nominal(template,p) {
  if(template==='cylinder') return [p.diameter_mm,p.diameter_mm,p.height_mm];
  let x=p.length_mm,y=p.width_mm,z=p.height_mm;
  if(template==='board_module') z=p.board_thickness_mm+p.top_component_height_mm;
  if(template==='switch_actuator') {
    x=Math.max(x,p.actuator_length_mm);
    y=Math.max(y,p.actuator_width_mm);
    z=p.housing_height_mm+p.actuator_height_mm;
  }
  if(template==='connector_port') {
    if(p.port_direction.endsWith('X')) x+=p.collar_length_mm;
    else y+=p.collar_length_mm;
  }
  const extension=(p.standoff_z_mm||0)+(p.pin_length_below_mm||0);
  if(extension && (p.pin_count||p.header_rows)) {
    if(template==='board_module') {
      const spacing=p.row_spacing_mm??y-5;
      if(p.header_rows===2 && spacing<=0) throw Error('请填写正排距或减少排针行数');
      const pin=Math.min(.64,p.pitch_mm*.6,y*.6,p.header_rows===2?spacing*.6:.64);
      if((p.pins_per_row-1)*p.pitch_mm+pin>x+1e-9 || (p.header_rows-1)*spacing+pin>y+1e-9)
        throw Error('排针超出板边，请核对针数、间距和板尺寸');
    }
    z+=extension;
  }
  return [x,y,z];
}

async function parametric(mode) {
  const item=mode==='library'?null:selected(),id=s.selectedId;
  const binding=item?{project_id:id,instance_id:item.instance_id}:{};
  const identity={manufacturer:'厂家',manufacturer_part:'MPN',supplier_part:'LCSC',footprint:'封装',label:'标签'};
  modal('参数化定制外形 · '+(item?.refdes||'模型库'),`
    <label>${esc('模板')}<select name="template" disabled></select></label>
    <div id="parameters" class="param-fields"></div>
    <output id="envelope">${esc('正在读取模板…')}</output>
    <h4>${esc(item?'绑定当前项目实例 · '+item.refdes:'填写封装将启用工作区匹配，留空仅入库')}</h4>
    <div class="param-fields">${Object.entries(identity).map(([k,l])=>input(k,l,item?.[k])).join('')}</div>
    ${input('source_url','来源链接')+input('source_note','来源说明')}
    ${check('confirm_verified','已核对厂家或实测资料，确认按名义包络校验，合格后标记为已验证',false)}
    <small>${esc('勾选时须提供来源。仅核对封闭 STEP 与名义包络，逐轴误差 ≤ 0.1 mm。')}</small>`,
    item?'生成并绑定':'生成并入库',async data=>{
      if(item && id!==s.selectedId) throw Error('项目已切换，请重新打开向导');
      const fields=Object.fromEntries([...Object.keys(identity),'source_url','source_note'].map(k=>[k,data.get(k).trim()]));
      const confirm_verified=data.has('confirm_verified');
      if(confirm_verified&&!fields.source_url&&!fields.source_note) throw Error('请填写来源链接或来源说明');
      const {params,template}=readParameters();
      const {model}=await post('/api/models/create-parametric',{template,params,...binding,...fields,confirm_verified});
      s.cache=null;
      await refresh();
      if(confirm_verified && model.status!=='verified') throw Error('模型已生成，未通过包络校验');
      toast(item?'已生成并绑定，点击重新生成更新 3D 模型':fields.footprint?'已生成并启用工作区匹配':'已生成并加入模型库');
    },'wizard');
  const selector=form.elements.template,box=$('#parameters'),out=$('#envelope'),ok=$('[type=submit]',form);
  ok.disabled=true;
  try {
    s.templates??=(await api('/api/models/templates')).templates;
  } catch(err) {
    if(out.isConnected) { out.textContent=err.message; out.classList.add('invalid'); }
    return;
  }
  if(!selector.isConnected||!dialog.open) return;
  selector.innerHTML=options(Object.fromEntries(Object.entries(templateNames)
    .filter(([k])=>s.templates[k]).map(([k,l])=>[k,l+' ('+k+')'])),'box');
  selector.disabled=ok.disabled=false;
  function readParameters() {
    const template=selector.value,spec=s.templates[template],params={};
    for(const field of $$('[data-param]',box)) {
      const k=field.name,rule=spec.params[k];
      if(!field.value && !rule.required && !field.validity.badInput) continue;
      if(!field.value || !field.validity.valid || (rule.exclusiveMinimum!=null && Number(field.value)<=rule.exclusiveMinimum))
        throw Error('请填写有效的'+(parameterNames[k]||k));
      params[k]=rule.type==='string'?field.value:Number(field.value);
    }
    const spans=nominal(template,{...spec.defaults,row_spacing_mm:undefined,...params});
    return {template,params,spans};
  }
  function estimate() {
    const spacing=box.querySelector('[name=row_spacing_mm]');
    if(spacing) {
      const width=form.elements.width_mm.valueAsNumber;
      spacing.placeholder=width>5?'自动 · '+num(width-5):'自动 · 板宽 − 5';
      spacing.disabled=Number(form.elements.header_rows.value||2)<2;
      if(spacing.disabled) spacing.value='';
    }
    try {
      out.textContent='预计名义包络　'+readParameters().spans.map(num).join(' × ')+' mm';
      out.classList.remove('invalid');
    } catch(err) {
      out.textContent='预计名义包络　'+err.message;
      out.classList.add('invalid');
    }
  }
  selector.onchange=()=>{
    box.innerHTML=Object.entries(s.templates[selector.value].params).map(([k,v])=>parameterField(k,v)).join('');
    estimate();
  };
  box.oninput=estimate;
  selector.onchange();
}

async function modelChange(op,data,method='POST') {
  const r=await api('/api/models/'+op,method,data);
  s.cache=null;
  await refresh();
  if(op==='verify'&&r.model?.status!=='verified') throw Error('未达到校验条件');
  toast(op==='cache/purge'?`清理 ${r.deleted_count} 项`:method==='DELETE'?'已删除缓存':
    op==='verify'?'厂家包络校验通过 · 重新生成更新项目':'模型绑定已更新 · 重新生成更新项目');
}
function bind(global) {
  const i=global?null:selected(),id=s.selectedId;
  modal(global?'厂家 STEP · 全局匹配':'绑定厂家 STEP · '+i.refdes,
    `<p class="warning-text">请核对安装面、原点和引脚方向。初始状态为有来源待校验。${global?'此规则会影响所有匹配的项目。':''}</p>
    ${pathField('step_path','本地 STEP / STP')+input('manufacturer','厂家',i?.manufacturer)+input('manufacturer_part','MPN',i?.manufacturer_part)+
    input('supplier_part','LCSC',i?.supplier_part)+input('footprint','封装',i?.footprint,global)+input('source_url','来源链接（可选）')}`,
    '绑定 STEP',f=>modelChange('bind-step',{...Object.fromEntries(f),...(global?{}:{project_id:id,instance_id:i.instance_id})}));
}
function verify(key) {
  modal('厂家 STEP · 名义尺寸校验',`<code>${esc(key)}</code><p>输入厂家资料中的名义包络。逐轴允许误差 ≤ 0.1 mm，校验不涵盖端口朝向和安装原点。</p>
    <div class="row triple">${['长 L','宽 W','高 H'].map(label=>`<label>${label} / mm<input required type="number" name="size" min="0" step="any"></label>`).join('')}</div>
    <label class="check"><input type="checkbox" required name="confirm">我已核对厂家名义尺寸，确认校验此库模型</label>`,'执行校验',
    f=>modelChange('verify',{model_key:key,nominal_size_mm:f.getAll('size').map(Number),confirm_verified:f.has('confirm')}));
}
function settings() {
  modal('设置与工具路径',`<p>留空自动探测。SolidCraft 使用 solidcraft-cli 可执行文件。</p>
    ${Object.entries(toolsList).map(([k,l])=>{
      const name=k==='solidcraft'?'solidcraft_cli':k;
      return pathField(name,l,s.settings[name],'file',false);
    }).join('')}<h4>新项目默认设置</h4>${generationFields(s.settings)}`,s.interactive?'保存设置':null,async f=>{
    const {extra_exports,...opts}=generationOptions(f);
    const defaults=s.settings.default_exports.filter(x=>!['3mf','obj','glb'].includes(x));
    f.delete('extra_exports');
    const result=await api('/api/settings','PUT',{...Object.fromEntries(f),...opts,default_exports:[...defaults,...extra_exports]});
    s.settings=result.settings;
    await run('doctor');
  });
}
const keys={'Ctrl+K':'命令面板','Ctrl+R':'原地重建',F2:'重命名项目','1-6':'3D 视角切换（等轴/俯/底/主/左/右）',F:'聚焦选中器件',G:'切换 3D 网格',
  C:'切换干涉高亮 · 基于包络的机械预检',I:'孤立查看 / 退出孤立',M:'切换 3D / 2D 测距',X:'切换 3D 实时剖切',Escape:'关闭弹窗或取消选中','?':'快捷键速查'};
function palette() {
  const list=[['theme','切换明暗主题'],['doctor','环境自检'],['settings','设置与工具路径'],['reset','复位布局'],['refresh','刷新项目'],['help','快捷键速查']];
  if(s.interactive) list.unshift(['new','新建项目'],['parametric','参数化定制外形'],['batch','批量重新生成']);
  if(s.detail) {
    list.push(['folder','打开目录'],['toggleGrid','切换 3D 网格'],['exitIsolation','退出孤立视图'],
      ['exportSld','导出 SolidWorks .SLDASM',s.selectedId]);
    list.push(['clearance','干涉与间隙预检'],['toggleClearance','切换干涉高亮']);
    if(s.interactive) list.push(['rebuild','原地重建'],['regenerate','重新生成'],['rename','重命名项目'],['export','导出交付包'],
      ['exportGlb','导出 GLB 3D',s.selectedId],['exportDossier','生成 HTML 审查册',s.selectedId]);
  }
  for(const [items,action] of [[modes,'mode'],[tabs,'tab']]) {
    for(const [key,[label]] of Object.entries(items)) list.push([action,label,key]);
  }
  for(const p of s.projects) list.push(['project','项目 / '+p.name,p.id]);
  for(const i of instances()) list.push(['instance','器件 / '+i.refdes+'　'+i.footprint,i.instance_id]);
  modal('命令面板',search('query','输入命令、项目名称或位号…')+'<div id="matches" class="scroll"></div>',null,null,'palette');
  const q=$('#query'),out=$('#matches');
  let index=0,results=[];
  function highlight(){
    Array.from(out.children).forEach((el,j)=>el.classList.toggle('active',j===index));
    out.children[index]?.scrollIntoView({block:'nearest'});
  }
  q.oninput=()=>{
    const term=q.value.toLowerCase().replace(/\s/g,'');
    results=list.map(item=>{
      const txt=(item[1]+' '+(item[2]||'')).toLowerCase();
      let at=-1;
      for(const c of term) {at=txt.indexOf(c,at+1);if(at<0) return null;}
      return {item,score:term?at+(txt.includes(term)?0:1000):0};
    }).filter(Boolean).sort((a,b)=>a.score-b.score).slice(0,100);
    index=0;
    out.innerHTML=results.map(({item:[a,l,v]})=>btn(a,l,a==='project'?'folder':a==='instance'?'chip':'console',v,'',l,a==='exportSld'?sldReason():'')).join('')||'<small>未找到匹配项</small>';
    highlight();
  };
  out.onclick=e=>{if(e.target.closest('button')) close();};
  q.onkeydown=e=>{
    if(e.isComposing||!results.length) return;
    if(e.key==='Enter') {e.preventDefault();out.children[index].click();}
    if(['ArrowUp','ArrowDown'].includes(e.key)){
      e.preventDefault();
      index=(index+(e.key==='ArrowDown'?1:-1)+results.length)%results.length;
      highlight();
    }
  };
  q.oninput();
}
function forProject(fn) {
  return async id=>{
    if(id && id!==s.selectedId) await loadProject(id);
    if(s.detail && (!id||id===s.selectedId)) fn(s.selectedId);
  };
}
export function initModals() {
  register({
    close,pick:n=>pick(n,false),pickFolder:n=>pick(n,true),palette,settings,
    parametric,batch,exportSld,
    help:()=>modal('快捷键速查',table(['快捷键','操作'],Object.entries(keys).map(([k,l])=>[`<kbd>${esc(k)}</kbd>`,esc(l)]))+'<p>3D 视口 · 拖动旋转，右键拖动平移，滚轮缩放，双击复位。</p>'),
    new:()=>wizard(false),rebuild:forProject(()=>wizard(true)),preview,export:forProject(exportBundle),
    rename:forProject(id=>modal('重命名项目',input('name','显示名称',current().name,true),'保存',async f=>{
      await post(project('/rename',id),{name:f.get('name')});await refresh(id);
    })),
    delete:forProject(id=>confirmAction('永久删除项目','将永久删除 '+current().name+'（'+id+'）及全部修订和交付物。此操作无法撤销。',async()=>{
      await api(project('',id),'DELETE');await refresh();
    },'永久删除')),
    bind:()=>bind(false),bindGlobal:()=>bind(true),verify,
    unbind:key=>{
      const data={model_key:key,project_id:s.selectedId,instance_id:s.selectedInstanceId};
      confirmAction('解除实例绑定','解除后将重新匹配全局规则或参数化模型。',()=>modelChange('unbind',data));
    },
    unbindGlobal:key=>confirmAction('解除全局匹配','影响所有未固定绑定的匹配实例。',()=>modelChange('unbind',{model_key:key})),
    purge:()=>confirmAction('清理未引用缓存','清理当前与历史基线均未引用的参数化模型。',()=>modelChange('cache/purge')),
    cacheDelete:key=>confirmAction('删除缓存','删除模型 '+key+'？在用或已绑定的模型会受保护。',()=>modelChange('cache/'+encodeURIComponent(key),{},'DELETE'))
  });
}
