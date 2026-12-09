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
  const mm = n => number(n) * 0.0254;
  const position = p => ({x_mm:mm(p.getState_X()), y_mm:mm(p.getState_Y())});
  const components = [], pads = [], seenPads = new Set();
  function addPad(p, ref) {
    const numberText = p.getState_PadNumber();
    if (!numberText || seenPads.has(p.getState_PrimitiveId())) return;
    seenPads.add(p.getState_PrimitiveId());
    const [type,w,h] = p.getState_Pad();
    if (!["ELLIPSE","RECT","RECTANGLE"].includes(type)) throw Error("Unsupported pad geometry: "+type);
    const circle = type === "ELLIPSE" && w === h;
    const layer = p.getState_Layer();
    pads.push({...position(p),ref,number:numberText,layer,rotation:number(p.getState_Rotation()),
      net:p.getState_Net(),smd:[1,2].includes(layer),epad:/^(EP|EPAD|EXPOSED[ _-]?PAD)$/i.test(numberText) && [1,2].includes(layer),
      shape:circle?"circle":"rect",width_mm:mm(positive(w)),height_mm:mm(positive(h)),
      ...(circle?{diameter_mm:mm(w)}:{})});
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
    else if (evidence.copper_layers?.includes(layer) || [1,2].includes(layer) || (layer>=15 && layer<=44))
      lines.push({layer,start,end,net:l.getState_Net(),width_mil:positive(l.getState_LineWidth())});
  }
  if ((await eda.pcb_PrimitiveArc.getAll()).some(a=>a.getState_Layer()===11 || a.getState_Net()))
    throw Error("Arc geometry requires independent contour or copper evidence");
  for (const poly of await eda.pcb_PrimitivePolyline.getAll()) {
    if (poly.getState_Layer()!==11) continue;
    const src=poly.getState_Polygon().getSource();
    const unrotatedRect = src[0]==="R" && src.length>=5 && !src[5]
      && (src.length<7 || [0,1,false,true,null,undefined].includes(src[6]))
      && !src.slice(7).some(Boolean);
    if (unrotatedRect) {
      const x=number(src[1]), y=number(src[2]), w=positive(src[3]), h=positive(src[4]);
      pieces.push([[x,y],[x+w,y],[x+w,y-h],[x,y-h],[x,y]]);
    } else if (src[0]==="R") {
      throw Error("Rotated or rounded rectangle requires explicit polygon path");
    } else {
      const coords=src.filter(v=>v!=="L").map(number), path=[];
      if (coords.length%2 || coords.length<4) throw Error("Unsupported outline path");
      for (let i=0;i<coords.length;i+=2) path.push(coords.slice(i,i+2));
      pieces.push(path);
    }
  }
  const rings=[], equal=(a,b)=>a[0]===b[0] && a[1]===b[1];
  while (pieces.length) {
    const path=pieces.pop();
    while (!equal(path[0],path.at(-1))) {
      const matches=pieces.filter(p=>equal(p[0],path.at(-1)) || equal(p.at(-1),path.at(-1)));
      if (matches.length!==1) throw Error("Open or branching outline");
      const next=matches[0];
      pieces.splice(pieces.indexOf(next),1);
      if (!equal(next[0],path.at(-1))) next.reverse();
      path.push(...next.slice(1));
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
