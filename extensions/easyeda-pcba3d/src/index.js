/* PCBA 3D Workbench bridge — EasyEDA Pro extension (plain ES2017-compatible bundle).
 *
 * One menu action in the PCB editor:
 *   1. collects the current PCB snapshot read-only using the EasyEDA API,
 *   2. POSTs it (plus the EDA-generated Gerber zip for the PTH drill file) to the local workbench,
 *   3. waits for the generate/rebuild job to finish,
 *   4. saves the generated pcba.step / pcba.sc / pcba.stl locally (Documents/PCBA3D-Workbench or save dialog).
 *
 * Only the local PCBA 3D Workbench HTTP server is contacted (default http://127.0.0.1:8765).
 * The EDA extension "external interaction" permission must be enabled.
 */
var edaEsbuildExportName = (() => {
  'use strict';

  // localhost is the documented example host for sys_ClientUrl; 127.0.0.1 is the fallback.
  const WORKBENCH_BASES = ['http://localhost:8765', 'http://127.0.0.1:8765'];
  let WORKBENCH = WORKBENCH_BASES[0];
  const IMPORT_SCHEMA = 'pcba-workbench/easyeda-import/1';
  const EXT_VERSION = '0.1.1';

  function sleep(ms) { return new Promise((resolve) => setTimeout(resolve, ms)); }

  function toast(message) {
    try { eda.sys_Message.showToastMessage(message); }
    catch (e) { try { eda.sys_ToastMessage.showMessage(message); } catch (_) { /* ignore */ } }
  }

  async function info(message, title) {
    try { await eda.sys_Dialog.showInformationMessage(message, title || 'PCBA 3D Workbench'); }
    catch (e) { toast(message); }
  }

  async function http(path, options) {
    options = options || {};
    const url = /^https?:/i.test(path) ? path : WORKBENCH + path;
    const method = (options.method || 'GET').toUpperCase();
    const body = (method === 'GET' || method === 'HEAD') ? undefined : options.body;
    if (eda.sys_ClientUrl && typeof eda.sys_ClientUrl.request === 'function') {
      // Deliberately do NOT add a Content-Type header: a string body is sent as text/plain,
      // which keeps the cross-origin POST a CORS "simple request" (no OPTIONS preflight).
      // The workbench parses the body as JSON regardless of Content-Type.
      return await eda.sys_ClientUrl.request(url, method, body);
    }
    return await fetch(url, { method, body });
  }

  async function probeWorkbench(base) {
    try {
      const res = await eda.sys_ClientUrl.request(base + '/api/health', 'GET');
      let text = '';
      try { text = await res.text(); } catch (_) {}
      if (!res.ok) return { ok: false, status: res.status, text: text.slice(0, 300) };
      let data = null;
      try { data = JSON.parse(text); } catch (_) {}
      if (data && data.service === 'pcba-workbench') return { ok: true, status: res.status };
      return { ok: false, status: res.status, text: text.slice(0, 300) };
    } catch (e) {
      return { ok: false, error: (e && e.message) ? e.message : String(e) };
    }
  }

  async function ensureWorkbench() {
    const diagnostics = [];
    for (const base of WORKBENCH_BASES) {
      const r = await probeWorkbench(base);
      diagnostics.push(base + ' → ' + (r.ok ? 'OK' : (r.error || ('HTTP ' + r.status + ' ' + (r.text || '')))));
      if (r.ok) { WORKBENCH = base; return diagnostics; }
    }
    throw new Error('无法连接本地工作台（已尝试 localhost 与 127.0.0.1 的 8765 端口）。请确认桌面工作台窗口正在运行。\n' + diagnostics.join('\n'));
  }

  async function errorText(res) {
    let text = '';
    try { text = await res.text(); } catch (_) {}
    try { const j = JSON.parse(text); if (j && j.error) return j.error; } catch (_) {}
    return text ? text.slice(0, 300) : ('HTTP ' + res.status);
  }

  function bytesToBase64(bytes) {
    let binary = '';
    const chunk = 0x8000;
    for (let i = 0; i < bytes.length; i += chunk) {
      binary += String.fromCharCode.apply(null, bytes.subarray(i, i + chunk));
    }
    return btoa(binary);
  }

  async function collectRaw() {
    const out = { capturedAt: new Date().toISOString() };
    const attempt = async (name, fn) => { try { out[name] = await fn(); } catch (e) { out[name] = { error: String(e) }; } };
    await attempt('currentProject', async () => {
      const p = await eda.dmt_Project.getCurrentProjectInfo();
      return p ? { uuid: p.uuid, friendlyName: p.friendlyName, name: p.name, teamUuid: p.teamUuid } : p;
    });
    await attempt('currentPcb', () => eda.dmt_Pcb.getCurrentPcbInfo());
    await attempt('stackup', () => eda.pcb_Layer.getStackup());
    await attempt('outlinePolylines', async () => {
      const ps = await eda.pcb_PrimitivePolyline.getAll();
      return ps ? ps.filter((p) => p.getState_Layer() === 11).map((p) => ({
        id: p.getState_PrimitiveId(), layer: p.getState_Layer(), lineWidth: p.getState_LineWidth(),
        source: p.getState_Polygon ? p.getState_Polygon().getSource() : null,
      })) : ps;
    });
    await attempt('outlineLines', async () => {
      const ls = await eda.pcb_PrimitiveLine.getAll();
      return ls ? ls.filter((l) => l.getState_Layer() === 11).map((l) => ({
        id: l.getState_PrimitiveId(), sx: l.getState_StartX(), sy: l.getState_StartY(),
        ex: l.getState_EndX(), ey: l.getState_EndY(), lineWidth: l.getState_LineWidth(),
      })) : ls;
    });
    await attempt('outlineArcs', async () => {
      const as = await eda.pcb_PrimitiveArc.getAll();
      return as ? as.filter((a) => a.getState_Layer() === 11).map((a) => ({
        id: a.getState_PrimitiveId(), sx: a.getState_StartX(), sy: a.getState_StartY(),
        ex: a.getState_EndX(), ey: a.getState_EndY(), angle: a.getState_ArcAngle(),
      })) : as;
    });
    await attempt('components', async () => {
      const cs = await eda.pcb_PrimitiveComponent.getAll();
      if (!cs) return cs;
      const safe = (fn) => { try { return fn(); } catch (e) { return { error: String(e) }; } };
      return cs.map((c) => {
        const m = safe(() => c.getState_Model3D());
        const pads = safe(() => c.getState_Pads());
        const other = safe(() => c.getState_OtherProperty()) || {};
        return {
          primitiveId: safe(() => c.getState_PrimitiveId()),
          uniqueId: safe(() => c.getState_UniqueId()),
          designator: safe(() => c.getState_Designator()),
          name: safe(() => c.getState_Name()),
          footprint: safe(() => c.getState_Footprint()),
          layer: safe(() => c.getState_Layer()),
          x: safe(() => c.getState_X()), y: safe(() => c.getState_Y()),
          rotation: safe(() => c.getState_Rotation()),
          addIntoBom: safe(() => c.getState_AddIntoBom()),
          manufacturer: safe(() => c.getState_Manufacturer()),
          manufacturerId: safe(() => c.getState_ManufacturerId()),
          supplierId: safe(() => c.getState_SupplierId()),
          model3D: m,
          padCount: Array.isArray(pads) ? pads.length : undefined,
          otherProperty: {
            '3D Model': other['3D Model'], '3D Model Title': other['3D Model Title'],
            '3D Model Transform': other['3D Model Transform'], Value: other.Value,
            Datasheet: other.Datasheet, Description: other.Description,
            Footprint: other.Footprint, 'Supplier Footprint': other['Supplier Footprint'], 'LCSC Part Name': other['LCSC Part Name'],
          },
        };
      });
    });
    await attempt('padsCount', async () => { const ps = await eda.pcb_PrimitivePad.getAll(); return ps ? ps.length : ps; });
    await attempt('viasCount', async () => { const vs = await eda.pcb_PrimitiveVia.getAll(); return vs ? vs.length : vs; });
    const failed = Object.keys(out).filter((k) => out[k] && typeof out[k] === 'object' && out[k].error);
    if (!out.currentPcb || out.currentPcb.error) throw new Error('请先在 PCB 编辑器中打开一个 PCB 文档');
    if (!Array.isArray(out.components) || !out.components.length) throw new Error('当前 PCB 没有可读取的器件实例');
    if (failed.length) throw new Error('采集字段失败：' + failed.join(', '));
    return out;
  }

  async function collectGerberZipBase64() {
    try {
      const f = await eda.pcb_ManufactureData.getGerberFile('pcba3d_bridge_gerber');
      if (!f) return null;
      const buf = await f.arrayBuffer();
      if (!buf || !buf.byteLength) return null;
      return bytesToBase64(new Uint8Array(buf));
    } catch (e) {
      return null;
    }
  }

  async function pollJob(job) {
    const started = Date.now();
    while (job && (job.status === 'queued' || job.status === 'running')) {
      if (Date.now() - started > 240000) throw new Error('生成超时（4 分钟），请查看工作台任务页面/终端日志');
      await sleep(1500);
      const res = await http('/api/job/' + encodeURIComponent(job.id));
      if (!res.ok) throw new Error('查询任务失败：' + await errorText(res));
      job = await res.json();
    }
    return job;
  }

  async function downloadBlob(result, key) {
    const path = result.downloads && result.downloads[key];
    if (!path) throw new Error('工作台未返回 ' + key + ' 下载地址');
    const res = await http(path);
    if (!res.ok) throw new Error('下载 ' + key + ' 失败：' + await errorText(res));
    return await res.blob();
  }

  async function saveArtifacts(result) {
    const artifacts = [
      { key: 'step', name: 'pcba.step', label: 'STEP（SolidWorks 等可打开）' },
      { key: 'sc', name: 'pcba.sc', label: 'SolidCraft 原生模型' },
      { key: 'stl', name: 'pcba.stl', label: 'STL 预览' },
    ];
    const saved = [];
    let folderUri = null;
    try {
      const docs = await eda.sys_FileSystem.getDocumentsPath();
      if (docs) folderUri = String(docs).replace(/[\\/]+$/, '') + '\\PCBA3D-Workbench\\' + result.project_id + '\\';
    } catch (e) { folderUri = null; }
    for (const a of artifacts) {
      let blob;
      try { blob = await downloadBlob(result, a.key); }
      catch (e) { saved.push(a.name + '：下载失败（' + e.message + '）'); continue; }
      let file;
      try { file = new File([blob], a.name, { type: blob.type || 'application/octet-stream' }); }
      catch (e) { file = blob; }
      let ok = false;
      if (folderUri) {
        try { ok = await eda.sys_FileSystem.saveFileToFileSystem(folderUri, file, a.name, true); }
        catch (e) { ok = false; }
      }
      if (ok) { saved.push(folderUri + a.name); continue; }
      // Fallback: ask Electron/browser save dialog (one per file; cancellable).
      try { await eda.sys_FileSystem.saveFile(file, a.name); saved.push(a.name + '（通过保存对话框）'); }
      catch (e) { saved.push(a.name + '：未保存（' + (e && e.message ? e.message : String(e)) + '）'); }
    }
    return saved;
  }

  function summarize(result) {
    const c = result.coverage || {};
    const s = result.validation_summary || {};
    const counts = c.counts || {};
    return '项目：' + result.project_id + '（' + (result.revision_id || '') + '）\n' +
      '总覆盖（含自动近似）：' + (c.total_coverage_pct != null ? Number(c.total_coverage_pct).toFixed(2) : '?') + '% (' + (c.total_covered ?? '?') + '/' + (c.denominator ?? '?') + ')\n' +
      '已校验覆盖：' + (c.verified_coverage_pct != null ? Number(c.verified_coverage_pct).toFixed(2) : '?') + '%\n' +
      '状态：verified=' + (counts.verified ?? 0) + ' sourced=' + (counts.sourced_unverified ?? 0) + ' approx=' + (counts.approx_unverified ?? 0) + ' missing=' + (counts.missing ?? 0) + '\n' +
      '校验：' + (result.validation_overall || '?') + '（通过 ' + (s.passed ?? '?') + ' / 失败 ' + (s.failed ?? '?') + ' / 警告或未评估 ' + (s.warnings ?? '?') + '）\n' +
      '工作台预览：' + (result.workbench_url || (WORKBENCH + '/#project=' + result.project_id)) + '\n' +
      '说明：自动近似件未与厂家数据核对；SW 原生 SLDASM 尚未接入，pcba.step 可直接用 SolidWorks 打开。';
  }

  async function sendCurrentPcb() {
    try {
      toast('PCBA3D：正在读取当前 PCB…');
      // Probe localhost and 127.0.0.1 first; uses only a simple GET so no CORS preflight is involved.
      await ensureWorkbench();
      const raw = await collectRaw();
      const drillZip = await collectGerberZipBase64();
      if (!drillZip) toast('PCBA3D：未取得 Gerber/钻孔 zip，安装孔可能缺失；继续发送…');
      toast('PCBA3D：正在发送到本地工作台（' + WORKBENCH + '）…');
      let payload = {
        schema: IMPORT_SCHEMA,
        source: { frontend: 'easyeda-pro-extension', extension_version: EXT_VERSION },
        raw,
        drill_zip_base64: drillZip || undefined,
      };
      let res;
      try {
        // No Content-Type header → simple text/plain CORS request, no OPTIONS preflight.
        res = await http('/api/import', { method: 'POST', body: JSON.stringify(payload) });
      } catch (e) {
        throw new Error('无法连接本地工作台（' + WORKBENCH + '）。请先启动 PCBA 3D Workbench 桌面窗口，并确认扩展已开启“外部交互”权限。原始错误：' + (e && e.message ? e.message : String(e)));
      }
      let omittedDrill = false;
      let firstError = '';
      if (!res.ok) {
        firstError = await errorText(res);
        if (drillZip) {
          // Some EasyEDA gateways reject larger bodies. Retry once with the raw snapshot only;
          // the model still generates, but mounting holes from the drill file will be absent.
          payload = { schema: IMPORT_SCHEMA, source: payload.source, raw };
          try { res = await http('/api/import', { method: 'POST', body: JSON.stringify(payload) }); }
          catch (e) { throw new Error('无法连接本地工作台（' + WORKBENCH + '）。原始错误：' + (e && e.message ? e.message : String(e))); }
          if (res.ok) omittedDrill = true;
          else throw new Error('工作台拒绝导入：' + (await errorText(res)) + '\n首次（含钻孔）错误：' + firstError);
        } else {
          throw new Error('工作台拒绝导入：' + firstError);
        }
      }
      const accepted = await res.json();
      let job = accepted.job;
      toast('PCBA3D：任务已进入队列（' + job.project_id + '）…');
      job = await pollJob(job);
      if (job.status !== 'done') throw new Error('生成失败：' + (job.error || job.status || '未知错误'));
      const result = job.result;
      toast('PCBA3D：生成完成，正在保存 STEP / SC / STL…');
      const saved = await saveArtifacts(result);
      const msg = summarize(result)
        + (omittedDrill ? '\n注意：带钻孔 zip 的首次请求失败（' + firstError + '），本次重试只发送了 PCB 快照，模型可能缺少钻孔/安装孔。' : '')
        + '\n\n已保存/导出：\n' + saved.join('\n');
      await info(msg, 'PCBA3D：' + result.project_id + ' 已生成');
    } catch (e) {
      const msg = e && e.message ? e.message : String(e);
      toast('PCBA3D：' + msg);
      await info(msg, 'PCBA3D 导入失败');
    }
  }

  async function checkWorkbench() {
    try {
      const diags = await ensureWorkbench();
      const res = await http('/api/health');
      if (!res.ok) throw new Error(await errorText(res));
      const h = await res.json();
      toast('PCBA3D：本地工作台在线（' + (h.service || 'pcba-workbench') + '，' + (h.mode || 'read-only') + '）');
      await info('本地工作台在线：' + WORKBENCH + '\n服务：' + (h.service || '') + '（' + (h.mode || '') + '）\n探测：' + diags.join('；') + '\n请在 PCB 编辑器中使用“发送当前 PCB 并生成 STEP + SC…”。', 'PCBA3D 连接正常');
    } catch (e) {
      const msg = '无法连接本地工作台。\n请先启动 PCBA 3D Workbench 桌面窗口（或 serve --port 8765），并确认扩展已开启“外部交互”权限。\n' + (e && e.message ? e.message : String(e));
      toast('PCBA3D：连接失败');
      await info(msg, 'PCBA3D 连接失败');
    }
  }

  function activate() { /* menus are registered from headerMenus */ }

  return { activate, sendCurrentPcb, checkWorkbench };
})();
