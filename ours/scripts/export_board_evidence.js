// Body for the editor Bridge or lceda-pro invoke --code-file.
return await (async () => {
  const pcb = await eda.dmt_Pcb.getCurrentPcbInfo();
  if (!pcb?.uuid) throw Error("Activate a PCB first");
  const origin = await eda.pcb_Document.getCanvasOrigin();
  function number(n) {
    if (!Number.isFinite(n)) throw Error("Invalid SDK coordinate or dimension");
    return n;
  }
  function positive(n) {
    if (number(n) <= 0) throw Error("Invalid SDK dimension");
    return n;
  }
  function sampleArc(start, end, deg, stepDeg = 10) {
    const [x0, y0] = [number(start[0]), number(start[1])];
    const [x1, y1] = [number(end[0]), number(end[1])];
    const sweep = number(deg);
    if (Math.abs(sweep) <= 1e-6 || Math.abs(sweep) >= 360) throw Error("Invalid SDK arc sweep: " + sweep);
    const dx = x1 - x0, dy = y1 - y0, chord = Math.hypot(dx, dy);
    if (chord <= 1e-9) throw Error("Degenerate arc endpoints");
    const theta = sweep * Math.PI / 180;
    const mx = (x0 + x1) / 2, my = (y0 + y1) / 2;
    const nx = -dy / chord, ny = dx / chord;
    const offset = (chord / 2) / Math.tan(theta / 2);
    const cx = mx + offset * nx, cy = my + offset * ny;
    const r = Math.hypot(x0 - cx, y0 - cy);
    const a0 = Math.atan2(y0 - cy, x0 - cx);
    const maxStep = 4 * Math.asin(Math.sqrt(Math.min(1, 0.01 / (2 * r))));
    const steps = Math.max(4, Math.ceil(Math.abs(theta) / Math.min(stepDeg * Math.PI / 180, maxStep)));
    if (steps > 100000) throw Error("Arc exceeds sampling capacity");
    const pts = [[x0, y0]];
    for (let i = 1; i < steps; i++) {
      const a = a0 + theta * (i / steps);
      pts.push([cx + r * Math.cos(a), cy + r * Math.sin(a)]);
    }
    pts.push([x1, y1]);
    return pts;
  }
  function discretizeRect(src) {
    const x = number(src[1]), y = number(src[2]), w = positive(src[3]), h = positive(src[4]);
    const rotDeg = src.length > 5 && src[5] != null ? number(Number(src[5])) : 0;
    let round = 0;
    if (src.length >= 8 && src[7] != null) round = Number(src[7]) || 0;
    else if (src.length === 7 && typeof src[6] === "number" && src[6] > 1) round = src[6];
    if (round < 0) throw Error("Invalid rectangle corner radius");
    const r = Math.min(round, w / 2, h / 2);
    let local = [];
    if (r <= 1e-6) {
      local = [[0, 0], [w, 0], [w, -h], [0, -h], [0, 0]];
    } else {
      const arcCorner = (cx, cy, aStartDeg, aEndDeg) => {
        const steps = 6, out = [];
        for (let i = 0; i <= steps; i++) {
          const a = (aStartDeg + (aEndDeg - aStartDeg) * (i / steps)) * Math.PI / 180;
          out.push([cx + r * Math.cos(a), cy + r * Math.sin(a)]);
        }
        return out;
      };
      local.push(...arcCorner(r, -r, 180, 90));
      local.push(...arcCorner(w - r, -r, 90, 0));
      local.push(...arcCorner(w - r, -h + r, 0, -90));
      local.push(...arcCorner(r, -h + r, -90, -180));
      local.push([local[0][0], local[0][1]]);
    }
    if (Math.abs(rotDeg) <= 1e-9) return local.map(([u, v]) => [x + u, y + v]);
    const cx = w / 2, cy = -h / 2, rad = rotDeg * Math.PI / 180;
    const cosT = Math.cos(rad), sinT = Math.sin(rad);
    return local.map(([u, v]) => {
      const du = u - cx, dv = v - cy;
      return [x + cx + du * cosT - dv * sinT, y + cy + du * sinT + dv * cosT];
    });
  }
  function discretizePolygonSource(src, stepDeg = 5) {
    if (!Array.isArray(src) || !src.length) throw Error("Empty polygon source");
    if (src[0] === "R") return discretizeRect(src);
    if (src[0] === "CIRCLE") {
      const cx = number(src[1]), cy = number(src[2]), r = positive(src[3]);
      const pts = [];
      for (let i = 0; i < 36; i++) {
        const a = (2 * Math.PI * i) / 36;
        pts.push([cx + r * Math.cos(a), cy + r * Math.sin(a)]);
      }
      pts.push([pts[0][0], pts[0][1]]);
      return pts;
    }
    if (src.length < 4) throw Error("Unsupported polygon path");
    const path = [[number(src[0]), number(src[1])]];
    let i = 2, mode = "L";
    while (i < src.length) {
      const tok = src[i];
      if (typeof tok === "string") {
        if (!["L", "ARC", "CARC"].includes(tok)) throw Error("Unsupported polygon command: " + tok);
        mode = tok;
        i += 1;
        continue;
      }
      if (mode === "L") {
        if (i + 1 >= src.length) throw Error("Incomplete polygon L segment");
        path.push([number(src[i]), number(src[i + 1])]);
        i += 2;
      } else {
        if (i + 2 >= src.length) throw Error("Incomplete polygon ARC segment");
        const deg = number(src[i]), ex = number(src[i + 1]), ey = number(src[i + 2]);
        const seg = sampleArc(path.at(-1), [ex, ey], deg, stepDeg);
        path.push(...seg.slice(1));
        i += 3;
      }
    }
    return path;
  }
  const evidence = {};
  if (typeof eda.pcb_Layer?.getStackup === "function") {
    const raw = await eda.pcb_Layer.getStackup();
    if (!Array.isArray(raw?.layers) || typeof raw.unit !== "string" || !raw.unit.trim())
      throw Error("Invalid SDK stackup");
    const layers = [...raw.layers];
    for (const l of layers) {
      if (!Number.isInteger(l.zIndex) || !l.kind) throw Error("Invalid stackup layer");
    }
    layers.sort((a,b)=>a.zIndex-b.zIndex);
    const copper = layers.filter(l=>l.kind==="copper");
    const ids = copper.map(l=>l.layerId);
    const validPhysicalOrder = ids.length === 1
      ? [1,2].includes(ids[0])
      : ids.length >= 2 && ids[0] === 1 && ids.at(-1) === 2
        && ids.slice(1,-1).every((id,i,inner)=>Number.isInteger(id) && id>=15 && id<=44 && (i===0 || id>inner[i-1]));
    if (!validPhysicalOrder || new Set(ids).size!==ids.length
        || new Set(copper.map(l=>l.zIndex)).size!==copper.length) throw Error("Invalid stackup order or copper IDs");
    evidence.stackup = {total_thickness:positive(raw.totalThickness),unit:raw.unit,layers};
    evidence.copper_layers = ids;
  }
  const isCopperLayer = layer => evidence.copper_layers?.includes(layer) || [1,2].includes(layer) || (layer>=15 && layer<=44);
  const mm = n => number(n) * 0.0254;
  const position = p => ({x_mm:mm(p.getState_X()), y_mm:mm(p.getState_Y())});
  const components = [], pads = [], seenPads = new Set();
  function addPad(p, ref) {
    const numberText = p.getState_PadNumber();
    if (!numberText || seenPads.has(p.getState_PrimitiveId())) return;
    seenPads.add(p.getState_PrimitiveId());
    const padSpec = p.getState_Pad();
    if (!Array.isArray(padSpec) || !padSpec.length) throw Error("Missing pad geometry");
    const type = padSpec[0];
    const layer = p.getState_Layer();
    const rot = number(p.getState_Rotation());
    const base = {...position(p), ref, number:numberText, layer, rotation:rot,
      net:p.getState_Net(), smd:[1,2].includes(layer),
      epad:/^(EP|EPAD|EXPOSED[ _-]?PAD)$/i.test(numberText) && [1,2].includes(layer)};
    if (type === "ELLIPSE") {
      const w = positive(padSpec[1]), h = positive(padSpec[2]);
      const circle = Math.abs(w - h) <= 1e-6;
      pads.push({...base, shape: circle ? "circle" : "ellipse", width_mm:mm(w), height_mm:mm(h),
        ...(circle ? {diameter_mm:mm(w)} : {})});
    } else if (type === "OVAL" || type === "OBLONG") {
      const w = positive(padSpec[1]), h = positive(padSpec[2]);
      const circle = Math.abs(w - h) <= 1e-6;
      pads.push({...base, shape: circle ? "circle" : "oval", width_mm:mm(w), height_mm:mm(h),
        ...(circle ? {diameter_mm:mm(w)} : {})});
    } else if (type === "RECT" || type === "RECTANGLE") {
      const w = positive(padSpec[1]), h = positive(padSpec[2]);
      const round = padSpec.length > 3 && Number.isFinite(padSpec[3]) && padSpec[3] > 0 ? mm(padSpec[3]) : undefined;
      pads.push({...base, shape:"rect", width_mm:mm(w), height_mm:mm(h), ...(round ? {round_mm:round} : {})});
    } else if (type === "NGON" || type === "REGULAR_POLYGON") {
      const d = positive(padSpec[1]), sides = Math.round(number(padSpec[2]));
      if (sides < 3) throw Error("Invalid NGON pad sides: " + sides);
      pads.push({...base, shape:"ngon", diameter_mm:mm(d), width_mm:mm(d), height_mm:mm(d), sides});
    } else if (type === "POLYGON" || type === "POLYLINE_COMPLEX_POLYGON") {
      const rawPoly = typeof padSpec[1]?.getSource === "function" ? padSpec[1].getSource() : padSpec[1];
      const outer = Array.isArray(rawPoly?.[0]) ? rawPoly[0] : rawPoly;
      const ptsMil = discretizePolygonSource(outer, 10);
      if (ptsMil.length > 1 && ptsMil[0][0] === ptsMil.at(-1)[0] && ptsMil[0][1] === ptsMil.at(-1)[1]) ptsMil.pop();
      if (ptsMil.length < 3) throw Error("Degenerate POLYGON pad");
      const px = number(p.getState_X()), py = number(p.getState_Y());
      // SDK custom pad vertices are relative to the pad origin.
      const rad = rot * Math.PI / 180, cosT = Math.cos(rad), sinT = Math.sin(rad);
      const worldMil = ptsMil.map(([u, v]) => [px + u * cosT - v * sinT, py + u * sinT + v * cosT]);
      const xs = worldMil.map(pt => pt[0]), ys = worldMil.map(pt => pt[1]);
      const w = Math.max(...xs) - Math.min(...xs), h = Math.max(...ys) - Math.min(...ys);
      pads.push({...base, shape:"polygon", width_mm:mm(positive(w)), height_mm:mm(positive(h)),
        points_mm: worldMil.map(([qx, qy]) => [mm(qx), mm(qy)])});
    } else {
      throw Error("Unsupported pad geometry: " + type);
    }
  }
  for (const c of await eda.pcb_PrimitiveComponent.getAll()) {
    const ref = c.getState_Designator(), layer = c.getState_Layer();
    components.push({...position(c),x_mil:number(c.getState_X()),y_mil:number(c.getState_Y()),ref,layer,side:layer===1?"top":layer===2?"bottom":"unknown",
      rotation:number(c.getState_Rotation()),footprint:c.getState_Footprint()?.name});
    for (const p of await eda.pcb_PrimitiveComponent.getAllPinsByPrimitiveId(c.getState_PrimitiveId())) addPad(p,ref);
  }
  for (const p of await eda.pcb_PrimitivePad.getAll()) addPad(p,null);
  const vias = (await eda.pcb_PrimitiveVia.getAll()).map(v => {
    if (v.getState_ViaType()===1) throw Error("Blind via layer span requires stackup evidence");
    const diameter = positive(v.getState_Diameter());
    const via = {...position(v),net:v.getState_Net(),diameter_mm:mm(diameter)};
    if (typeof v.getState_HoleDiameter === "function") {
      const hole = positive(v.getState_HoleDiameter());
      if (hole>=diameter) throw Error("Invalid via hole diameter");
      via.hole_diameter_mm = mm(hole);
    }
    return via;
  });
  const lines = [], pieces = [];
  for (const l of await eda.pcb_PrimitiveLine.getAll()) {
    const layer = l.getState_Layer(), start=[number(l.getState_StartX()),number(l.getState_StartY())],
      end=[number(l.getState_EndX()),number(l.getState_EndY())];
    if (layer===11) pieces.push([start,end]);
    else if (isCopperLayer(layer))
      lines.push({layer,start,end,net:l.getState_Net(),width_mil:positive(l.getState_LineWidth())});
  }
  for (const a of await eda.pcb_PrimitiveArc.getAll()) {
    const layer = a.getState_Layer();
    const start = [number(a.getState_StartX()), number(a.getState_StartY())];
    const end = [number(a.getState_EndX()), number(a.getState_EndY())];
    const deg = number(a.getState_ArcAngle());
    if (layer === 11) {
      pieces.push(sampleArc(start, end, deg, 5));
    } else if (isCopperLayer(layer)) {
      const pts = sampleArc(start, end, deg, 10);
      const width_mil = positive(a.getState_LineWidth()), net = a.getState_Net(), arcId = String(a.getState_PrimitiveId() ?? "");
      for (let i = 0; i + 1 < pts.length; i++) {
        lines.push({layer, start:pts[i], end:pts[i+1], net, width_mil, ...(arcId ? {from_arc:arcId} : {})});
      }
    }
  }
  for (const poly of await eda.pcb_PrimitivePolyline.getAll()) {
    if (poly.getState_Layer()!==11) continue;
    const src=poly.getState_Polygon().getSource();
    const path=discretizePolygonSource(src, 5);
    if (path.length<2) throw Error("Unsupported outline path");
    pieces.push(path);
  }
  const rings=[], nearPt=(a,b)=>Math.hypot(a[0]-b[0],a[1]-b[1])<=1e-4;
  while (pieces.length) {
    const path=pieces.pop();
    while (!nearPt(path[0],path.at(-1))) {
      const matches=pieces.filter(p=>nearPt(p[0],path.at(-1)) || nearPt(p.at(-1),path.at(-1)));
      if (matches.length!==1) throw Error("Open or branching outline");
      const next=matches[0];
      pieces.splice(pieces.indexOf(next),1);
      if (!nearPt(next[0],path.at(-1))) next.reverse();
      path.push(...next.slice(1));
    }
    if (path.length>=2 && ! (path[0][0]===path.at(-1)[0] && path[0][1]===path.at(-1)[1])) {
      path[path.length-1] = [path[0][0], path[0][1]];
    }
    if (path.length<4) throw Error("Degenerate outline");
    rings.push(path);
  }
  const area=r=>Math.abs(r.slice(1).reduce((v,p,i)=>v+r[i][0]*p[1]-p[0]*r[i][1],0));
  rings.sort((a,b)=>area(b)-area(a));
  const [outline,...cutouts]=rings;
  if (!outline) throw Error("No board outline");
  function inside([x,y],ring) {
    return ring.slice(1).reduce((odd,b,i)=>{
      const a=ring[i];
      return (a[1]>y)!==(b[1]>y) && x<(b[0]-a[0])*(y-a[1])/(b[1]-a[1])+a[0] ? !odd : odd;
    },false);
  }
  for (const fill of await eda.pcb_PrimitiveFill.getAll()) {
    if (fill.getState_Layer() !== 12) continue;
    if ((fill.getState_FillMode() ?? 0) !== 0) throw Error("Unsupported board slot fill mode");
    const polygon = fill.getState_ComplexPolygon();
    const paths = typeof polygon.getSourceStrictComplex === "function" ?
      polygon.getSourceStrictComplex() : [polygon.getSource()];
    if (paths.length !== 1) throw Error("Compound board slot requires review");
    const ring = discretizePolygonSource(paths[0]);
    if (!nearPt(ring[0], ring.at(-1))) ring.push([...ring[0]]);
    if (ring.length < 4 || area(ring) === 0) throw Error("Degenerate board slot");
    cutouts.push(ring);
  }
  if (cutouts.some(r=>!r.every(p=>inside(p,outline)))) throw Error("Separate board outlines require review");
  const pours=(await eda.pcb_PrimitivePour.getAll()).map(p=>({id:p.getState_PrimitiveId(),net:p.getState_Net(),layer:p.getState_Layer()}));
  const fills=[];
  for (const p of await eda.pcb_PrimitivePoured.getAll()) {
    const pour=pours.find(v=>v.id===p.getState_PourPrimitiveId());
    if (!pour) throw Error("Missing pour owner");
    for (const f of p.getState_PourFills()) fills.push({pour_id:pour.id,layer:p.getState_Layer(),net:pour.net,
      filled:f.fill,unit_mil:10,loops:f.path.getSourceStrictComplex()});
  }
  if ((await eda.dmt_Pcb.getCurrentPcbInfo())?.uuid!==pcb.uuid) throw Error("Active PCB changed");
  return {...evidence,pcb_uuid:pcb.uuid,origin,components,pads,vias,lines,outline,cutouts,cutouts_mil:cutouts,pours,fills,check_angles:true};
})();
