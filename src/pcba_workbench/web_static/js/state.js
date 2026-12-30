export const layers = {
  board:['板体与孔','plane'], top_components:['顶层器件','chip'], bottom_components:['底层器件','chip'],
  through_hole_leads:['插件伸出引脚','pin'], ports:['接口端口','port'],
  silkscreen:['2D 丝印 · 非实体','layers'], ghosts:['缺失幽灵标记','cube']
};
export const state = {
  projects:[], selectedId:null, detail:null, scene:null, selectedInstanceId:null,
  viewportMode:'3d', bottomTab:'bom', layerVisibility:{}, theme:'dark', showGrid:true, isolatedInstanceId:null,
  showClearance:true, templates:null, batches:[],
  jobs:[], doctor:{}, cache:null, settings:{}, interactive:false, online:false,
  desktop_mode:false, workspace:'', bridge_port:null
};
const bus = new EventTarget();
export const on = (event, handler) => bus.addEventListener(event, e => handler(e.detail));
export const emit = (event, data) => bus.dispatchEvent(new CustomEvent(event,{detail:data}));
export function update(changes) {
  Object.assign(state,changes);
  for (const key of Object.keys(changes)) emit(key, state[key]);
}
export const instances = () => state.scene?.instances || [];
export const selected = () => instances().find(i => i.instance_id === state.selectedInstanceId);
export const visible = i => i.layers.every(k => state.layerVisibility[k]) &&
  (i.status !== 'missing' || state.layerVisibility.ghosts);
export const changedLayers = () => Object.keys(state.detail?.layer_selection || {})
  .filter(k => state.layerVisibility[k] !== state.detail.layer_selection[k]);
export function selectInstance(id) {
  if (id != null) emit('openDock','right');
  if (id !== state.isolatedInstanceId) state.isolatedInstanceId = null;
  update({selectedInstanceId:id});
}
export function switchTab(bottomTab) {
  emit('openDock','bottom');
  update({bottomTab});
}
