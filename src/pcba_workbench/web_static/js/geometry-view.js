import {state as s, instances, visible, selectInstance, changedLayers, selected} from './state.js';
import {api, project, loadProject} from './api.js';
import {coordinates, componentContext} from './panels.js';
import {easeCamera} from './stl.js';
import {$, $$, btn, esc, num, toast, fail, statuses} from './ui.js';

function transformPoints(localPts, m) {
  return localPts.map(([a, b, h]) => [0, 4, 8].map(k => m[k] * a + m[k + 1] * b + m[k + 2] * h + m[k + 3]));
}
function corners(i, matrix) {
  const [x, y, z] = i.local_bbox_min, [X, Y, Z] = i.local_bbox_max;
  const m = matrix || i.effective_pose.matrix_3x4;
  return transformPoints([z, Z].flatMap(h => [[x, y, h], [X, y, h], [X, Y, h], [x, Y, h]]), m);
}
function designMatrix(i, thickness) {
  const r = (Number(i.rotation_deg) || 0) * Math.PI / 180;
  const c = Math.cos(r), si = Math.sin(r);
  if (i.side === 'bottom') return [c, -si, 0, i.x_mm, -si, -c, 0, i.y_mm, 0, 0, -1, -thickness];
  return [c, -si, 0, i.x_mm, si, c, 0, i.y_mm, 0, 0, 1, 0];
}
function center3D(i) {
  const pts = corners(i);
  return [0, 1, 2].map(k => pts.reduce((acc, p) => acc + p[k], 0) / pts.length);
}
const colors = { verified: '--verified', approx_unverified: '--approx', sourced_unverified: '--sourced', missing: '--missing' };

export function envelopeMode() {
  return !s.isolatedInstanceId && changedLayers().some(k => k !== 'silkscreen');
}

function updateIsolation(root) {
  const slot = $('.isolation', root);
  const id = s.isolatedInstanceId || '';
  if (slot.dataset.id === id) return;
  slot.dataset.id = id;
  slot.hidden = !id;
  slot.innerHTML = id ? btn('exitIsolation', '退出孤立 · ' + selected()?.refdes, 'close') : '';
}

/* ------------------------------------------------------ Interactive 3D ViewCube */
const CUBE_FACES = [
  { id: 'top', label: '顶', n: [0, 0, 1], pts: [[-1, -1, 1], [1, -1, 1], [1, 1, 1], [-1, 1, 1]] },
  { id: 'bottom', label: '底', n: [0, 0, -1], pts: [[-1, 1, -1], [1, 1, -1], [1, -1, -1], [-1, -1, -1]] },
  { id: 'front', label: '前', n: [0, -1, 0], pts: [[-1, -1, -1], [1, -1, -1], [1, -1, 1], [-1, -1, 1]] },
  { id: 'back', label: '后', n: [0, 1, 0], pts: [[1, 1, -1], [-1, 1, -1], [-1, 1, 1], [1, 1, 1]] },
  { id: 'right', label: '右', n: [1, 0, 0], pts: [[1, -1, -1], [1, 1, -1], [1, 1, 1], [1, -1, 1]] },
  { id: 'left', label: '左', n: [-1, 0, 0], pts: [[-1, 1, -1], [-1, -1, -1], [-1, -1, 1], [-1, 1, 1]] },
];

function drawViewCube(canvas, view, hoverId) {
  if (!canvas) return;
  const dpr = Math.min(2, window.devicePixelRatio || 1);
  const size = 76;
  if (canvas.width !== size * dpr) { canvas.width = size * dpr; canvas.height = size * dpr; }
  const ctx = canvas.getContext('2d');
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, size, size);
  const styles = getComputedStyle(canvas);
  const panel = styles.getPropertyValue('--panel').trim() || '#1a212c';
  const line = styles.getPropertyValue('--line').trim() || '#283344';
  const fg = styles.getPropertyValue('--fg').trim() || '#e6edf3';
  const accent = styles.getPropertyValue('--blue').trim() || '#3b82f6';
  const rot = ([x, y, z]) => [
    view[0] * x + view[4] * y + view[8] * z,
    view[1] * x + view[5] * y + view[9] * z,
    view[2] * x + view[6] * y + view[10] * z,
  ];
  const half = 22, cx = size / 2, cy = size / 2;
  const faces = CUBE_FACES.map(f => {
    const rn = rot(f.n);
    const poly = f.pts.map(p => {
      const rp = rot(p);
      return [cx + rp[0] * half, cy - rp[1] * half, rp[2]];
    });
    return { ...f, depth: rn[2], poly };
  }).filter(f => f.depth > -0.05).sort((a, b) => a.depth - b.depth);
  canvas._cubeFaces = faces;
  ctx.font = '600 11px "Segoe UI","Microsoft YaHei UI"';
  ctx.textAlign = 'center';
  ctx.textBaseline = 'middle';
  for (const f of faces) {
    ctx.beginPath();
    f.poly.forEach(([px, py], idx) => (idx ? ctx.lineTo(px, py) : ctx.moveTo(px, py)));
    ctx.closePath();
    ctx.fillStyle = hoverId === f.id ? accent : panel;
    ctx.globalAlpha = hoverId === f.id ? 0.92 : (0.72 + f.depth * 0.25);
    ctx.fill();
    ctx.globalAlpha = 1;
    ctx.strokeStyle = hoverId === f.id ? '#fff' : line;
    ctx.lineWidth = 1.2;
    ctx.stroke();
    const mx = f.poly.reduce((a, p) => a + p[0], 0) / 4;
    const my = f.poly.reduce((a, p) => a + p[1], 0) / 4;
    ctx.fillStyle = hoverId === f.id ? '#fff' : fg;
    ctx.fillText(f.label, mx, my);
  }
}

function pointInPoly(px, py, poly) {
  let inside = false;
  for (let i = 0, j = poly.length - 1; i < poly.length; j = i++) {
    const [xi, yi] = poly[i], [xj, yj] = poly[j];
    if (((yi > py) !== (yj > py)) && (px < (xj - xi) * (py - yi) / ((yj - yi) || 1e-9) + xi)) inside = !inside;
  }
  return inside;
}

function clearanceButton() {
  return `<button type="button" data-action="toggleClearance" title="基于包络的机械预检 · 切换干涉高亮 (C)">
    干涉<b class="clearance-count" hidden></b></button>`;
}

function syncClearance(root) {
  const toggle = $('[data-action=toggleClearance]',root);
  const count = s.scene.clearance?.summary.warnings || 0;
  toggle.classList.toggle('active',s.showClearance);
  toggle.setAttribute('aria-pressed',String(s.showClearance));
  const badge = $('.clearance-count',toggle);
  badge.hidden = !count;
  badge.textContent = String(count);
}

// Both renderers consume the same world-space findings. Never infer collisions from pixels.
function* clearanceMarks(items, plan=false) {
  if (!s.showClearance || !s.scene.clearance?.findings.length) return;
  const byId = new Map(items.map(i=>[i.instance_id,i]));
  const holes = new Set();
  for (const f of s.scene.clearance.findings) {
    const ids = f.instance_ids || [f.instance_id];
    if ((!plan && f.severity !== 'warn') || !ids.every(id=>byId.has(id))) continue;
    if (s.isolatedInstanceId && !ids.includes(s.isolatedInstanceId)) continue;
    if (f.kind === 'component_overlap') {
      yield {kind:f.kind, ...f.overlap_bbox, label:'干涉 · '+f.refs.join(' / ')};
    } else if (f.kind === 'hole_clearance') {
      const {x_mm:x, y_mm:y, diameter_mm:d} = f.hole;
      const r = d/2 + f.keepout_mm;
      const key = [x,y,r].join(',');
      if (holes.has(key)) continue;
      holes.add(key);
      yield {kind:f.kind, x, y, r};
    } else if (f.kind === 'board_overhang') {
      const pts = corners(byId.get(f.instance_id));
      const bound = fn => [0,1,2].map(k=>fn(...pts.map(p=>p[k])));
      yield {kind:f.kind, info:f.severity==='info', min:bound(Math.min), max:bound(Math.max)};
    }
  }
}

function drawClearance(c, project, path, color, labels) {
  if (!s.showClearance || !s.scene.clearance?.summary.warnings) return;
  c.save();
  c.lineWidth = 2;
  c.setLineDash([6, 3]);
  for (const mark of clearanceMarks(instances().filter(visible))) {
    const line = color('--'+mark.kind);
    c.beginPath();
    c.strokeStyle = line;
    if (mark.kind === 'hole_clearance') {
      path(Array.from({length:64}, (_,j)=>{
        const a = j*Math.PI/32;
        return project([mark.x+mark.r*Math.cos(a), mark.y+mark.r*Math.sin(a), 0]);
      }));
    } else {
      const [x,y,z] = mark.min, [X,Y,Z] = mark.max;
      const points = [z,Z].flatMap(h=>[[x,y,h],[X,y,h],[X,Y,h],[x,Y,h]]).map(project);
      path(points.slice(0,4));
      path(points.slice(4));
      for (let j=0;j<4;j++) {
        c.moveTo(...points[j].slice(0,2));
        c.lineTo(...points[j+4].slice(0,2));
      }
      if (mark.label) {
        c.fillStyle = line;
        c.globalAlpha = .23;
        c.fill();
        c.globalAlpha = 1;
        const [cx] = project([(x+X)/2,(y+Y)/2,(z+Z)/2]);
        labels.push({x:cx, y:Math.min(...points.map(p=>p[1]))-3, text:mark.label, line, selected:true});
      }
    }
    c.stroke();
  }
  c.restore();
}

function planClearance(items) {
  const marks = [];
  for (const m of clearanceMarks(items,true)) {
    if (m.kind === 'hole_clearance') {
      marks.push(`<circle class="hole_clearance" cx="${esc(m.x)}" cy="${-m.y}" r="${esc(m.r)}"/>`);
    } else {
      const [x,y] = m.min, [X,Y] = m.max;
      marks.push(`<rect class="${esc(m.kind)}${m.info?' port-info':''}" x="${esc(x)}" y="${-Y}" width="${X-x}" height="${Y-y}"/>`);
    }
  }
  return marks.length ? `<g class="clearance-marks" aria-label="基于包络的机械预检">${marks.join('')}</g>` : '';
}

/* ----------------------------------------------------------- 3D Overlay Canvas */
export function drawOverlay(viewer, mvp, view) {
  const canvas = viewer.overlay;
  if (!canvas) return;
  const w = canvas.clientWidth, h = canvas.clientHeight;
  if (!w || !h) return;
  if (canvas.width !== viewer.canvas.width) canvas.width = viewer.canvas.width;
  if (canvas.height !== viewer.canvas.height) canvas.height = viewer.canvas.height;
  const c = canvas.getContext('2d');
  c.setTransform(canvas.width / w, 0, 0, canvas.height / h, 0, 0);
  c.clearRect(0, 0, w, h);
  const styles = getComputedStyle(canvas);
  const color = name => styles.getPropertyValue(name).trim();
  const project = ([x, y, z]) => {
    const coord = k => mvp[k] * x + mvp[k + 4] * y + mvp[k + 8] * z + mvp[k + 12];
    const d = coord(3) || 1;
    return [(1 + coord(0) / d) * w / 2, (1 - coord(1) / d) * h / 2, coord(2) / d];
  };
  const path = points => {
    points.forEach(([x, y], j) => (j ? c.lineTo(x, y) : c.moveTo(x, y)));
    c.closePath();
  };
  const b = s.scene.board;
  if (viewer.preview && s.layerVisibility.board) {
    const a = b.width_mm / 2, t = b.height_mm / 2, r = b.corner_radius_mm || 0;
    const circle = (x, y, rad, start = 0, n = 32) => Array.from({ length: n + 1 }, (_, j) => {
      const angle = start + j * Math.PI / 16;
      return project([x + rad * Math.cos(angle), y + rad * Math.sin(angle), 0]);
    });
    c.beginPath();
    path([[a - r, t - r], [-a + r, t - r], [-a + r, -t + r], [a - r, -t + r]].flatMap(([x, y], j) => circle(x, y, r, j * Math.PI / 2, 8)));
    for (const hole of b.holes) path(circle(hole.x_mm, hole.y_mm, hole.diameter_mm / 2));
    c.fillStyle = '#136f65'; c.fill('evenodd');
    c.strokeStyle = '#4ac3ae'; c.stroke();
  }
  const labels = [];
  viewer.picks = [];
  for (const i of instances()) {
    if (s.isolatedInstanceId ? i.instance_id !== s.isolatedInstanceId : !visible(i)) continue;
    const selectedNow = s.selectedInstanceId === i.instance_id, ghost = i.status === 'missing';
    const points = corners(i).map(project);
    const xs = points.map(p => p[0]), ys = points.map(p => p[1]);
    const x = Math.min(...xs), y = Math.min(...ys), right = Math.max(...xs), bottom = Math.max(...ys);
    if (i.visible_in_model || viewer.preview || ghost || selectedNow) viewer.picks.push({ x, y, right, bottom, id: i.instance_id, item:i, depth: Math.min(...points.map(p => p[2])) });
    const line = color(selectedNow ? '--highlight' : colors[i.status] || '--sub');
    if (selectedNow || ghost || viewer.preview || i.override) {
      c.beginPath();
      path(points.slice(0, 4)); path(points.slice(4));
      for (let j = 0; j < 4; j++) { c.moveTo(...points[j].slice(0, 2)); c.lineTo(...points[j + 4].slice(0, 2)); }
      c.lineWidth = selectedNow ? 2 : 1;
      c.strokeStyle = line;
      c.setLineDash(ghost ? [4, 3] : []);
      c.stroke();
      c.globalAlpha = selectedNow ? 0.30 : 0.16;
      c.fillStyle = line; c.fill(); c.globalAlpha = 1;
    }
    if (ghost || selectedNow || s.layerVisibility.silkscreen || i.override) {
      labels.push({ x: (x + right) / 2, y, text: i.refdes + (ghost ? ' · 缺失' : i.override ? ' · 临时' : ''), line, selected: selectedNow });
    }
  }
  drawClearance(c, project, path, color, labels);
  // 3D Measurement line between two picked components
  const mp = viewer._measurePair || [];
  if (mp.length === 2) {
    const a = instances().find(i => i.instance_id === mp[0]);
    const bInst = instances().find(i => i.instance_id === mp[1]);
    if (a && bInst) {
      const ca = center3D(a), cb = center3D(bInst);
      const pa = project(ca), pb = project(cb);
      const hl = color('--highlight') || '#69ddff';
      c.save();
      c.strokeStyle = hl; c.lineWidth = 2; c.setLineDash([5, 3]);
      c.beginPath(); c.moveTo(pa[0], pa[1]); c.lineTo(pb[0], pb[1]); c.stroke();
      c.setLineDash([]);
      for (const p of [pa, pb]) { c.beginPath(); c.arc(p[0], p[1], 4, 0, Math.PI * 2); c.fillStyle = hl; c.fill(); }
      const dx = cb[0] - ca[0], dy = cb[1] - ca[1], dz = cb[2] - ca[2];
      const dist = Math.hypot(dx, dy, dz);
      const mid = [(pa[0] + pb[0]) / 2, (pa[1] + pb[1]) / 2];
      const text = `${a.refdes} ↔ ${bInst.refdes}  D=${num(dist)} mm`;
      c.font = 'bold 11px Consolas,"Microsoft YaHei UI"';
      c.textAlign = 'center';
      const tw = c.measureText(text).width + 12;
      c.fillStyle = color('--panel'); c.fillRect(mid[0] - tw / 2, mid[1] - 20, tw, 18);
      c.strokeStyle = hl; c.lineWidth = 1; c.strokeRect(mid[0] - tw / 2, mid[1] - 20, tw, 18);
      c.fillStyle = hl; c.fillText(text, mid[0], mid[1] - 7);
      c.restore();
    }
  }
  c.font = 'bold 11px "Segoe UI","Microsoft YaHei UI"';
  c.textAlign = 'center'; c.setLineDash([]);
  for (const l of labels.sort((a, b) => a.selected - b.selected)) {
    const width = c.measureText(l.text).width + 10;
    c.fillStyle = color('--bg'); c.fillRect(l.x - width / 2, l.y - 19, width, 16);
    c.fillStyle = l.line; c.fillText(l.text, l.x, l.y - 7);
  }
  for (const [j, label, tint] of [[0, 'X', '#ef6262'], [4, 'Y', '#28b986'], [8, 'Z', '#569aff']]) {
    const x = 43 + view[j] * 25, y = h - 47 - view[j + 1] * 25;
    c.strokeStyle = c.fillStyle = tint; c.lineWidth = 1.6;
    c.beginPath(); c.moveTo(43, h - 47); c.lineTo(x, y); c.stroke();
    c.fillText(label, x + view[j] * 9, y + 4 - view[j + 1] * 9);
  }
  drawViewCube(viewer.viewCube, view, viewer._cubeHover);
  const stat = $('.view-stat', viewer.wrap);
  const shadeTag = { shaded: '实体', xray: '透视', wireframe: '线框' }[viewer.shading] || '';
  if (stat) stat.textContent = viewer.preview
    ? '图层包络预览 · 未应用'
    : `${shadeTag}${viewer.ortho ? ' · 正交' : ''}  /  ${viewer.triangles.toLocaleString()} 三角面`;
}

/* --------------------------------------------------------------- Mount 3D CAD */
export function mount3D(root, Viewer) {
  const available = s.detail.files.some(f => f.kind === 'stl');
  const views = { iso: '等轴测', top: '俯视', front: '主视', left: '左视', bottom: '底视' };
  const shadings = { shaded: '实体', xray: '透视', wireframe: '线框' };
  root.innerHTML = `<div class="stage-grid cad-3d">
    <canvas id="mesh" aria-label="STL 三维模型"></canvas>
    <canvas id="overlay"></canvas>
    <canvas id="viewcube" title="点击立方体面切换视角"></canvas>
    <div class="cad-tools"><div class="floating row">
      ${clearanceButton()}
      ${Object.entries(views).map(([k, l]) => btn('angle', l, k === 'iso' ? 'cube' : '', k)).join('')}
      ${btn('angle', '', 'fit', 'iso', '', '复位视角')}
      <span class="sep"></span>
      ${Object.entries(shadings).map(([k, l]) => `<button type="button" data-shade="${k}" class="${k === 'shaded' ? 'active' : ''}">${l}</button>`).join('')}
      <button type="button" data-ortho="1" title="切换正交 / 透视投影">正交</button>
      ${btn('toggleGrid','网格','grid','','','毫米网格 (G)')}
      <span class="sep"></span>
      <button type="button" data-clip-toggle="1" title="实时截面剖切 (X)">剖切</button>
      <button type="button" data-measure-toggle="1" title="双器件测距 (M)">测距</button>
      <button type="button" data-focus="1" title="聚焦选中器件 (F)">聚焦</button>
    </div>
    <div class="isolation" hidden></div>
    <div class="measure-hud" id="measure-hud" hidden></div></div>
    <div class="pick-tip" hidden></div>
    <div class="floating-sub row" id="clip-bar" hidden>
      <span>实时剖切</span>
      <select id="clip-axis"><option value="z" selected>Z 轴</option><option value="x">X 轴</option><option value="y">Y 轴</option></select>
      <input type="range" id="clip-slider" min="-50" max="50" step="0.2" value="0">
      <code id="clip-val">0.0 mm</code>
      <label class="check"><input type="checkbox" id="clip-flip">翻转</label>
    </div>
    <div class="cad-footer"><small class="view-stat"></small>
    <div class="view-note">基于包络的机械预检 · C 干涉 · G 网格 · I 孤立</div></div>
    <div class="loading">正在读取 STL…</div></div>`;

  const canvas = $('#mesh', root), status = $('.loading', root), cube = $('#viewcube', root);
  const clipBar = $('#clip-bar', root), clipAxis = $('#clip-axis', root), clipSlider = $('#clip-slider', root), clipVal = $('#clip-val', root), clipFlip = $('#clip-flip', root);
  const measureHud = $('#measure-hud', root);
  const tip = $('.pick-tip',root);
  let viewer, measureOn = false, pendingFocus = null, isolated = null, normalShade = 'shaded';

  const updateMeasureHud = () => {
    const pair = viewer?._measurePair || [];
    if (!measureOn) { measureHud.hidden = true; return; }
    measureHud.hidden = false;
    if (pair.length === 0) measureHud.textContent = '测距模式：请点击第 1 个器件';
    else if (pair.length === 1) {
      const a = instances().find(i => i.instance_id === pair[0]);
      measureHud.textContent = `已选 ${a?.refdes || pair[0]} · 请点击第 2 个器件`;
    } else {
      const a = instances().find(i => i.instance_id === pair[0]);
      const b = instances().find(i => i.instance_id === pair[1]);
      if (a && b) {
        const ca = center3D(a), cb = center3D(b);
        const dx = cb[0] - ca[0], dy = cb[1] - ca[1], dz = cb[2] - ca[2];
        measureHud.textContent = `${a.refdes} ↔ ${b.refdes} · D=${num(Math.hypot(dx, dy, dz))} mm (ΔX ${num(dx)}, ΔY ${num(dy)}, ΔZ ${num(dz)})`;
      }
    }
  };

  const syncClipRange = () => {
    if (!viewer?.bbox) return;
    const idx = { x: 0, y: 1, z: 2 }[clipAxis.value] ?? 2;
    const lo = Math.floor((viewer.bbox.min[idx] - 1) * 10) / 10;
    const hi = Math.ceil((viewer.bbox.max[idx] + 1) * 10) / 10;
    clipSlider.min = String(lo);
    clipSlider.max = String(hi);
    const mid = +((lo + hi) / 2).toFixed(1);
    clipSlider.value = String(mid);
    clipVal.textContent = `${mid.toFixed(1)} mm`;
    viewer.setClip({ axis: clipAxis.value, value: mid, flip: clipFlip.checked });
  };

  const toggleClip = () => {
    if (!viewer?.loaded) return;
    const next = clipBar.hidden;
    clipBar.hidden = !next;
    $('[data-clip-toggle]', root).classList.toggle('active', next);
    if (next) { syncClipRange(); viewer.setClip({ enabled: true }); }
    else viewer.setClip({ enabled: false });
  };

  const toggleMeasure = () => {
    if (!measureOn && s.isolatedInstanceId) { toast('退出孤立后可测量两个器件'); return; }
    measureOn = !measureOn;
    $('[data-measure-toggle]', root).classList.toggle('active', measureOn);
    if (viewer) { viewer._measurePair = []; viewer.render(); }
    updateMeasureHud();
  };

  const focusSelected = () => {
    const inst = selected();
    if (!inst) { toast('请先选中一个器件'); return; }
    if (!viewer?.loaded) { pendingFocus = inst.instance_id; return; }
    const c = center3D(inst);
    const lo = inst.local_bbox_min, hi = inst.local_bbox_max;
    const span = Math.hypot(hi[0] - lo[0], hi[1] - lo[1], hi[2] - lo[2]);
    viewer.focusOn(c, span);
  };

  function sync() {
    updateIsolation(root);
    syncClearance(root);
    if (!viewer) return;
    tip.hidden = true;
    viewer.showGrid = s.showGrid;
    const grid = $('[data-action=toggleGrid]',root);
    grid.classList.toggle('active',s.showGrid);
    grid.setAttribute('aria-pressed',String(s.showGrid));
    const entering = isolated !== s.isolatedInstanceId && s.isolatedInstanceId;
    isolated = s.isolatedInstanceId;
    if (entering && measureOn) toggleMeasure();
    viewer.shading = isolated ? 'xray' : normalShade;
    for (const x of $$('[data-shade]', root)) {
      x.disabled = !!isolated && x.dataset.shade !== 'xray';
      x.classList.toggle('active', x.dataset.shade === viewer.shading);
    }
    viewer.render();
    if (entering) focusSelected();
  }
  const error = e => { status.innerHTML = `${esc(e.message)} ${btn('mode', '查看 2D 摆放', 'plane', '2d')}`; };
  try {
    if (!available) throw Error('本修订没有 STL 文件');
    viewer = new Viewer(canvas, name => {
      for (const el of $$('[data-action=angle]', root)) el.classList.toggle('active', el.dataset.value === name);
    });
    viewer.setBoard(s.scene.board);
    viewer.overlay = $('#overlay', root);
    viewer.viewCube = cube;
    viewer._measurePair = [];
    viewer.setView('iso');
    sync();
    viewer.load(s.detail.downloads.stl).then(() => {
      if (viewer.disposed) return;
      status.remove();
      if (pendingFocus && pendingFocus === s.selectedInstanceId) focusSelected();
    }).catch(error);

    let start, moved;
    const pick = e => {
      let hit;
      for (const p of viewer.picks || []) {
        if (e.offsetX >= p.x - 2 && e.offsetX <= p.right + 2 && e.offsetY >= p.y - 2 && e.offsetY <= p.bottom + 2 &&
            (!hit || p.depth < hit.depth)) hit = p;
      }
      return hit;
    };
    canvas.onpointerdown = e => { tip.hidden = true; start = [e.clientX, e.clientY]; moved = false; };
    canvas.onpointerleave = canvas.onwheel = () => { tip.hidden = true; };
    canvas.onpointermove = e => {
      if (viewer.drag || e.buttons) {
        if (start && Math.hypot(start[0]-e.clientX,start[1]-e.clientY)>4) moved=true;
        tip.hidden = true;
        return;
      }
      const item = pick(e)?.item;
      if (!item) { tip.hidden = true; return; }
      const fields = [item.refdes,item.family,statuses[item.status]];
      if (!item.is_placeholder_bbox && item.status !== 'missing') {
        fields.push(item.local_bbox_max.map((n,k)=>num(n-item.local_bbox_min[k])).join('×')+' mm');
      }
      tip.innerHTML = esc(fields.filter(Boolean).join(' · '));
      tip.hidden = false;
      tip.style.left = Math.max(6, Math.min(e.offsetX+14,canvas.clientWidth-tip.offsetWidth-6))+'px';
      tip.style.top = (e.offsetY+tip.offsetHeight+18<canvas.clientHeight ? e.offsetY+14 : e.offsetY-tip.offsetHeight-10)+'px';
    };
    canvas.oncontextmenu = e => {
      e.preventDefault();
      tip.hidden = true;
      if (!moved) componentContext(e,pick(e)?.id);
    };
    canvas.onclick = e => {
      if (!start || moved || Math.hypot(start[0] - e.clientX, start[1] - e.clientY) > 4) return;
      const picked = pick(e)?.id ?? null;
      if (measureOn) {
        if (!picked) return;
        viewer._measurePair = viewer._measurePair.length >= 2 ? [picked] : [...viewer._measurePair, picked];
        updateMeasureHud();
        viewer.render();
        return;
      }
      selectInstance(picked);
    };

    // ViewCube hover & click
    cube.onpointermove = e => {
      const hit = [...(cube._cubeFaces || [])].reverse().find(f => pointInPoly(e.offsetX, e.offsetY, f.poly));
      const next = hit?.id || null;
      if (next !== viewer._cubeHover) { viewer._cubeHover = next; viewer.render(); }
    };
    cube.onpointerleave = () => { if (viewer._cubeHover) { viewer._cubeHover = null; viewer.render(); } };
    cube.onclick = e => {
      const hit = [...(cube._cubeFaces || [])].reverse().find(f => pointInPoly(e.offsetX, e.offsetY, f.poly));
      if (hit) viewer.setView(hit.id);
    };

    // Shading / Ortho / Clip / Measure / Focus controls
    for (const b of $$('[data-shade]', root)) {
      b.onclick = () => {
        if (!isolated) { normalShade = b.dataset.shade; sync(); }
      };
    }
    $('[data-ortho]', root).onclick = e => {
      const on = !viewer.ortho;
      e.currentTarget.classList.toggle('active', on);
      viewer.setOrtho(on);
    };
    $('[data-clip-toggle]', root).onclick = toggleClip;
    $('[data-measure-toggle]', root).onclick = toggleMeasure;
    $('[data-focus]', root).onclick = focusSelected;
    clipAxis.onchange = syncClipRange;
    clipSlider.oninput = () => {
      const v = Number(clipSlider.value);
      clipVal.textContent = `${v.toFixed(1)} mm`;
      viewer.setClip({ value: v });
    };
    clipFlip.onchange = () => viewer.setClip({ flip: clipFlip.checked });
  } catch (err) { syncClearance(root); error(err); }

  return {
    update: sync,
    dispose: () => viewer?.dispose(),
    setView: name => viewer?.setView(name),
    focusSelected,
    toggleClip,
    toggleMeasure,
  };
}

/* ------------------------------------------- Mount 2D CAD Placement & Override */
export function mount2D(root) {
  const b = s.scene.board, w = b.width_mm, h = b.height_mm, thick = b.thickness_mm;
  let zoom = 1, panX = 0, panY = 0, sideFilter = 'all';
  let dragMode = false, measureOn = false, measurePts = [];
  let dragging = null, panning = null, cancelMotion, menuId, isolated;

  root.innerHTML = `<div class="stage-grid">
    <svg id="plan" aria-label="器件包络俯视图"></svg>
    <div class="cad-tools"><div class="row floating">
      ${clearanceButton()}
      ${['all:全部', 'top:顶层', 'bottom:底层'].map(p => { const [k, l] = p.split(':'); return `<button type="button" data-side="${k}" class="${k === 'all' ? 'active' : ''}">${l}</button>`; }).join('')}
      <span class="sep"></span>
      ${btn('zoomOut', '', 'minus', '', '', '缩小')}<span id="zoom-value" style="font:11px var(--mono);padding:0 4px"></span>${btn('zoomIn', '', 'new', '', '', '放大')}${btn('fitPlan', '', 'fit', '', '', '复位')}
      <span class="sep"></span>
      <button type="button" data-drag-override="1" class="write" title="开启后可直接拖动器件微调临时覆盖（重建时丢弃）" ${s.interactive ? '' : 'disabled'}>拖拽临时移动</button>
      ${btn('rotate','+90°','','','write','选中器件临时旋转 +90°')}
      <button type="button" data-2d-measure="1" title="两点测距 (M)">测距</button>
    </div>
    <div class="isolation" hidden></div>
    <div class="measure-hud" id="hud-2d" hidden></div></div>
    <div class="view-note">基于包络的机械预检 · C 干涉 · 虚线为底层 · 琥珀箭头为临时覆盖</div></div>`;

  const svg = $('#plan', root), hud = $('#hud-2d', root);

  const svgPoint = e => {
    const pt = new DOMPoint(e.clientX, e.clientY).matrixTransform(svg.getScreenCTM().inverse());
    return [pt.x, -pt.y];
  };

  function draw() {
    const vw = (w * 1.24) / zoom, vh = (h * 1.24) / zoom;
    $('#zoom-value', root).textContent = Math.round(zoom * 100) + '%';
    svg.setAttribute('viewBox', [panX - vw / 2, panY - vh / 2, vw, vh].join(' '));
    const step = zoom > 2.5 ? 2 : zoom > 1.2 ? 5 : 10;
    const gx0 = Math.floor((panX - vw / 2) / step) * step, gx1 = Math.ceil((panX + vw / 2) / step) * step;
    const gy0 = Math.floor((panY - vh / 2) / step) * step, gy1 = Math.ceil((panY + vh / 2) / step) * step;
    let grid = '';
    for (let x = gx0; x <= gx1; x += step) grid += `<line class="grid-line" x1="${x}" y1="${gy0}" x2="${x}" y2="${gy1}"/>`;
    for (let y = gy0; y <= gy1; y += step) grid += `<line class="grid-line" x1="${gx0}" y1="${y}" x2="${gx1}" y2="${y}"/>`;

    const list = instances().filter(i => i.instance_id===s.isolatedInstanceId || (visible(i) && (sideFilter === 'all' || i.side === sideFilter)))
      .sort((a, bInst) => (a.instance_id === s.selectedInstanceId) - (bInst.instance_id === s.selectedInstanceId));

    let ghosts = '';
    const items = list.map(i => {
      const p = i.effective_pose, active = s.selectedInstanceId === i.instance_id;
      let dx = 0, dy = 0;
      if (dragging && dragging.id === i.instance_id) { dx = dragging.dx; dy = dragging.dy; }
      const pts = corners(i).slice(0, 4).map(([x, y]) => `${x + dx},${-(y + dy)}`).join(' ');
      const dim = s.isolatedInstanceId && !active;
      if (!dim && (i.override || (dragging && dragging.id === i.instance_id))) {
        const origPts = corners(i, designMatrix(i, thick)).slice(0, 4).map(([x, y]) => `${x},${-y}`).join(' ');
        ghosts += `<g class="ghost"><polygon points="${origPts}"/></g>
          <line class="override-vec" x1="${i.x_mm}" y1="${-i.y_mm}" x2="${p.x_mm + dx}" y2="${-(p.y_mm + dy)}"/>`;
      }
      return `<g data-inst="${esc(i.instance_id)}" class="${dim?'dim ':active?'selected ':''}${i.side === 'bottom' ? 'back' : ''}" style="color:var(${colors[i.status] || '--sub'})">
        <title>${esc(i.refdes + ' · ' + i.footprint + (i.override ? ' [临时覆盖]' : ''))}</title>
        <polygon points="${pts}"/>
        ${s.layerVisibility.silkscreen || active || i.status === 'missing' || i.override ? `<text x="${p.x_mm + dx}" y="${-(p.y_mm + dy)}" font-size="${Math.max(1.2, h * 0.024 / Math.sqrt(zoom))}">${esc(i.refdes)}</text>` : ''}</g>`;
    }).join('');

    let ruler = '';
    if (measurePts.length >= 1) {
      const [x0, y0] = measurePts[0];
      ruler += `<circle cx="${x0}" cy="${-y0}" r="${0.8 / zoom}" fill="var(--highlight)"/>`;
      if (measurePts.length === 2) {
        const [x1, y1] = measurePts[1];
        ruler += `<line class="measure-line" x1="${x0}" y1="${-y0}" x2="${x1}" y2="${-y1}"/>
          <circle cx="${x1}" cy="${-y1}" r="${0.8 / zoom}" fill="var(--highlight)"/>`;
      }
    }

    svg.innerHTML = grid +
      (s.layerVisibility.board ? `<rect x="${-w / 2}" y="${-h / 2}" width="${+w}" height="${+h}" rx="${+b.corner_radius_mm || 0}" class="board"/>
        ${b.holes.map(hole => `<circle class="hole" cx="${+hole.x_mm}" cy="${-hole.y_mm}" r="${hole.diameter_mm / 2}"><title>Ø${esc(hole.diameter_mm)} mm (${esc(hole.x_mm)}, ${esc(hole.y_mm)})</title></circle>`).join('')}` : '') +
      `<path class="axis" d="M${-w * 0.55} 0h${w * 1.1}M0 ${-h * 0.55}v${h * 1.1}"/>` +
      ghosts + items + planClearance(dragging ? list.filter(i=>i.instance_id!==dragging.id) : list) + ruler;
  }

  function change(value) { cancelMotion?.(); zoom = Math.min(8, Math.max(0.4, value)); draw(); }
  function resetView() { cancelMotion?.(); zoom = 1; panX = 0; panY = 0; draw(); }
  function focusSelected(showBothSides=false) {
    const i = selected();
    if (!i) return toast('请先选中一个器件');
    cancelMotion?.();
    if (sideFilter !== 'all' && (showBothSides || sideFilter !== i.side)) $('[data-side=all]',root).click();
    const [x,y] = center3D(i), [sx,sy,sz] = [panX,panY,zoom];
    const span = Math.hypot(...i.local_bbox_max.slice(0,2).map((n,k)=>n-i.local_bbox_min[k]));
    const scale = Math.max(1, Math.min(8, Math.min(w,h) / (2 * span)));
    cancelMotion = easeCamera(t => {
      panX = sx + (x-sx)*t; panY = sy + (-y-sy)*t; zoom = sz + (scale-sz)*t; draw();
    });
  }

  svg.onwheel = e => { e.preventDefault(); change(zoom * (e.deltaY < 0 ? 1.16 : 1 / 1.16)); };
  svg.onpointerdown = e => {
    cancelMotion?.();
    menuId = e.button===2 ? e.target.closest('g[data-inst]')?.dataset.inst : null;
    const pt = svgPoint(e);
    if (measureOn && e.button===0) {
      measurePts = measurePts.length >= 2 ? [pt] : [...measurePts, pt];
      hud.hidden = false;
      if (measurePts.length === 1) hud.textContent = `起点 (${num(pt[0])}, ${num(pt[1])}) mm · 点击终点`;
      else {
        const dx = measurePts[1][0] - measurePts[0][0], dy = measurePts[1][1] - measurePts[0][1];
        hud.textContent = `D = ${num(Math.hypot(dx, dy))} mm · ΔX=${num(dx)} · ΔY=${num(dy)} mm`;
      }
      draw();
      return;
    }
    const g = e.target.closest('g[data-inst]');
    if (g && dragMode && s.interactive && e.button === 0) {
      const id = g.dataset.inst;
      selectInstance(id);
      dragging = { id, startPt: pt, dx: 0, dy: 0, pointerId: e.pointerId };
      try { svg.setPointerCapture(e.pointerId); } catch (_) {}
      e.preventDefault();
      return;
    }
    if (!g || e.button === 2 || e.button === 1) {
      panning = { x: e.clientX, y: e.clientY, px: panX, py: panY, moved: false, pointerId: e.pointerId };
      try { svg.setPointerCapture(e.pointerId); } catch (_) {}
    }
  };
  svg.onpointermove = e => {
    const pt = svgPoint(e);
    coordinates(pt[0], pt[1]);
    if (dragging) {
      dragging.dx = +(pt[0] - dragging.startPt[0]).toFixed(2);
      dragging.dy = +(pt[1] - dragging.startPt[1]).toFixed(2);
      const inst = instances().find(i => i.instance_id === dragging.id);
      const baseDx = inst?.override?.dx_mm || 0, baseDy = inst?.override?.dy_mm || 0;
      hud.hidden = false;
      hud.textContent = `临时移动 ${inst?.refdes || ''} · ΔX=${num(baseDx + dragging.dx)} mm  ΔY=${num(baseDy + dragging.dy)} mm`;
      draw();
    } else if (panning) {
      const dx = e.clientX - panning.x, dy = e.clientY - panning.y;
      if (Math.hypot(dx, dy) > 3) { panning.moved = true; menuId = null; }
      const rect = svg.getBoundingClientRect();
      const vw = (w * 1.24) / zoom, vh = (h * 1.24) / zoom;
      panX = panning.px - dx * (vw / Math.max(1, rect.width));
      panY = panning.py - dy * (vh / Math.max(1, rect.height));
      draw();
    }
  };
  const finishPointer = async e => {
    if (dragging) {
      const d = dragging; dragging = null;
      try { svg.releasePointerCapture(e.pointerId); } catch (_) {}
      if (Math.hypot(d.dx, d.dy) >= 0.05) {
        const inst = instances().find(i => i.instance_id === d.id);
        const cur = inst?.override || { dx_mm: 0, dy_mm: 0, drot_deg: 0, note: '' };
        const pid = s.selectedId;
        try {
          await api(project('/overrides', pid), 'PUT', {
            instance_id: d.id,
            dx_mm: +(Number(cur.dx_mm || 0) + d.dx).toFixed(3),
            dy_mm: +(Number(cur.dy_mm || 0) + d.dy).toFixed(3),
            drot_deg: Number(cur.drot_deg || 0),
            note: cur.note || '2D 拖拽临时摆放',
          });
          if (s.selectedId === pid) await loadProject(pid);
          toast(`已保存 ${inst?.refdes} 临时覆盖（重建时丢弃）`);
        } catch (err) { fail(err); draw(); }
      }
      hud.hidden = !measureOn;
    } else if (panning) {
      const moved = panning.moved; panning = null;
      try { svg.releasePointerCapture(e.pointerId); } catch (_) {}
      if (!moved && e.button===0 && !e.target.closest('g[data-inst]')) selectInstance(null);
    }
  };
  svg.onpointerup = finishPointer;
  svg.onpointercancel = finishPointer;
  svg.oncontextmenu = e => {
    e.preventDefault();
    if (menuId !== null) componentContext(e, menuId || e.target.closest('g[data-inst]')?.dataset.inst);
    menuId = undefined;
  };
  svg.onpointerleave = () => coordinates();
  svg.onclick = e => {
    if (measureOn || dragMode) return;
    const g = e.target.closest('g[data-inst]');
    if (g) selectInstance(g.dataset.inst);
  };

  for (const bSide of $$('[data-side]', root)) {
    bSide.onclick = () => {
      sideFilter = bSide.dataset.side;
      for (const x of $$('[data-side]', root)) x.classList.toggle('active', x === bSide);
      draw();
    };
  }
  $('[data-drag-override]', root).onclick = e => {
    dragMode = !dragMode;
    if (dragMode) { measureOn = false; $('[data-2d-measure]', root).classList.remove('active'); }
    e.currentTarget.classList.toggle('active', dragMode);
    hud.hidden = !dragMode;
    if (dragMode) hud.textContent = '拖拽临时移动已开启：直接拖动任意器件微调（重建时自动丢弃）';
  };
  $('[data-2d-measure]', root).onclick = e => {
    measureOn = !measureOn;
    if (measureOn) { dragMode = false; $('[data-drag-override]', root).classList.remove('active'); }
    measurePts = [];
    e.currentTarget.classList.toggle('active', measureOn);
    hud.hidden = !measureOn;
    if (measureOn) hud.textContent = '2D 测距：请在板面点击两点';
    draw();
  };

  function sync() {
    updateIsolation(root);
    syncClearance(root);
    const entering = isolated !== s.isolatedInstanceId && s.isolatedInstanceId;
    isolated = s.isolatedInstanceId;
    draw();
    if (entering) focusSelected();
  }
  sync();
  return {
    update: sync, focusSelected,
    dispose: () => { cancelMotion?.(); coordinates(); },
    zoom: factor => (factor ? change(zoom * factor) : resetView()),
    toggleMeasure: () => $('[data-2d-measure]', root)?.click(),
  };
}
