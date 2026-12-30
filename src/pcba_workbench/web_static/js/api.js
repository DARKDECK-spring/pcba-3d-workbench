import {state as s, update, emit} from './state.js';
import {toast} from './ui.js';

let token;
export async function api(path,method='GET',data={}) {
  const init={method,mode:'same-origin',redirect:'error'};
  if(method!=='GET') {
    if(!s.interactive || !token) throw Error('只读模式，无法执行写入');
    init.headers={'X-Workbench-Token':token,'Content-Type':'application/json'};
    init.body=JSON.stringify(data);
  }
  const res=await fetch(path,init);
  if(!res.ok) {
    const reason=(await res.json().catch(()=>({}))).error;
    const message=({409:'任务正在写入，请在完成后重试',403:'只读模式或令牌失效，请检查服务',400:'请求参数无效',404:'未找到资源'})[res.status];
    throw Error([message||'HTTP '+res.status,reason].filter(Boolean).join(' · '));
  }
  return res.headers.get('Content-Type')?.includes('json')?res.json():res.text();
}
export const post=(path,data)=>api(path,'POST',data);
export const project=(suffix='',id=s.selectedId)=>'/api/project/'+encodeURIComponent(id)+suffix;
export async function queueSnapshot() {
  const [{jobs},{batches}]=await Promise.all([api('/api/jobs'),api('/api/batches')]);
  return {jobs,batches};
}
export async function bootstrap() {
  const [{token:key,...data},queue]=await Promise.all([api('/api/bootstrap'),queueSnapshot()]);
  token=key;
  Object.assign(s,data,queue,{online:true});
}
let generation=0;
export async function loadProject(id,reset=false) {
  const serial=++generation;
  const [detail,scene]=id?await Promise.all([api(project('',id)),api(project('/scene',id))]):[null,null];
  if(serial!==generation) return;
  const changed=id!==s.selectedId;
  const selection=scene?.instances.find(i=>i.instance_id===s.selectedInstanceId);
  const keep=!changed && !reset && s.detail?.baseline.generated_at===detail?.baseline.generated_at;
  history.replaceState(null,'',location.pathname+location.search+(id?'#project='+encodeURIComponent(id):''));
  Object.assign(s,{selectedId:id,selectedInstanceId:changed?null:selection?.instance_id??null,scene,detail,
    isolatedInstanceId:changed||!selection?null:s.isolatedInstanceId,
    layerVisibility:keep?s.layerVisibility:{...detail?.layer_selection,ghosts:s.layerVisibility.ghosts??true}});
  emit('project',{changed});
}
export async function refresh(preferred,reset=false) {
  const serial=generation;
  const {projects}=await api('/api/projects');
  if(serial!==generation) return;
  update({projects});
  // A completed import may introduce the first project.
  const id=projects.find(p=>p.id===(preferred||s.selectedId))?.id || projects[0]?.id || null;
  await loadProject(id,reset);
}
export async function submit(path,data) {
  const {job}=await post(path,data);
  update({jobs:[job,...s.jobs.filter(j=>j.id!==job.id)]});
  emit('queued',job);
  toast('已加入生成队列');
}
export const regenerate = (options={})=>submit(project('/regenerate'),options);
export async function batchRegenerate(project_ids,options) {
  const {batch}=await post('/api/projects/batch-regenerate',{project_ids,options});
  update({batches:[batch,...s.batches.filter(b=>b.batch_id!==batch.batch_id)]});
  emit('queued',batch);
  toast('已加入批量任务 · '+batch.total+' 个项目');
}
export const localPath = (relative='',id=s.selectedId) => [s.workspace,'projects',id,relative].filter(Boolean)
  .join('/').replaceAll('/',s.workspace.includes('\\')?'\\':'/');
function native() { return window.pywebview?.api; }
function download(url) {
  const a=document.createElement('a');
  a.href=url;
  a.download='';
  a.click();
}
export const desktopBridge={
  pickFolder:()=>native()?native().pick_folder('选择文件夹'):prompt('输入本机文件夹路径'),
  pickFile:()=>native()?native().pick_file('选择文件'):prompt('输入本机文件路径'),
  openPath:(path,url)=>native()?native().open_path(path):url?download(url):desktopBridge.copyText(path),
  revealInExplorer:path=>native()?native().reveal_in_explorer(path):desktopBridge.copyText(path),
  async copyText(text) {
    if(native()) await native().copy_text(text);
    else if(navigator.clipboard) {
      try { await navigator.clipboard.writeText(text); }
      catch { prompt('复制路径',text);return; }
    }
    else { prompt('复制路径',text); return; }
    toast('路径已复制');
  }
};
