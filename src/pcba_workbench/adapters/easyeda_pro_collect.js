/* EasyEDA Pro collector (invoked in a dedicated/current session with `lceda-pro invoke --code-file`).
   Read-only: reads project/PCB/stackup/outline/components from the currently active PCB document.
   Returns a JSON-serialisable object. Verified against EasyEDA Pro 4.1.100. */
const out = { capturedAt: new Date().toISOString() };
const attempt = async (name, fn) => { try { out[name] = await fn(); } catch (e) { out[name] = { error: String(e) }; } };
await attempt("currentProject", async () => { const p = await eda.dmt_Project.getCurrentProjectInfo(); return p ? { uuid: p.uuid, friendlyName: p.friendlyName, name: p.name, teamUuid: p.teamUuid } : p; });
await attempt("currentPcb", () => eda.dmt_Pcb.getCurrentPcbInfo());
await attempt("stackup", () => eda.pcb_Layer.getStackup());
await attempt("outlinePolylines", async () => {
  const ps = await eda.pcb_PrimitivePolyline.getAll();
  return ps ? ps.filter((p) => p.getState_Layer() === 11).map((p) => ({ id: p.getState_PrimitiveId(), layer: p.getState_Layer(), lineWidth: p.getState_LineWidth(), source: p.getState_Polygon ? p.getState_Polygon().getSource() : null })) : ps;
});
await attempt("outlineLines", async () => {
  const ls = await eda.pcb_PrimitiveLine.getAll();
  return ls ? ls.filter((l) => l.getState_Layer() === 11).map((l) => ({ id: l.getState_PrimitiveId(), sx: l.getState_StartX(), sy: l.getState_StartY(), ex: l.getState_EndX(), ey: l.getState_EndY(), lineWidth: l.getState_LineWidth() })) : ls;
});
await attempt("outlineArcs", async () => {
  const as = await eda.pcb_PrimitiveArc.getAll();
  return as ? as.filter((a) => a.getState_Layer() === 11).map((a) => ({ id: a.getState_PrimitiveId(), sx: a.getState_StartX(), sy: a.getState_StartY(), ex: a.getState_EndX(), ey: a.getState_EndY(), angle: a.getState_ArcAngle() })) : as;
});
await attempt("components", async () => {
  const cs = await eda.pcb_PrimitiveComponent.getAll();
  return cs ? cs.map((c) => {
    const safe = (fn) => { try { return fn(); } catch (e) { return { error: String(e) }; } };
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
      x: safe(() => c.getState_X()),
      y: safe(() => c.getState_Y()),
      rotation: safe(() => c.getState_Rotation()),
      addIntoBom: safe(() => c.getState_AddIntoBom()),
      manufacturer: safe(() => c.getState_Manufacturer()),
      manufacturerId: safe(() => c.getState_ManufacturerId()),
      supplierId: safe(() => c.getState_SupplierId()),
      model3D: m,
      padCount: Array.isArray(pads) ? pads.length : undefined,
      otherProperty: {
        "3D Model": other["3D Model"], "3D Model Title": other["3D Model Title"], "3D Model Transform": other["3D Model Transform"],
        "Value": other["Value"], "Datasheet": other["Datasheet"], "Description": other["Description"],
        "Footprint": other["Footprint"], "Supplier Footprint": other["Supplier Footprint"], "LCSC Part Name": other["LCSC Part Name"]
      }
    };
  }) : cs;
});
await attempt("padsCount", async () => { const ps = await eda.pcb_PrimitivePad.getAll(); return ps ? ps.length : ps; });
await attempt("viasCount", async () => { const vs = await eda.pcb_PrimitiveVia.getAll(); return vs ? vs.length : vs; });
return out;
