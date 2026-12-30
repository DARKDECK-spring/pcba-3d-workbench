import {state as s, on, update, selectInstance, selected} from './state.js';
import {api, project, submit} from './api.js';
import {fileTools} from './inspector.js';
import {mount2D, mount3D} from './geometry-view.js';
import {$, btn, esc, display, options, table, check, register, fail, toast} from './ui.js';

const angles = { iso: '等轴测', top: '俯视', bottom: '底视', front: '主视', left: '左视' };
const views = { ...angles, 'three-view': '三视图' };

function renders(root) {
  const images = s.detail.renders;
  const img = images.find(r => r.name === s.image) || images[0];
  s.image = img?.name;
  const items = { ...views, ...Object.fromEntries(images.filter(r => !Object.hasOwn(views, r.name)).map(r => [r.name, r.name === 'section-preview' ? '剖切结果' : r.label])) };
  const tools = Object.entries(items).map(([key, label]) => images.some(r => r.name === key)
    ? btn('image', label, '', key, key === img?.name ? 'active' : '')
    : `<button disabled title="重新生成后查看">${esc(label)}</button>`).join('');
  root.innerHTML = `<div class="column fill">
    <div class="row tools">${tools}</div>
    <div class="picture scroll grow">${img ? `<img alt="${esc(img.label)}" src="${esc(img.url)}">` : '<div class="empty">暂无渲染图</div>'}</div>
    <div class="row tools">${btn('pictureZoom', '', 'minus', '-1', '', '缩小') + btn('pictureZoom', '100%', '', '0', '', '适应窗口') + btn('pictureZoom', '', 'new', '1', '', '放大')}
    ${btn('section', '剖切渲染', 'plane', '', 'write') + (img ? fileTools('renders/' + img.name + '.png') : '')}</div>
    <form class="row tools" id="section" hidden><select name="axis">${options({ x: 'X', y: 'Y', z: 'Z' }, 'z')}</select>
      <input type="number" name="value_mm" value="0" step="any" required> mm
      ${check('flip', '翻转', false)}<select name="view">${options(angles, 'iso')}</select>
      <button class="primary">生成剖切图</button></form></div>`;
  const section = $('#section', root);
  section.onsubmit = async e => {
    e.preventDefault();
    const data = new FormData(section);
    const button = $('button', section);
    button.disabled = true;
    try {
      await submit(project('/section-render'), { axis: data.get('axis'), value_mm: Number(data.get('value_mm')), flip: data.has('flip'), view: data.get('view') });
    } catch (err) { fail(err); }
    finally { button.disabled = false; }
  };
  const picture = $('.picture', root);
  let scale = 1;
  function zoom(dir) {
    scale = dir ? Math.max(0.5, Math.min(8, scale * 1.25 ** dir)) : 1;
    picture.style.setProperty('--zoom', scale * 100 + '%');
    $('[data-action=pictureZoom][data-value="0"] span', root).textContent = Math.round(scale * 100) + '%';
  }
  picture.onwheel = e => { if (e.ctrlKey) { e.preventDefault(); zoom(-Math.sign(e.deltaY)); } };
  return { zoom };
}

const groups = {
  added: '新增', removed: '删除', moved: '移动', rotated: '旋转', side_changed: '换面', part_changed: '换型',
  footprint_changed: '封装变化', board_changed: '板框与厚度', other_field_changes: '其他变更', discarded_overrides: '丢弃覆盖', layer_omissions: '图层忽略'
};

function visualDiffSvg(d) {
  const b = s.scene?.board;
  if (!b) return '';
  const w = b.width_mm || 100, h = b.height_mm || 100;
  const pad = Math.max(w, h) * 0.14;
  const r = Math.max(1.8, Math.min(w, h) * 0.028);
  const fz = Math.max(2.6, Math.min(w, h) * 0.042);
  let marks = '';
  for (const item of (d.added || [])) {
    if (Number.isFinite(item.x_mm) && Number.isFinite(item.y_mm)) {
      marks += `<circle cx="${item.x_mm}" cy="${-item.y_mm}" r="${r}" fill="var(--verified)" fill-opacity="0.35" stroke="var(--verified)" stroke-width="${r * 0.35}"/>
        <text x="${item.x_mm}" y="${-item.y_mm - r * 1.4}" font-size="${fz}" fill="var(--verified)" text-anchor="middle">+${esc(item.refdes || item.instance_id)}</text>`;
    }
  }
  for (const item of (d.removed || [])) {
    if (Number.isFinite(item.x_mm) && Number.isFinite(item.y_mm)) {
      marks += `<circle cx="${item.x_mm}" cy="${-item.y_mm}" r="${r}" fill="var(--missing)" fill-opacity="0.22" stroke="var(--missing)" stroke-dasharray="${r} ${r * 0.6}" stroke-width="${r * 0.35}"/>
        <text x="${item.x_mm}" y="${-item.y_mm - r * 1.4}" font-size="${fz}" fill="var(--missing)" text-anchor="middle">−${esc(item.refdes || item.instance_id)}</text>`;
    }
  }
  for (const item of (d.moved || [])) {
    const a = item.from_mm, bPt = item.to_mm;
    if (Array.isArray(a) && Array.isArray(bPt)) {
      marks += `<line x1="${a[0]}" y1="${-a[1]}" x2="${bPt[0]}" y2="${-bPt[1]}" stroke="var(--approx)" stroke-width="${r * 0.45}"/>
        <circle cx="${a[0]}" cy="${-a[1]}" r="${r * 0.65}" fill="none" stroke="var(--approx)" stroke-dasharray="${r * 0.7}" stroke-width="${r * 0.3}"/>
        <circle cx="${bPt[0]}" cy="${-bPt[1]}" r="${r * 0.85}" fill="var(--approx)"/>
        <text x="${bPt[0]}" y="${-bPt[1] - r * 1.4}" font-size="${fz}" fill="var(--approx)" text-anchor="middle">${esc(item.refdes || item.instance_id)}</text>`;
    }
  }
  for (const item of (d.holes_changed?.moved || [])) {
    const a = item.from_mm, bPt = item.to_mm;
    if (Array.isArray(a) && Array.isArray(bPt)) {
      marks += `<line x1="${a[0]}" y1="${-a[1]}" x2="${bPt[0]}" y2="${-bPt[1]}" stroke="var(--accent)" stroke-width="${r * 0.4}" stroke-dasharray="${r}"/>
        <circle cx="${bPt[0]}" cy="${-bPt[1]}" r="${Math.max(r, (item.diameter_mm || 3) / 2)}" fill="none" stroke="var(--accent)" stroke-width="${r * 0.35}"/>`;
    }
  }
  return `<div class="diff-visual">
    <svg viewBox="${-w / 2 - pad} ${-h / 2 - pad} ${w + pad * 2} ${h + pad * 2}" aria-label="PCB 变更平面示意图">
      <rect x="${-w / 2}" y="${-h / 2}" width="${w}" height="${h}" rx="${b.corner_radius_mm || 0}" fill="#0b846e22" stroke="#269c89" stroke-width="${r * 0.3}"/>
      ${marks || `<text x="0" y="0" font-size="${fz * 1.1}" fill="var(--sub)" text-anchor="middle" dominant-baseline="central">无空间位姿变化</text>`}
    </svg>
    <div class="diff-legend">
      <strong style="color:var(--fg)">PCB 变更平面图</strong>
      <span><i class="dot" style="color:var(--verified)"></i> 新增器件 (${(d.added || []).length})</span>
      <span><i class="dot" style="color:var(--missing)"></i> 删除器件 (${(d.removed || []).length})</span>
      <span><i class="dot" style="color:var(--approx)"></i> 移动 / 旋转 (${(d.moved || []).length} / ${(d.rotated || []).length})</span>
      <span><i class="dot" style="color:var(--accent)"></i> 孔位变化 (${(d.holes_changed?.moved || []).length + (d.holes_changed?.added || []).length + (d.holes_changed?.removed || []).length})</span>
    </div></div>`;
}

function drawDiff(box, d, latest) {
  if (!d) { box.innerHTML = '<div class="empty">暂无重建记录，可选择修订对比设计</div>'; return; }
  const rows = [], totals = [];
  function add(label, items = []) {
    totals.push(`<div class="${items.length ? 'has-change' : 'zero'}">${label}<b>${items.length}</b></div>`);
    for (const { refdes, instance_id, field, ...rest } of items) {
      const before = rest.from_mm ?? rest.from_deg ?? rest.from;
      const after = rest.to_mm ?? rest.to_deg ?? rest.to;
      rows.push([label, display(refdes || instance_id || field), display(before), display(after),
        Object.entries(rest).filter(([k]) => !['from_mm', 'to_mm', 'from_deg', 'to_deg', 'from', 'to'].includes(k))
          .map(([k, v]) => esc(k) + ' ' + display(v)).join(' · ')]);
    }
  }
  for (const [k, l] of Object.entries(groups)) if (latest || !['discarded_overrides', 'layer_omissions'].includes(k)) add(l, d[k]);
  for (const [key, label] of [['holes_changed', '孔'], ['excluded_changes', '排除项']]) {
    for (const [k, v] of Object.entries(d[key] || {})) add(label + (groups[k] || esc(k)), v);
  }
  box.innerHTML = `<p class="inset">${latest ? '最近重建 · 含覆盖与图层记录' : '设计快照对比 · 不含临时覆盖和图层记录'}　<code>${esc(d.old_revision_id)}</code> → <code>${esc(d.new_revision_id)}</code></p>
    <div class="totals">${totals.join('')}</div>${visualDiffSvg(d)}
    <div class="diff-table">${table(['变更', '位号 / 实例', '原值', '新值', '详情 · mm / °'], rows)}</div>`;
}

function history(root) {
  const url = project();
  root.innerHTML = '<div class="column fill"><div class="row tools"></div><div class="scroll grow diff">正在读取修订…</div></div>';
  const tools = $('.tools', root), box = $('.diff', root);
  let sequence = 0;
  async function compare(latest) {
    const serial = ++sequence;
    const query = latest ? '' : '?' + new URLSearchParams({ from: $('#from', tools).value, to: $('#to', tools).value });
    const { diff } = await api(url + '/diff' + query);
    if (serial === sequence) drawDiff(box, diff, latest);
  }
  api(url + '/revisions').then(({ revisions }) => {
    const ids = revisions.map(r => r.revision_id);
    const labels = Object.fromEntries(ids.map(id => [id, id]));
    tools.innerHTML = `<select id="from">${options(labels, ids[1])}</select> → <select id="to">${options(labels, ids[0])}</select>
      ${btn('compare', '对比', 'diff', '', 'primary') + btn('latest', '最近重建')}`;
    return compare(true);
  }).catch(fail);
  return { compare };
}

export function initViewport(Viewer) {
  const root = $('#viewport');
  let handle;
  const mounts = { '3d': el => mount3D(el, Viewer), '2d': mount2D, renders, diff: history };
  const context = () => ({
    scene: s.scene, detail: s.detail, theme: s.theme, layerVisibility: { ...s.layerVisibility },
    selectedInstanceId: s.selectedInstanceId, isolatedInstanceId:s.isolatedInstanceId, showGrid:s.showGrid,
    mode: s.viewportMode, showClearance:s.showClearance, selectInstance
  });
  function mount() {
    handle?.dispose?.();
    handle = null;
    root.replaceChildren();
    if (!s.detail) {
      root.innerHTML = `<div class="empty welcome"><strong>本地工作区</strong><p>${esc('导入 Eagle / Fusion、KiCad、交换包、嘉立创标准版或 EDA 快照')}</p>${btn('new', '新建项目', 'new', '', 'primary write')}</div>`;
      return;
    }
    try { handle = mounts[s.viewportMode](root, context()); }
    catch (e) { root.textContent = e.message; fail(e); }
  }
  on('project', ({ changed }) => { if (changed) s.image = null; mount(); });
  on('viewportMode', mount);
  for (const event of ['layerVisibility', 'theme', 'selectedInstanceId', 'isolatedInstanceId', 'showGrid',
                       'showClearance', 'clearance']) on(event, () => handle?.update?.(context()));
  function geometryMode() {
    if (!['3d','2d'].includes(s.viewportMode)) update({viewportMode:'3d'});
  }
  register({
    angle: name => handle?.setView?.(name),
    focus: () => { geometryMode(); handle?.focusSelected?.(); },
    toggleGrid: () => update({showGrid:!s.showGrid}),
    toggleClearance: () => update({showClearance:!s.showClearance}),
    focusClearance: value => {
      const ids = JSON.parse(value);
      const layerVisibility = {...s.layerVisibility};
      for (const item of s.scene.instances) {
        if (ids.includes(item.instance_id)) for (const key of item.layers) layerVisibility[key] = true;
      }
      s.isolatedInstanceId = null;
      s.showClearance = true;
      update({layerVisibility});
      selectInstance(ids[0]);
      geometryMode();
      handle?.focusSelected?.(ids.length>1);
    },
    exitIsolation: () => update({isolatedInstanceId:null}),
    isolate: () => {
      if (!selected()) return toast('请先选中一个器件');
      geometryMode();
      update({isolatedInstanceId:s.isolatedInstanceId?null:s.selectedInstanceId});
    },
    toggleClip: () => handle?.toggleClip?.(),
    toggleMeasure: () => handle?.toggleMeasure?.(),
    zoomIn: () => handle?.zoom?.(1.25),
    zoomOut: () => handle?.zoom?.(0.8),
    fitPlan: () => handle?.zoom?.(0),
    image: k => { s.image = k; mount(); },
    pictureZoom: v => handle?.zoom?.(Number(v)),
    section: () => { $('#section').hidden = !$('#section').hidden; },
    compare: () => handle?.compare?.(false),
    latest: () => handle?.compare?.(true),
  });
  window.__pcbaViewportHooks = Object.freeze({
    context, selectInstance, setMode: mode => { if (Object.hasOwn(mounts, mode)) update({ viewportMode: mode }); },
    register(mode, factory) {
      if (!['3d', '2d'].includes(mode) || typeof factory !== 'function') throw Error('无效的视口挂载器');
      const previous = mounts[mode];
      mounts[mode] = factory;
      if (mode === s.viewportMode) mount();
      return () => { mounts[mode] = previous; if (mode === s.viewportMode) mount(); };
    }
  });
}
