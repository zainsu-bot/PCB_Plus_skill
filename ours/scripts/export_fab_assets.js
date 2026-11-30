// Editor Bridge / lceda-pro invoke --code-file body.
return await (async () => {
  const pcb = await eda.dmt_Pcb.getCurrentPcbInfo();
  if (!pcb?.uuid) throw Error("Activate a PCB first");
  const origin = await eda.pcb_Document.getCanvasOrigin();
  const api = eda.pcb_ManufactureData;
  async function payload(file, csv) {
    if (!file) throw Error("Missing manufacturing export");
    const bytes = new Uint8Array(await file.arrayBuffer());
    if (!bytes.length) throw Error("Empty manufacturing export");
    const zip = bytes[0]===80 && bytes[1]===75 && bytes[2]===3 && bytes[3]===4;
    if (csv && zip) throw Error("xlsx_export_not_csv: pass fileType='csv'");
    if (!csv && !zip) throw Error("Invalid Gerber ZIP header");
    const chunks = [];
    // Chunk size is divisible by three so only the last block can have padding.
    for (let i=0; i<bytes.length; i+=24576)
      chunks.push(btoa(String.fromCharCode(...bytes.subarray(i,i+24576))));
    return chunks.join("");
  }
  const gerber_base64 = await payload(await api.getGerberFile("gerber"),false);
  const bom_base64 = await payload(await api.getBomFile("bom","csv"),true);
  const cpl_base64 = await payload(await api.getPickAndPlaceFile("cpl","csv","mm"),true);
  if ((await eda.dmt_Pcb.getCurrentPcbInfo())?.uuid!==pcb.uuid) throw Error("Active PCB changed");
  return {pcb_uuid:pcb.uuid,origin,gerber_base64,bom_base64,cpl_base64};
})();
