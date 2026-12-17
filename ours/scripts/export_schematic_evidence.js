// Read-only schematic evidence exporter for editor Bridge or lceda-pro invoke --code-file.
return await (async () => {
  const doc = await eda.dmt_SelectControl?.getCurrentDocumentInfo?.();
  if (doc?.documentType != null && doc.documentType !== 1) {
    throw Error("Activate a schematic page first");
  }
  const project = await eda.dmt_Project?.getCurrentProjectInfo?.();
  const pageUuid = doc?.uuid || project?.data?.[0]?.schematic?.page?.[0]?.uuid;
  if (!pageUuid) throw Error("Activate a schematic page first");

  function number(n) {
    if (!Number.isFinite(n)) throw Error("Invalid SDK schematic coordinate or angle");
    return n;
  }
  function tryCall(fn) {
    try { return fn(); } catch { return undefined; }
  }
  async function getBBox(id) {
    if (!id || typeof eda.sch_Primitive?.getPrimitivesBBox !== "function") return null;
    try {
      const bb = await eda.sch_Primitive.getPrimitivesBBox([id]);
      if (!bb) return null;
      const { minX, minY, maxX, maxY } = bb;
      if (![minX, minY, maxX, maxY].every(Number.isFinite)) return null;
      if (maxX < minX || maxY < minY) return null;
      return { min_x: minX, min_y: minY, max_x: maxX, max_y: maxY };
    } catch {
      return null;
    }
  }
  function normAngle(deg) {
    const d = ((Math.round(number(deg)) % 360) + 360) % 360;
    return d;
  }
  function unitVec(rot) {
    if (rot === 0) return [1, 0];
    if (rot === 90) return [0, 1];
    if (rot === 180) return [-1, 0];
    if (rot === 270) return [0, -1];
    const r = (rot * Math.PI) / 180;
    return [Math.cos(r), Math.sin(r)];
  }
  function outwardRotation(px, py, rawRot, centers) {
    const rot = normAngle(rawRot);
    const [ux, uy] = unitVec(rot);
    // Raw symbol PIN records encode inward drawing direction; fall back from pin centroid to bbox/origin for 1xN headers.
    for (const center of centers) {
      if (!center || !Number.isFinite(center[0]) || !Number.isFinite(center[1])) continue;
      const dot = (px - center[0]) * ux + (py - center[1]) * uy;
      if (Math.abs(dot) > 1e-3) return dot < 0 ? (rot + 180) % 360 : rot;
    }
    return rot;
  }

  const allComponents = (await eda.sch_PrimitiveComponent.getAll()) || [];
  const components = [];
  const net_symbols = [];
  const compRefById = new Map();

  for (const c of allComponents) {
    const id = String(tryCall(() => c.getState_PrimitiveId()) ?? "");
    const compType = String(tryCall(() => c.getState_ComponentType()) ?? "");
    const ref = tryCall(() => c.getState_Designator());
    const x = number(c.getState_X());
    const y = number(c.getState_Y());
    const rotation = normAngle(tryCall(() => c.getState_Rotation()) ?? 0);

    if (compType === "sheet") continue;
    const isRealPart = compType === "part" || (compType === "" && ref != null && String(ref).trim() !== "");
    if (isRealPart && ref != null && String(ref).trim() !== "") {
      const designator = String(ref).trim();
      compRefById.set(id, designator);
      const rawPins = (await eda.sch_PrimitiveComponent.getAllPinsByPrimitiveId(id)) || [];
      const parsedPins = rawPins.map(p => ({
        number: String(p.getState_PinNumber()),
        name: String(tryCall(() => p.getState_PinName()) ?? ""),
        x: number(p.getState_X()),
        y: number(p.getState_Y()),
        raw_rotation: normAngle(tryCall(() => p.getState_Rotation()) ?? 0),
        no_connect: Boolean(tryCall(() => p.getState_NoConnected()) ?? false),
      }));
      const bbox = await getBBox(id);
      const pinCenter = parsedPins.length >= 2
        ? [parsedPins.reduce((s, p) => s + p.x, 0) / parsedPins.length,
           parsedPins.reduce((s, p) => s + p.y, 0) / parsedPins.length]
        : null;
      const bboxCenter = bbox ? [(bbox.min_x + bbox.max_x) / 2, (bbox.min_y + bbox.max_y) / 2] : null;
      const centers = [pinCenter, bboxCenter, [x, y]];
      const pins = parsedPins.map(p => ({
        ...p,
        rotation: outwardRotation(p.x, p.y, p.raw_rotation, centers),
      }));
      components.push({
        ref: designator,
        page: pageUuid,
        primitive_id: id,
        x,
        y,
        rotation,
        ...(bbox ? { bbox } : {}),
        pins,
      });
    } else {
      const net = String(tryCall(() => c.getState_Net()) ?? "").trim();
      const symName = String(
        tryCall(() => c.getState_Symbol()?.name) ??
        tryCall(() => c.getState_Name()) ??
        ""
      );
      let kind = compType || "netflag";
      if (!["netflag", "netlabel", "netport", "offPageConnector"].includes(kind)) {
        if (/port/i.test(symName)) kind = "netport";
        else if (/label/i.test(symName)) kind = "netlabel";
        else if (net) kind = "netflag";
        else continue;
      }
      let sub_type = "BI";
      if (kind === "netflag") {
        if (/analog.*ground|agnd/i.test(symName)) sub_type = "AnalogGround";
        else if (/protect.*ground|pgnd|earth/i.test(symName)) sub_type = "ProtectGround";
        else if (/ground|gnd|vss/i.test(symName) || /^(?:[adps]?gnd\d*|gnd_[a-z0-9_]+|[ad]?vss\d*|earth)$/i.test(net)) sub_type = "Ground";
        else sub_type = "Power";
      } else {
        if (/\bIN\b/i.test(symName)) sub_type = "IN";
        else if (/\bOUT\b/i.test(symName)) sub_type = "OUT";
        else sub_type = "BI";
      }
      const bbox = await getBBox(id);
      net_symbols.push({
        id,
        page: pageUuid,
        kind,
        sub_type,
        net,
        x,
        y,
        rotation,
        ...(bbox ? { bbox } : {}),
      });
    }
  }

  const wires = [];
  const wireIdSet = new Set();
  for (const w of (await eda.sch_PrimitiveWire.getAll()) || []) {
    const id = String(tryCall(() => w.getState_PrimitiveId()) ?? "");
    wireIdSet.add(id);
    const net = String(tryCall(() => w.getState_Net()) ?? "").trim();
    const rawLine = tryCall(() => w.getState_Line()) ?? w.line;
    if (!Array.isArray(rawLine) || !rawLine.length) throw Error("Missing wire polyline");
    const polylines = (Array.isArray(rawLine[0]) ? rawLine : [rawLine]).map(seg => {
      if (!Array.isArray(seg) || seg.length < 4 || seg.length % 2 !== 0) {
        throw Error("Invalid wire polyline coordinates");
      }
      return seg.map(number);
    });
    wires.push({ id, page: pageUuid, net, line: polylines });
  }

  const texts = [];
  if (typeof eda.sch_PrimitiveText?.getAll === "function") {
    for (const t of (await eda.sch_PrimitiveText.getAll()) || []) {
      const id = String(tryCall(() => t.getState_PrimitiveId()) ?? "");
      const text = String(tryCall(() => t.getState_Content?.()) ?? tryCall(() => t.getState_Text?.()) ?? "").trim();
      if (!text) continue;
      const bbox = await getBBox(id);
      texts.push({
        id,
        kind: "free_text",
        text,
        x: number(t.getState_X()),
        y: number(t.getState_Y()),
        rotation: normAngle(tryCall(() => t.getState_Rotation()) ?? 0),
        font_size: Number(tryCall(() => t.getState_FontSize()) ?? 10) || 10,
        ...(bbox ? { bbox } : {}),
      });
    }
  }
  if (typeof eda.sch_PrimitiveAttribute?.getAll === "function") {
    for (const a of (await eda.sch_PrimitiveAttribute.getAll()) || []) {
      const valVis = tryCall(() => a.getState_ValueVisible());
      if (valVis === false) continue;
      const key = String(tryCall(() => a.getState_Key()) ?? "");
      const val = String(tryCall(() => a.getState_Value()) ?? "").trim();
      if (!val || !["Designator", "Value", "Name", "NET", "Global Net Name"].includes(key)) continue;
      const ax = tryCall(() => a.getState_X());
      const ay = tryCall(() => a.getState_Y());
      if (!Number.isFinite(ax) || !Number.isFinite(ay)) continue;
      const parentId = String(tryCall(() => a.getState_ParentPrimitiveId()) ?? "");
      const id = String(tryCall(() => a.getState_PrimitiveId()) ?? "");
      const bbox = await getBBox(id);
      const kind = wireIdSet.has(parentId)
        ? "wire_label"
        : compRefById.has(parentId)
          ? "component_attr"
          : "symbol_label";
      texts.push({
        id,
        kind,
        owner_id: parentId,
        ...(compRefById.has(parentId) ? { owner_ref: compRefById.get(parentId) } : {}),
        text: val,
        x: ax,
        y: ay,
        rotation: normAngle(tryCall(() => a.getState_Rotation()) ?? 0),
        font_size: Number(tryCall(() => a.getState_FontSize()) ?? 10) || 10,
        ...(bbox ? { bbox } : {}),
      });
    }
  }

  const rectangles = [];
  if (typeof eda.sch_PrimitiveRectangle?.getAll === "function") {
    for (const r of (await eda.sch_PrimitiveRectangle.getAll()) || []) {
      const x = tryCall(() => r.getState_X?.() ?? r.getState_TopLeftX?.());
      const topY = tryCall(() => r.getState_Y?.() ?? r.getState_TopLeftY?.());
      const w = tryCall(() => r.getState_Width?.());
      const h = tryCall(() => r.getState_Height?.());
      if ([x, topY, w, h].every(Number.isFinite) && w > 0 && h > 0) {
        rectangles.push({ min_x: x, min_y: topY - h, max_x: x + w, max_y: topY });
      }
    }
  }

  let netlist = null;
  if (typeof eda.sch_Netlist?.getNetlist === "function") {
    const rawNet = await eda.sch_Netlist.getNetlist();
    netlist = typeof rawNet === "string" ? JSON.parse(rawNet) : rawNet;
  } else if (typeof eda.sch_ManufactureData?.getNetlistFile === "function") {
    const f = await eda.sch_ManufactureData.getNetlistFile("design", "JLCEDA");
    if (f) netlist = JSON.parse(await f.text());
  }
  if (!netlist) throw Error("Unable to read schematic netlist");

  let erc = null;
  if (typeof eda.sch_Drc?.check === "function") {
    erc = await eda.sch_Drc.check(false, false, true);
  }

  const afterDoc = await eda.dmt_SelectControl?.getCurrentDocumentInfo?.();
  const afterUuid = afterDoc?.uuid || (await eda.dmt_Project?.getCurrentProjectInfo?.())?.data?.[0]?.schematic?.page?.[0]?.uuid;
  if (afterUuid !== pageUuid) throw Error("Active schematic page changed");

  return {
    page_uuid: pageUuid,
    project_uuid: project?.uuid ?? null,
    project_name: project?.friendlyName ?? project?.name ?? null,
    components,
    net_symbols,
    wires,
    texts,
    rectangles,
    netlist,
    erc,
  };
})();
