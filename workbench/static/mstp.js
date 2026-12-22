"use strict";
// Form editing changes only the draft. Runtime configuration is applied by the
// existing stop -> revision-checked save -> start workflow.
$("mstpEditor").addEventListener("toggle", () => {
  if (!$("mstpEditor").open) return;
  try {
    const network=JSON.parse($("profileEditor").value).network;
    const config=network.mstp || {};
    $("mstpDevice").value=config.device || "/dev/bacnet-mstp";
    $("mstpMac").value=network.transport === "mstp" ? network.address : state.status.role === "client" ? "2" : "1";
    $("mstpBaud").value=String(config.baud || 38400);
    $("mstpMaxMaster").value=config.max_master ?? 127;
    $("mstpMaxFrames").value=config.max_info_frames ?? 1;
    $("mstpBroadcast").checked=network.allow_broadcast;
  } catch(error) {notice(error.message,true);}
});
$("mstpForm").addEventListener("submit", event => {
  event.preventDefault();
  perform($("mstpApply"),"検証中…",async()=>{
    const profile=JSON.parse($("profileEditor").value);
    const mac=Number($("mstpMac").value),maxMaster=Number($("mstpMaxMaster").value);
    if(mac>maxMaster)throw new Error("自局MACは最大マスターMAC以下にしてください。");
    profile.network={...profile.network,transport:"mstp",address:String(mac),mode:"normal",
      secure_connect:null,bbmd_address:null,bbmd_peers:[],
      allow_broadcast:$("mstpBroadcast").checked,
      mstp:{device:$("mstpDevice").value.trim(),baud:Number($("mstpBaud").value),
            max_master:maxMaster,max_info_frames:Number($("mstpMaxFrames").value)}};
    await api("/api/profile/validate","POST",profile);
    profileText(profile);state.profileDirty=true;
    $("profileRevision").textContent="Revision "+state.revision+" · 未保存";
    notice("MS/TP設定を編集JSONへ反映しました。");
  });
});
$("mstpStats").addEventListener("click",()=>perform($("mstpStats"),"取得中…",async()=>{
  const stats=await api("/api/mstp/statistics");
  $("mstpResult").textContent=JSON.stringify(stats,null,2);
}));
