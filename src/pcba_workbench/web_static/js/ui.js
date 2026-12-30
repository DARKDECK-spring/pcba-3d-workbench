import {state as s} from './state.js';
import {icon} from './icons.js';
export {icon};
export const $ = (q,root=document) => root.querySelector(q);
export const $$ = (q,root=document) => Array.from(root.querySelectorAll(q));
export function esc(value) {
  return String(value ?? '').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
}
export const num = n => Number.isFinite(n) ? String(+Number(n).toFixed(4)) : '—';
export const pct = n => Number.isFinite(n) ? +n.toFixed(2)+'%' : '—';
export const bytes = n => n>1048576 ? (n/1048576).toFixed(2)+' MB' : (n/1024).toFixed(1)+' KB';
export function display(v) {
  if (v == null || v === '') return '—';
  if (typeof v === 'number') return esc(num(v));
  if (Array.isArray(v) && v.length <= 3 && v.every(x => typeof x === 'number')) return esc('(' + v.map(num).join(', ') + ')');
  return esc(typeof v === 'object' ? JSON.stringify(v) : v);
}
export const side = v => ({top:'顶层',bottom:'底层'})[v] || '—';
export const statuses = {verified:'已校验', sourced_unverified:'有来源待校验', approx_unverified:'自动近似 · 未校验', missing:'缺失'};
const checks = {pass:'通过',warn:'警告',fail:'失败',not_evaluated:'未评估',passed:'通过',passed_with_warnings:'有警告',failed:'未通过'};
export function badge(k) {
  const tone=({verified:'verified',sourced_unverified:'sourced',approx_unverified:'approx',missing:'missing',
    pass:'verified',passed:'verified',fail:'missing',failed:'missing',warn:'approx',passed_with_warnings:'approx'})[k];
  return `<span class="badge ${esc(tone)}"><i></i>${esc(statuses[k] || checks[k] || k || '未评估')}</span>`;
}
export function btn(action,label='',symbol='',value='',cls='',title=label,disabledReason='') {
  const reason = disabledReason || (cls.split(' ').includes('write') && !s.interactive ? '只读模式' : '');
  return `<button type="button" class="${esc(cls)}" data-action="${esc(action)}" data-value="${esc(value)}"
    title="${esc(reason||title)}" aria-label="${esc(title)}" ${reason?'disabled':''}>${icon(symbol)}${label?`<span>${esc(label)}</span>`:''}</button>`;
}
export const options = (items,current) => Object.entries(items).map(([v,l])=>
  `<option value="${esc(v)}" ${v===current?'selected':''}>${esc(l)}</option>`).join('');
export const check = (name,label,on,value='1') => `<label class="check"><input type="checkbox" name="${name}" value="${esc(value)}" ${on?'checked':''}>${esc(label)}</label>`;
export const table = (headers,rows) => `<table><thead><tr>${headers.map(h=>`<th>${esc(h)}</th>`).join('')}</tr></thead>
  <tbody>${rows.map(row=>`<tr>${row.map(v=>`<td>${v}</td>`).join('')}</tr>`).join('')}</tbody></table>${rows.length?'':'<div class="empty">暂无记录</div>'}`;
export const search = (id,hint,value='') => `<label class="search">${icon('search')}<input type="search" id="${id}" placeholder="${hint}" value="${esc(value)}"></label>`;
export const bar = n => `<div class="bar"><i style="width:${Math.min(100,Math.max(0,+n||0))}%"></i></div>`;
let toastTimer;
export function toast(message,error=false) {
  const t=$('#toast');
  ($('#modal').open?$('#modal'):document.body).append(t);
  t.textContent=message;
  t.classList.toggle('error',error);
  t.hidden=false;
  clearTimeout(toastTimer);
  toastTimer=setTimeout(()=>t.hidden=true,error?7500:3400);
}
export const fail = err => toast(err.message||String(err),true);
const actions = new Map();
export function register(handlers) {
  for (const [name,handler] of Object.entries(handlers)) actions.set(name,handler);
}
export async function run(action,value,button) {
  try {
    if(button?.disabled) return;
    const result=actions.get(action)?.(value,button);
    if(result instanceof Promise) {
      if(button) button.disabled=true;
      try { await result; } finally { if(button) button.disabled=false; }
    }
  } catch(err) { fail(err); }
}
document.addEventListener('click',e=>{
  const button=e.target.closest('[data-action]');
  if(button) run(button.dataset.action,button.dataset.value,button);
});
