"use strict";
// Only edited forms are saved. Raw text remains raw; credentials are excluded.
const draftPages=["profile","planner","files","services","subscriptions","history","connection-edit"];
const draftState={dirty:new Set(),defaults:new Map()};
function draftKey(page){if(page==="connection-edit")return "bacnet.connection.draft:"+state.kind+":"+(isServer()?state.hostId:networkUI.editing?.id||(networkUI.localOnly?"local":networkUI.copySource?"copy:"+networkUI.copySource:"new"));return "bacnet.draft.v3:"+state.kind+":"+(isServer()?state.hostId:contextState.targetId||"none")+":"+page;}
function fieldsIn(page){return [...$("view-"+page).querySelectorAll("input[id],textarea[id],select[id]")].filter(e=>!e.readOnly&&e.type!=="file");}
function fieldValues(page){return Object.fromEntries(fieldsIn(page).map(e=>[e.id,e.type==="checkbox"?e.checked:e.value]));}
function applyFields(page,fields){
  if(page==="connection-edit"&&fields.networkTransport){$("networkTransport").value=fields.networkTransport;networkKind();}
  for(const field of fieldsIn(page)){
    if(!Object.hasOwn(fields,field.id))continue;
    if(field.type==="checkbox")field.checked=!!fields[field.id];else field.value=fields[field.id];
  }
  if(page==="services")renderServiceFields();
  if(page==="history")$("historyMode").dispatchEvent(new Event("change"));
  if(page==="planner"){$("scheduleEditor").hidden=plannerKind()!=="schedule";$("calendarEditor").hidden=plannerKind()!=="calendar";}
  if(page==="connection-edit"){
    networkKind();
    if(fields.networkInterface&&fields.networkInterface!=="manual")applyNetworkInterface(fields.networkInterface,true);
    syncNetworkInputs();
  }
}
function saveDraft(page){
  if(!state.initialized||!draftState.dirty.has(page))return;
  const record={fields:fieldValues(page),revision:page==="connection-edit"?networkUI.revision:state.draftRevision??state.revision};
  if(page==="planner")record.exceptions=[...$("exceptionRows").children].map(row=>({date:row.querySelector("[data-exception-date]").value,priority:row.querySelector("[data-exception-priority]").value,text:row.querySelector("[data-exception-transitions]").value}));
  try{sessionStorage.setItem(draftKey(page),JSON.stringify(record));}catch(_){notice("下書きを保存できません。設定はエクスポートして保管してください。",true);}
}
function saveDrafts(){if(state.initialized)for(const page of draftState.dirty)saveDraft(page);}
function forgetDraft(page){draftState.dirty.delete(page);try{sessionStorage.removeItem(draftKey(page));}catch(_){}}
function resetDraftFields(){
  draftState.dirty.clear();state.draftRevision=null;
  for(const page of ["planner","files","services","subscriptions","history"]){const original=draftState.defaults.get(page);if(original)applyFields(page,original);}
  $("exceptionRows").replaceChildren();
}
function restoreDrafts(){
  for(const page of draftPages){
    if(page==="connection-edit"&&state.view!=="connection-edit")continue;
    let record;try{record=JSON.parse(sessionStorage.getItem(draftKey(page))||"null");}catch(_){continue;}
    if(!record?.fields)continue;
    applyFields(page,record.fields);draftState.dirty.add(page);
    if(page==="planner"&&Array.isArray(record.exceptions)){
      $("exceptionRows").replaceChildren();for(const e of record.exceptions){addException({date:e.date,priority:e.priority,transitions:[]});$("exceptionRows").lastElementChild.querySelector("[data-exception-transitions]").value=e.text;}
    }
    if(page==="connection-edit"){networkUI.revision=record.revision;markNetworkDirty();}
    if(page==="profile"){
      state.profileDirty=$("profileEditor").value!==JSON.stringify(state.profile,null,2);
      if(state.profileDirty){state.draftRevision=record.revision;$("profileRevision").textContent="下書き Revision "+record.revision+" / 保存済み "+state.revision;}
      if(state.profileDirty&&record.revision!==state.revision)notice("保存済み設定が更新されています。下書きは上書きせず保持しています。",true);
    }
  }
}
for(const page of draftPages){
  for(const type of ["input","change"])$("view-"+page).addEventListener(type,()=>{draftState.dirty.add(page);saveDraft(page);});
}
function captureDraftDefaults(){for(const page of draftPages)draftState.defaults.set(page,fieldValues(page));}
window.addEventListener("pagehide",saveDrafts);
