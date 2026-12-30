export function easeCamera(step) {
  const start = performance.now();
  let frame;
  const tick = now => {
    const t = Math.max(0, Math.min(1, (now - start) / 220));
    step(1 - (1 - t) ** 3);
    if (t < 1) frame = requestAnimationFrame(tick);
  };
  frame = requestAnimationFrame(tick);
  return () => cancelAnimationFrame(frame);
}

export class MeshViewer {
  constructor(canvas, onViewChange) {
    this.canvas = canvas;
    this.wrap = canvas.parentElement;
    this.onViewChange = onViewChange || (() => {});
    this.gl = canvas.getContext('webgl', { antialias: true, alpha: true });
    if (!this.gl) throw new Error('WebGL 不可用');
    this.program = null;
    this.buffers = null;
    this.wireBuf = null;
    this.wireCount = 0;
    this.positions = null;
    this.count = 0;
    this.center = [0, 0, 0];
    this.bbox = { min: [-40, -40, -5], max: [40, 40, 15] };
    this.radius = 1;
    this.baseDist = 100;
    this.dist = 200;
    this.yaw = -0.96;
    this.pitch = 0.64;
    this.target = [0, 0, 0];
    this.drag = null;
    this.loaded = false;
    this.disposed = false;
    this.shading = 'shaded'; // 'shaded' | 'xray' | 'wireframe'
    this.ortho = false;
    this.showGrid = true;
    this.thickness = 1.6;
    this.clip = { enabled: false, axis: 'z', value: 0, flip: false };
    this._initGL();
    this._bind();
    this._ro = new ResizeObserver(() => this._resize());
    this._ro.observe(this.wrap);
    this._resize();
  }

  _initGL() {
    const gl = this.gl;
    const vs = `attribute vec3 aPosition; attribute vec3 aNormal; uniform mat4 uMVP;
      varying vec3 vNormal; varying vec3 vPos;
      void main() { vPos = aPosition; vNormal = aNormal; gl_Position = uMVP * vec4(aPosition, 1.0); }`;
    const fs = `precision mediump float;
      varying vec3 vNormal; varying vec3 vPos;
      uniform vec3 uLight; uniform vec3 uViewDir;
      uniform float thickness; uniform float lightTheme;
      uniform float uOpacity; uniform float uWire;
      uniform vec4 uGridColor;
      uniform float uClipEnabled; uniform vec3 uClipNormal; uniform float uClipLimit;
      void main() {
        if (uWire > 1.5) { gl_FragColor = uGridColor; return; }
        if (uClipEnabled > 0.5) {
          float dist = dot(vPos, uClipNormal) - uClipLimit;
          if (dist > 0.0) discard;
          if (abs(dist) < 0.16) {
            gl_FragColor = vec4(0.98, 0.62, 0.14, 1.0);
            return;
          }
        }
        if (uWire > 0.5) {
          vec3 wc = mix(vec3(0.45, 0.72, 0.98), vec3(0.14, 0.36, 0.68), lightTheme);
          gl_FragColor = vec4(wc, 0.78);
          return;
        }
        vec3 n = normalize(vNormal);
        float key = abs(dot(n, normalize(uLight)));
        float rim = pow(1.0 - abs(dot(n, normalize(uViewDir))), 2.2) * 0.20;
        float fill = 0.5 + 0.5 * n.z;
        bool pcb = vPos.z <= 0.002 && vPos.z >= -thickness - 0.002;
        vec3 base = pcb ? vec3(0.06, 0.50, 0.41) : vec3(0.79, 0.84, 0.90);
        if (abs(n.z) > 0.9 && !pcb && abs(vPos.z) > 1.2) base = vec3(0.27, 0.34, 0.44);
        vec3 col = base * (0.40 + 0.58 * key + 0.12 * fill - 0.08 * lightTheme) + vec3(rim * 0.55);
        gl_FragColor = vec4(col, uOpacity);
      }`;
    const compile = (type, src) => {
      const s = gl.createShader(type); gl.shaderSource(s, src); gl.compileShader(s);
      if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(s) || '着色器编译失败');
      return s;
    };
    const p = gl.createProgram();
    gl.attachShader(p, compile(gl.VERTEX_SHADER, vs));
    gl.attachShader(p, compile(gl.FRAGMENT_SHADER, fs));
    gl.linkProgram(p);
    if (!gl.getProgramParameter(p, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(p) || '着色器链接失败');
    this.program = p;
    this.loc = {
      aPosition: gl.getAttribLocation(p, 'aPosition'),
      aNormal: gl.getAttribLocation(p, 'aNormal'),
      thickness: gl.getUniformLocation(p, 'thickness'),
      lightTheme: gl.getUniformLocation(p, 'lightTheme'),
      uMVP: gl.getUniformLocation(p, 'uMVP'),
      uLight: gl.getUniformLocation(p, 'uLight'),
      uViewDir: gl.getUniformLocation(p, 'uViewDir'),
      uOpacity: gl.getUniformLocation(p, 'uOpacity'),
      uWire: gl.getUniformLocation(p, 'uWire'),
      uGridColor: gl.getUniformLocation(p, 'uGridColor'),
      uClipEnabled: gl.getUniformLocation(p, 'uClipEnabled'),
      uClipNormal: gl.getUniformLocation(p, 'uClipNormal'),
      uClipLimit: gl.getUniformLocation(p, 'uClipLimit'),
    };
    gl.enable(gl.DEPTH_TEST);
    gl.disable(gl.CULL_FACE);
    gl.clearColor(0, 0, 0, 0);
  }

  setBoard({width_mm, height_mm, thickness_mm}) {
    this.thickness = thickness_mm;
    const gl = this.gl, z = -thickness_mm;
    // Bound allocations even for malformed board extents.
    const extent = mm => Math.min(10000, Math.max(20, Math.ceil(mm * 0.075) * 10));
    const x = extent(width_mm), y = extent(height_mm);
    const minor = [], major = [];
    for (let v = -Math.max(x, y); v <= Math.max(x, y); v += 5) {
      if (v === 0) continue;
      const group = v % 10 ? minor : major;
      if (Math.abs(v) <= x) group.push(v, -y, z, v, y, z);
      if (Math.abs(v) <= y) group.push(-x, v, z, x, v, z);
    }
    const axes = [-x,0,z, x,0,z, 0,-y,z, 0,y,z];
    this.gridCounts = [minor.length / 3, major.length / 3, 2, 2];
    this.gridBuffer ??= gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, this.gridBuffer);
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(minor.concat(major, axes)), gl.STATIC_DRAW);
  }

  _drawGrid(light) {
    const gl = this.gl, loc = this.loc;
    const palette = light
      ? [[.2,.34,.54,.12], [.2,.34,.54,.24], [.78,.19,.21,.65], [0,.49,.34,.66]]
      : [[.57,.72,.92,.11], [.57,.72,.92,.22], [.98,.36,.36,.64], [.17,.83,.57,.64]];
    gl.bindBuffer(gl.ARRAY_BUFFER, this.gridBuffer);
    gl.enableVertexAttribArray(loc.aPosition);
    gl.vertexAttribPointer(loc.aPosition, 3, gl.FLOAT, false, 0, 0);
    gl.disableVertexAttribArray(loc.aNormal);
    gl.uniform1f(loc.uWire, 2);
    gl.enable(gl.BLEND);
    gl.blendFuncSeparate(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA, gl.ONE, gl.ONE_MINUS_SRC_ALPHA);
    // The board bottom is coplanar. Never write grid depth over its triangles.
    gl.depthMask(false);
    let first = 0;
    this.gridCounts.forEach((count, i) => {
      gl.uniform4fv(loc.uGridColor, palette[i]);
      gl.drawArrays(gl.LINES, first, count);
      first += count;
    });
    gl.depthMask(true);
    gl.disable(gl.BLEND);
  }

  _ensureWireBuffer() {
    if (this.wireBuf || !this.positions || !this.gl) return;
    const src = this.positions;
    const triCount = this.count / 3;
    const maxTris = Math.min(triCount, 80000);
    const step = triCount > maxTris ? Math.ceil(triCount / maxTris) : 1;
    const sampled = Math.ceil(triCount / step);
    const lines = new Float32Array(sampled * 18);
    let out = 0;
    for (let t = 0; t < triCount; t += step) {
      const b = t * 9;
      for (const [a, c] of [[0, 3], [3, 6], [6, 0]]) {
        lines[out++] = src[b + a]; lines[out++] = src[b + a + 1]; lines[out++] = src[b + a + 2];
        lines[out++] = src[b + c]; lines[out++] = src[b + c + 1]; lines[out++] = src[b + c + 2];
      }
    }
    const gl = this.gl;
    this.wireBuf = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, this.wireBuf);
    gl.bufferData(gl.ARRAY_BUFFER, lines.subarray(0, out), gl.STATIC_DRAW);
    this.wireCount = out / 3;
  }

  _bind() {
    const c = this.canvas;
    c.addEventListener('contextmenu', (e) => e.preventDefault());
    c.addEventListener('pointerdown', (e) => {
      if (!this.loaded) return;
      this.cancelMotion?.();
      this.drag = { x: e.clientX, y: e.clientY, button: e.button, shift: e.shiftKey, pointerId: e.pointerId };
      try { c.setPointerCapture(e.pointerId); } catch (_) {}
      e.preventDefault();
    });
    c.addEventListener('pointermove', (e) => {
      if (!this.drag || !this.loaded) return;
      const dx = e.clientX - this.drag.x, dy = e.clientY - this.drag.y;
      this.drag.x = e.clientX; this.drag.y = e.clientY;
      if (this.drag.button === 2 || this.drag.button === 1 || this.drag.shift) this._pan(dx, dy);
      else { this.yaw -= dx * 0.008; this.pitch = Math.max(-1.535, Math.min(1.535, this.pitch + dy * 0.008)); }
      this.onViewChange('custom');
      this.render();
    });
    const end = (e) => { this.drag = null; try { this.canvas.releasePointerCapture(e.pointerId); } catch (_) {} };
    c.addEventListener('pointerup', end);
    c.addEventListener('pointercancel', end);
    c.addEventListener('wheel', (e) => {
      if (!this.loaded) return;
      this.cancelMotion?.();
      e.preventDefault();
      this.dist = Math.max(this.radius * 0.35, Math.min(this.radius * 9, this.dist * Math.exp(e.deltaY * 0.001)));
      this.render();
    }, { passive: false });
    c.addEventListener('dblclick', () => this.setView('iso'));
  }

  _resize() {
    if (this.disposed) return;
    const rect = this.wrap.getBoundingClientRect();
    const dpr = Math.min(2, window.devicePixelRatio || 1);
    const w = Math.max(1, Math.round(rect.width * dpr)), h = Math.max(1, Math.round(rect.height * dpr));
    if (this.canvas.width !== w || this.canvas.height !== h) { this.canvas.width = w; this.canvas.height = h; }
    if (this.gl) this.gl.viewport(0, 0, w, h);
    if (this.loaded) this.render();
  }

  _pan(dx, dy) {
    const cp = Math.cos(this.pitch);
    const eye = [this.target[0] + this.dist * cp * Math.cos(this.yaw), this.target[1] + this.dist * cp * Math.sin(this.yaw), this.target[2] + this.dist * Math.sin(this.pitch)];
    const f = norm([this.target[0] - eye[0], this.target[1] - eye[1], this.target[2] - eye[2]]);
    const r = norm(cross(f, [0, 0, 1]));
    const u = cross(r, f);
    const s = this.dist * 0.0014;
    for (let i = 0; i < 3; i++) this.target[i] += (-r[i] * dx + u[i] * dy) * s;
  }

  _move(name, yaw, pitch, dist, target) {
    this.cancelMotion?.();
    this.onViewChange(name);
    if (!this.loaded) { this.yaw = yaw; this.pitch = pitch; return; }
    const from = { yaw: this.yaw, pitch: this.pitch, dist: this.dist, target: this.target };
    const delta = Math.atan2(Math.sin(yaw - from.yaw), Math.cos(yaw - from.yaw));
    this.cancelMotion = easeCamera(t => {
      this.yaw = from.yaw + delta * t;
      this.pitch = from.pitch + (pitch - from.pitch) * t;
      this.dist = from.dist + (dist - from.dist) * t;
      this.target = target.map((v, i) => from.target[i] + (v - from.target[i]) * t);
      this.render();
    });
  }

  setView(name) {
    const angles = { iso: [-.96,.64], top: [-Math.PI/2,1.568], bottom: [-Math.PI/2,-1.568],
      front: [-Math.PI/2,0], back: [Math.PI/2,0], left: [Math.PI,0], right: [0,0] };
    if (Object.hasOwn(angles,name)) this._move(name, ...angles[name], this.baseDist, this.center);
  }

  focusOn(point, span = 18) {
    if (!this.loaded || !Array.isArray(point)) return;
    const dist = Math.max(this.radius * 0.35, Math.min(this.baseDist, Math.max(span, 10) * 3.4));
    this._move('custom', this.yaw, this.pitch, dist, point);
  }

  setShading(mode) {
    this.shading = mode;
    if (this.loaded) this.render();
  }

  setOrtho(enabled) {
    this.ortho = !!enabled;
    if (this.loaded) this.render();
  }

  setClip(partial) {
    this.clip = { ...this.clip, ...partial };
    if (this.loaded) this.render();
  }

  async load(url) {
    const res = await fetch(url);
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const buf = await res.arrayBuffer();
    if (this.disposed) return;
    const parsed = parseBinarySTL(buf);
    const gl = this.gl;
    const pos = gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER, pos); gl.bufferData(gl.ARRAY_BUFFER, parsed.positions, gl.STATIC_DRAW);
    const nrm = gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER, nrm); gl.bufferData(gl.ARRAY_BUFFER, parsed.normals, gl.STATIC_DRAW);
    this.buffers = { pos, nrm };
    this.positions = parsed.positions;
    this.wireBuf = null;
    this.wireCount = 0;
    this.count = parsed.triangles * 3;
    const c = parsed.center, r = parsed.radius;
    this.center = c; this.target = c.slice();
    this.bbox = parsed.bbox;
    this.radius = Math.max(r, 1);
    const fov = 32 * Math.PI / 180;
    this.baseDist = this.radius / Math.tan(fov / 2) * 0.96;
    this.dist = this.baseDist;
    this.triangles = parsed.triangles;
    this.loaded = true;
    this._resize();
    this.render();
    return { triangles: parsed.triangles, bytes: buf.byteLength, bbox: parsed.bbox };
  }

  render() {
    if (!this.gl || !this.loaded || this.disposed) return;
    const gl = this.gl, w = this.canvas.width, h = this.canvas.height;
    gl.viewport(0, 0, w, h);
    gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
    gl.useProgram(this.program);
    const cp = Math.cos(this.pitch), sp = Math.sin(this.pitch);
    const eye = [this.target[0] + this.dist * cp * Math.cos(this.yaw), this.target[1] + this.dist * cp * Math.sin(this.yaw), this.target[2] + this.dist * sp];
    const up = [0, 0, 1];
    const view = lookAt(eye, this.target, up);
    const aspect = w / Math.max(1, h);
    const near = Math.max(0.1, this.radius * 0.002), far = this.radius * 30 + this.dist;
    const proj = this.ortho
      ? orthoProj(this.dist * Math.tan(16 * Math.PI / 180), aspect, -far, far)
      : perspective(32 * Math.PI / 180, aspect, near, far);
    const mvp = multiply(proj, view);
    const ld = norm([0.42, -0.55, 0.72]);
    const vd = norm([eye[0] - this.target[0], eye[1] - this.target[1], eye[2] - this.target[2]]);
    gl.uniformMatrix4fv(this.loc.uMVP, false, mvp);
    gl.uniform3fv(this.loc.uLight, new Float32Array(ld));
    gl.uniform3fv(this.loc.uViewDir, new Float32Array(vd));
    const light = document.documentElement.dataset.theme === 'light';
    gl.uniform1f(this.loc.lightTheme, light ? 1 : 0);
    gl.uniform1f(this.loc.thickness, this.thickness);

    const sign = this.clip.flip ? -1 : 1;
    const cn = this.clip.axis === 'x' ? [sign, 0, 0] : this.clip.axis === 'y' ? [0, sign, 0] : [0, 0, sign];
    gl.uniform1f(this.loc.uClipEnabled, this.clip.enabled ? 1 : 0);
    gl.uniform3fv(this.loc.uClipNormal, new Float32Array(cn));
    gl.uniform1f(this.loc.uClipLimit, sign * (Number(this.clip.value) || 0));

    if (this.showGrid && this.gridBuffer) this._drawGrid(light);
    if (!this.preview) {
      if (this.shading === 'wireframe') {
        this._ensureWireBuffer();
        gl.enable(gl.BLEND);
        gl.blendFuncSeparate(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA, gl.ONE, gl.ONE_MINUS_SRC_ALPHA);
        gl.depthMask(true);
        gl.uniform1f(this.loc.uWire, 1);
        gl.uniform1f(this.loc.uOpacity, 0.8);
        gl.bindBuffer(gl.ARRAY_BUFFER, this.wireBuf);
        gl.enableVertexAttribArray(this.loc.aPosition);
        gl.vertexAttribPointer(this.loc.aPosition, 3, gl.FLOAT, false, 0, 0);
        gl.disableVertexAttribArray(this.loc.aNormal);
        gl.vertexAttrib3f(this.loc.aNormal, 0, 0, 1);
        gl.drawArrays(gl.LINES, 0, this.wireCount);
        gl.disable(gl.BLEND);
      } else {
        const xray = this.shading === 'xray';
        if (xray) {
          gl.enable(gl.BLEND);
          gl.blendFuncSeparate(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA, gl.ONE, gl.ONE_MINUS_SRC_ALPHA);
          gl.depthMask(false);
        } else {
          gl.disable(gl.BLEND);
          gl.depthMask(true);
        }
        gl.uniform1f(this.loc.uWire, 0);
        gl.uniform1f(this.loc.uOpacity, xray ? 0.34 : 1.0);
        gl.bindBuffer(gl.ARRAY_BUFFER, this.buffers.pos);
        gl.enableVertexAttribArray(this.loc.aPosition);
        gl.vertexAttribPointer(this.loc.aPosition, 3, gl.FLOAT, false, 0, 0);
        gl.bindBuffer(gl.ARRAY_BUFFER, this.buffers.nrm);
        gl.enableVertexAttribArray(this.loc.aNormal);
        gl.vertexAttribPointer(this.loc.aNormal, 3, gl.FLOAT, false, 0, 0);
        gl.drawArrays(gl.TRIANGLES, 0, this.count);
        gl.depthMask(true);
        gl.disable(gl.BLEND);
      }
    }
    this.drawOverlay(mvp, view);
  }

  dispose() {
    this.cancelMotion?.();
    if (this.gridBuffer) this.gl.deleteBuffer(this.gridBuffer);
    this.disposed = true;
    try { this._ro?.disconnect(); } catch (_) {}
    try { const ext = this.gl.getExtension('WEBGL_lose_context'); if (ext) ext.loseContext(); } catch (_) {}
  }
}

function parseBinarySTL(buf) {
  if (buf.byteLength < 84) throw new Error('STL 文件过短');
  const dv = new DataView(buf);
  const n = dv.getUint32(80, true);
  if (!n || 84 + n * 50 > buf.byteLength) throw new Error('无法解析为二进制 STL');
  const positions = new Float32Array(n * 9), normals = new Float32Array(n * 9);
  let o = 84;
  let minx = Infinity, miny = Infinity, minz = Infinity, maxx = -Infinity, maxy = -Infinity, maxz = -Infinity;
  for (let i = 0; i < n; i++) {
    o += 12;
    const base = i * 9;
    for (let j = 0; j < 3; j++) {
      const x = dv.getFloat32(o, true), y = dv.getFloat32(o + 4, true), z = dv.getFloat32(o + 8, true); o += 12;
      positions[base + j * 3] = x; positions[base + j * 3 + 1] = y; positions[base + j * 3 + 2] = z;
      if (x < minx) minx = x; if (x > maxx) maxx = x; if (y < miny) miny = y; if (y > maxy) maxy = y; if (z < minz) minz = z; if (z > maxz) maxz = z;
    }
    o += 2;
    const ux = positions[base + 3] - positions[base], uy = positions[base + 4] - positions[base + 1], uz = positions[base + 5] - positions[base + 2];
    const vx = positions[base + 6] - positions[base], vy = positions[base + 7] - positions[base + 1], vz = positions[base + 8] - positions[base + 2];
    let nx = uy * vz - uz * vy, ny = uz * vx - ux * vz, nz = ux * vy - uy * vx;
    const len = Math.hypot(nx, ny, nz) || 1;
    nx /= len; ny /= len; nz /= len;
    for (let j = 0; j < 3; j++) { normals[base + j * 3] = nx; normals[base + j * 3 + 1] = ny; normals[base + j * 3 + 2] = nz; }
  }
  const center = [(minx + maxx) / 2, (miny + maxy) / 2, (minz + maxz) / 2];
  const radius = Math.hypot(maxx - minx, maxy - miny, maxz - minz) / 2;
  return { positions, normals, triangles: n, center, radius, bbox: { min: [minx, miny, minz], max: [maxx, maxy, maxz] } };
}

function norm(v) { const l = Math.hypot(v[0], v[1], v[2]) || 1; return [v[0] / l, v[1] / l, v[2] / l]; }
function cross(a, b) { return [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]]; }
function lookAt(eye, target, up) {
  const f = norm([target[0] - eye[0], target[1] - eye[1], target[2] - eye[2]]);
  const s = norm(cross(f, up));
  const u = cross(s, f);
  return new Float32Array([
    s[0], u[0], -f[0], 0,
    s[1], u[1], -f[1], 0,
    s[2], u[2], -f[2], 0,
    -(s[0] * eye[0] + s[1] * eye[1] + s[2] * eye[2]),
    -(u[0] * eye[0] + u[1] * eye[1] + u[2] * eye[2]),
    f[0] * eye[0] + f[1] * eye[1] + f[2] * eye[2], 1,
  ]);
}
function perspective(fovy, aspect, near, far) {
  const f = 1 / Math.tan(fovy / 2), nf = 1 / (near - far);
  return new Float32Array([f / aspect, 0, 0, 0, 0, f, 0, 0, 0, 0, (far + near) * nf, -1, 0, 0, 2 * far * near * nf, 0]);
}
function orthoProj(halfH, aspect, near, far) {
  const halfW = halfH * aspect, lr = 1 / (-halfW - halfW), bt = 1 / (-halfH - halfH), nf = 1 / (near - far);
  return new Float32Array([-2 * lr, 0, 0, 0, 0, -2 * bt, 0, 0, 0, 0, 2 * nf, 0, 0, 0, (far + near) * nf, 1]);
}
function multiply(a, b) {
  const out = new Float32Array(16);
  for (let c = 0; c < 4; c++) for (let r = 0; r < 4; r++) out[c * 4 + r] = a[r] * b[c * 4] + a[4 + r] * b[c * 4 + 1] + a[8 + r] * b[c * 4 + 2] + a[12 + r] * b[c * 4 + 3];
  return out;
}
