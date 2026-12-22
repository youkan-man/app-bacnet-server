"use strict";
// Task-specific pages share transport/auth utilities, never emulate BACnet success.
const operations = {alarms:[],alarmCursor:null,history:null,file:null,snapshot:null,snapshotGeneration:0,plannerUnsupported:false};
const lines = (value) => value.split(/\r?\n/).map(v=>v.trim()).filter(Boolean);
const weekdays=["月曜日","火曜日","水曜日","木曜日","金曜日","土曜日","日曜日"];
for(let i=0;i<7;i++)$("weeklyGrid").append(node("label",{},weekdays[i],node("textarea",{id:"weekly"+i,rows:5,placeholder:"08:00 = 21\n18:00 = null",spellcheck:"false","aria-label":weekdays[i]+"（時刻 = JSON値）"})));
function parseTransitions(value){
  return lines(value).map(line=>{
    const match=line.match(/^(\d\d:\d\d(?::\d\d)?)\s*=\s*(.+)$/);
    if(!match)throw new Error("時刻と値は 08:00 = 21 の形式で入力してください。");
    return {time:match[1],value:JSON.parse(match[2])};
  });
}
const transitionText=(items)=>(items||[]).map(t=>t.time.slice(0,8)+" = "+JSON.stringify(t.value)).join("\n");
function addException(value={date:"",priority:1,transitions:[]}){
  const row=node("div",{class:"exception-row"},
    node("label",{},"日付",node("input",{type:"date",value:value.date,"data-exception-date":"1",required:""})),
    node("label",{},"例外優先順位",node("input",{type:"number",min:1,max:16,value:value.priority,"data-exception-priority":"1",required:""})),
    node("label",{},"時刻 = JSON値",node("textarea",{rows:3,"data-exception-transitions":"1",spellcheck:"false"},transitionText(value.transitions))),
    node("button",{type:"button","data-remove-exception":"1"},"削除"));
  $("exceptionRows").append(row);
}
$("exceptionAdd").addEventListener("click",()=>addException());
$("exceptionRows").addEventListener("click",event=>{const button=event.target.closest("[data-remove-exception]");if(button)button.closest(".exception-row").remove();});
function plannerKind(){return $("plannerKind").value;}
function plannerReference(){return {address:$("plannerAddress").value.trim(),object_id:plannerKind()+","+Number($("plannerInstance").value)};}
function plannerDefinition(){
  const basic={instance:Number($("plannerInstance").value),name:$("plannerName").value};
  if(plannerKind()==="calendar")return {...basic,dates:lines($("calendarDates").value),ranges:lines($("calendarRanges").value).map(line=>{
    const values=line.split("/").map(v=>v.trim());if(values.length!==2)throw new Error("期間は 開始日 / 終了日 で指定してください。");return values;})};
  return {...basic,datatype:$("scheduleDatatype").value,default:JSON.parse($("scheduleDefault").value),
    start:$("scheduleStart").value,end:$("scheduleEnd").value,priority:Number($("schedulePriority").value),
    targets:lines($("scheduleTargets").value),weekly:weekdays.map((_,i)=>parseTransitions($("weekly"+i).value)),
    exceptions:[...$("exceptionRows").children].map(row=>({date:row.querySelector("[data-exception-date]").value,
      priority:Number(row.querySelector("[data-exception-priority]").value),transitions:parseTransitions(row.querySelector("[data-exception-transitions]").value)}))};
}
function fillPlanner(definition){
  $("plannerName").value=definition.name||plannerKind();
  $("plannerInstance").value=definition.instance;
  if(plannerKind()==="calendar"){
    $("calendarDates").value=(definition.dates||[]).join("\n");
    $("calendarRanges").value=(definition.ranges||[]).map(row=>row.join(" / ")).join("\n");
  }else{
    $("scheduleDatatype").value=definition.datatype||"real";$("scheduleDefault").value=JSON.stringify(definition.default);
    $("scheduleStart").value=definition.start;$("scheduleEnd").value=definition.end;$("schedulePriority").value=definition.priority;
    $("scheduleTargets").value=(definition.targets||[]).join("\n");
    weekdays.forEach((_,i)=>{$("weekly"+i).value=transitionText(definition.weekly[i]);});
    $("exceptionRows").replaceChildren();(definition.exceptions||[]).forEach(addException);
  }
  operations.plannerUnsupported=false;
}
$("plannerKind").addEventListener("change",()=>{
  $("scheduleEditor").hidden=plannerKind()!=="schedule";$("calendarEditor").hidden=plannerKind()!=="calendar";
  operations.plannerUnsupported=false;
});
$("plannerLoad").addEventListener("click",()=>{
  try{
    const profile=JSON.parse($("profileEditor").value);
    const item=(profile[plannerKind()+"s"]||[]).find(item=>item.instance===Number($("plannerInstance").value));
    if(!item)throw new Error("このInstanceはプロファイルにありません。新しい構成を入力して保存してください。");
    fillPlanner(item);notice("プロファイルの定義を読み込みました。");
  }catch(error){notice(error.message,true);}
});
const concreteDate=BACnetValueFormats.concreteDate;
function applyRemotePlanner(rows){
  const required=plannerKind()==="calendar"?["object-name","date-list"]:
    ["object-name","weekly-schedule","exception-schedule","schedule-default","effective-period","priority-for-writing","list-of-object-property-references"];
  const map=BACnetValueFormats.requiredProperties(rows,required);
  if(typeof map["object-name"]!=="string"||!map["object-name"].trim())throw new Error("取得したオブジェクト名が不正です。");
  let definition={instance:Number($("plannerInstance").value),name:map["object-name"]};
  if(plannerKind()==="calendar"){
    definition.dates=[];definition.ranges=[];
    if(!Array.isArray(map["date-list"]))throw new Error("Calendarの日付一覧を確認できません。");
    for(const entry of map["date-list"]){
      if(entry.date)definition.dates.push(concreteDate(entry.date));
      else if(entry["date-range"])definition.ranges.push([concreteDate(entry["date-range"]["start-date"]),concreteDate(entry["date-range"]["end-date"])]);
      else throw new Error("このCalendarのパターンはフォーム編集対象外です。JSON応答を確認してください。");
    }
  }else{
    const translate=items=>(items||[]).map(item=>{
      return {time:BACnetValueFormats.concreteTime(item.time),value:BACnetValueFormats.scheduleScalar(item.value)};
    });
    const rawDefault=map["schedule-default"],value=BACnetValueFormats.scheduleScalar(rawDefault);
    if(typeof value!=="number"&&typeof value!=="boolean")throw new Error("Scheduleの値型を確認してください。フォームで安全に変換できません。");
    definition={...definition,datatype:typeof rawDefault==="string"?"binary":typeof value==="boolean"?"boolean":$("scheduleDatatype").value,default:value,
      start:concreteDate(map["effective-period"]["start-date"]),end:concreteDate(map["effective-period"]["end-date"]),
      priority:map["priority-for-writing"],weekly:map["weekly-schedule"].map(day=>translate(day["day-schedule"])),
      targets:(map["list-of-object-property-references"]||[]).map(ref=>{
        if(ref["device-identifier"]||ref["property-identifier"]!=="present-value"||ref["property-array-index"]!==undefined)throw new Error("複合参照先はJSONプロパティ画面で編集してください。");
        return ref["object-identifier"];}),
      exceptions:(map["exception-schedule"]||[]).map(event=>{
        const date=event.period?.["calendar-entry"]?.date;
        if(!date)throw new Error("Calendar参照・期間例外はJSONプロパティ画面で編集してください。");
        return {date:concreteDate(date),priority:event["event-priority"],transitions:translate(event["list-of-time-values"])};})};
  }
  fillPlanner(definition);
}
$("plannerRead").addEventListener("click",()=>perform($("plannerRead"),"取得中…",async()=>{
  const kind=plannerKind(),reference=plannerReference();
  operations.plannerUnsupported=true;
  const response=await api("/api/"+kind+"/read","POST",reference);
  if(kind!==plannerKind()||JSON.stringify(reference)!==JSON.stringify(plannerReference()))throw new Error("取得中に対象が変更されました。対象を確認して再取得してください。");
  $("plannerResult").textContent=JSON.stringify(response.items,null,2);
  try{applyRemotePlanner(response.items);notice("取得した定義を編集フォームへ反映しました。数値の型指定も確認してください。");}
  catch(error){operations.plannerUnsupported=true;notice(error.message+" 取得結果は下部で確認できます。",true);}
}));
$("plannerSave").addEventListener("click",()=>perform($("plannerSave"),"保存中…",async()=>{
  if(state.status.phase==="running")throw new Error("構成の保存前に通信を停止してください。");
  if(operations.plannerUnsupported)throw new Error("不完全または未対応の取得結果は保存できません。構成から読み直してください。");
  const profile=JSON.parse($("profileEditor").value),definition=plannerDefinition(),key=plannerKind()+"s";
  profile[key]=(profile[key]||[]).filter(item=>item.instance!==definition.instance);profile[key].push(definition);
  await api("/api/profile/validate","POST",profile);
  if(!await confirmOperation("構成を保存",{object:plannerReference().object_id,definition},"保存"))return;
  const result=await api("/api/profile","PUT",{profile,expected_revision:state.revision,confirm:"SAVE"});
  state.profile=result.profile;state.revision=result.revision;profileText(result.profile);$("profileRevision").textContent="Revision "+result.revision;
  notice("定義を保存しました。通信開始時に反映されます。");
}));
$("plannerForm").addEventListener("submit",event=>{
  event.preventDefault();perform($("plannerWrite"),"確認中…",async()=>{
    if(operations.plannerUnsupported)throw new Error("未対応パターンを含む取得結果は、このフォームから上書きできません。");
    const request={...plannerReference(),definition:plannerDefinition(),confirm:"WRITE"};
    if(!await confirmOperation("Schedule / Calendar 書込み",request,"書込み"))return;
    const result=await api("/api/"+plannerKind()+"/write","POST",request);
    $("plannerResult").textContent=JSON.stringify(result,null,2);notice("機器から書込みの応答を受信しました。");
  });
});
async function alarmRead(next=false){
  const response=await api("/api/alarms/read","POST",{address:$("alarmAddress").value.trim(),after:next?operations.alarmCursor:null});
  operations.alarms=response.items;operations.alarmCursor=response.cursor;$("alarmNext").disabled=!response.more_events;
  const rows=[];
  for(const item of response.items){
    const transitions=item["acknowledged-transitions"]||[],times=item["event-timestamps"]||[];
    transitions.forEach((ack,index)=>{
      const current=item["event-state"],defaultState=index===2?"normal":index===1?"fault":(["normal","fault"].includes(current)?"offnormal":current);
      const choices=index===2?["normal"]:index===1?["fault"]:["offnormal","high-limit","low-limit","life-safety-alarm"];
      const select=node("select",{"aria-label":"確認するイベント状態","data-alarm-state":"1"},...choices.map(value=>node("option",{value},value)));
      select.value=defaultState;select.disabled=ack;
      const button=node("button",{"data-alarm":item["object-identifier"],"data-transition":index},ack?"確認済":"確認する");
      button.disabled=ack||!state.status.write_armed||state.identity.role==="viewer";
      rows.push(node("tr",{},node("td",{},item["object-identifier"]),node("td",{},node("span",{class:"badge "+(current==="normal"?"ok":"warning")},current)),
        node("td",{},select),node("td",{},BACnetValueFormats.timestampText(times[index])),node("td",{},button)));
    });
  }
  $("alarmRows").replaceChildren(...rows);$("alarmCount").textContent=response.items.length+"オブジェクト";$("alarmEmpty").hidden=response.items.length>0;
  $("alarmEmpty").textContent="未処理イベントはありません。";
}
$("alarmForm").addEventListener("submit",event=>{event.preventDefault();perform($("alarmRead"),"取得中…",()=>alarmRead());});
$("alarmNext").addEventListener("click",()=>perform($("alarmNext"),"取得中…",()=>alarmRead(true)));
$("alarmRows").addEventListener("click",event=>{
  const button=event.target.closest("[data-alarm]");if(!button)return;
  perform(button,"確認中…",async()=>{
    const item=operations.alarms.find(row=>row["object-identifier"]===button.dataset.alarm),index=Number(button.dataset.transition);
    const request={address:$("alarmAddress").value.trim(),object_id:button.dataset.alarm,state:button.closest("tr").querySelector("select").value,
      timestamp:item["event-timestamps"][index],source:$("alarmSource").value,process_id:1,confirm:"ACKNOWLEDGE"};
    if(!await confirmOperation("アラーム遷移の確認",request,"確認通知"))return;
    await api("/api/alarms/ack","POST",request);await alarmRead();notice("指定したイベント時刻の確認が受理されました。");
  });
});
$("historyMode").addEventListener("change",()=>{
  $("historyFirstLabel").hidden=$("historyMode").value==="time";$("historyDateLabel").hidden=$("historyMode").value!=="time";
});
async function readHistory(){
  const mode=$("historyMode").value,dateValue=$("historyDate").value.split("T");
  const request={address:$("historyAddress").value.trim(),object_id:$("historyObject").value.trim(),mode,
    first:Number($("historyFirst").value),count:Number($("historyCount").value)};
  if(mode==="time"){request.date=dateValue[0];request.time=dateValue[1];}
  const result=await api("/api/trend/read","POST",request);operations.history=result;
  $("historyRows").replaceChildren(...result.records.map((record,index)=>node("tr",{},
    node("td",{},result.first_sequence_number===null?request.first+index:result.first_sequence_number+index),
    node("td",{},BACnetValueFormats.timestampText(record.timestamp)),node("td",{},JSON.stringify(record["log-datum"])),node("td",{},textValue(record["status-flags"])))));
  $("historySummary").textContent=result.count+"件 / "+(result.more_items?"続きあり":"末尾");$("historyEmpty").hidden=result.count>0;
  $("historyNext").disabled=!result.more_items||mode==="time";
}
$("historyForm").addEventListener("submit",event=>{event.preventDefault();perform($("historyRead"),"取得中…",readHistory);});
$("historyNext").addEventListener("click",()=>perform($("historyNext"),"取得中…",async()=>{
  const direction=Number($("historyCount").value)>0?1:-1;
  $("historyFirst").value=Number($("historyFirst").value)+direction*(operations.history?.count||0);await readHistory();
}));
$("historyExport").addEventListener("click",()=>download("bacnet-trend.json",operations.history||{}));
async function readFile(){
  const result=await api("/api/files/read","POST",{address:$("fileAddress").value.trim(),object_id:$("fileObject").value.trim(),mode:$("fileMode").value,start:Number($("fileStart").value),count:Number($("fileCount").value)});
  operations.file=result;$("fileSummary").textContent="開始 "+result.start+" / "+result.count+"バイト・件 / "+(result.eof?"EOF":"続きあり");
  $("fileResult").textContent=result.text??JSON.stringify(result.records_hex,null,2);$("fileNext").disabled=result.eof;
}
$("fileForm").addEventListener("submit",event=>{event.preventDefault();perform($("fileRead"),"取得中…",readFile);});
$("fileNext").addEventListener("click",()=>perform($("fileNext"),"取得中…",async()=>{
  $("fileStart").value=operations.file.next_position??operations.file.start+operations.file.count;await readFile();
}));
$("fileExport").addEventListener("click",()=>download("bacnet-file-result.json",operations.file||{}));
$("fileWriteForm").addEventListener("submit",event=>{
  event.preventDefault();perform($("fileWrite"),"確認中…",async()=>{
    const value=$("fileWriteData").value,hex=$("fileEncoding").value==="hex"?value.replace(/\s/g,""):[...new TextEncoder().encode(value)].map(b=>b.toString(16).padStart(2,"0")).join("");
    if(hex.length>8192)throw new Error("1回の書込みは4096バイト以下にしてください。");
    const request={address:$("fileAddress").value.trim(),object_id:$("fileObject").value.trim(),start:Number($("fileWriteStart").value),data_hex:hex,confirm:"WRITE"};
    if(!await confirmOperation("AtomicWriteFile",{address:request.address,object:request.object_id,start:request.start,bytes:hex.length/2},"書込み"))return;
    await api("/api/files/write","POST",request);notice("ファイル書込みが受理されました。");await readFile();
  });
});
$("auditVerify").addEventListener("click",()=>perform($("auditVerify"),"検証中…",async()=>{
  const result=await api("/api/audit/verify");$("integrityResult").textContent=JSON.stringify(result,null,2);
}));
$("snapshotExport").addEventListener("click",()=>perform($("snapshotExport"),"取得中…",async()=>{
  const source=await api("/api/backup/export","GET",undefined,"text");
  BACnetSnapshotTransport.inspect(source);
  downloadText("bacnet-snapshot.json",source);
}));
$("snapshotFile").addEventListener("change",async()=>{
  const generation=++operations.snapshotGeneration;
  operations.snapshot=null;
  const file=$("snapshotFile").files[0];if(!file)return;
  try{
    if(file.size>24*1024*1024)throw new Error("バックアップは24 MiB以下にしてください。");
    const source=await file.text();
    const metadata=BACnetSnapshotTransport.inspect(source);
    if(generation!==operations.snapshotGeneration)return;
    operations.snapshot=Object.freeze({source,...metadata});
    notice("復元ファイルを読み込みました: "+file.name);
  }catch(error){if(generation===operations.snapshotGeneration){operations.snapshot=null;notice(error.message,true);}}
});
$("snapshotRestore").addEventListener("click",()=>perform($("snapshotRestore"),"確認中…",async()=>{
  const snapshot=operations.snapshot;
  if(!snapshot)throw new Error("復元するファイルを選択し、読込み完了を確認してください。");
  if(state.status.phase==="running")throw new Error("復元前に通信を停止してください。");
  if(!await confirmOperation("保存データを復元",{sha256:snapshot.sha256,replace:"設定・ファイル・トレンドを置き換えます。監査履歴・認証情報は置き換えません。"},"復元"))return;
  const latest=await api("/api/profile");
  const body=new Blob([BACnetSnapshotTransport.restoreBody(snapshot.source,latest.revision)],{type:"application/json"});
  const result=await api("/api/backup/restore","POST",body);
  $("integrityResult").textContent=JSON.stringify(result,null,2);await loadProfile();await refreshStatus();notice("バックアップを復元しました。");
}));
async function certificateMetadata(){
  const data=await api("/api/certificates");$("certificateRequest").value=data.pending_csr||"";
  $("certificateMetadata").textContent=JSON.stringify({...data,pending_csr:data.pending_csr?"作成済み":"なし"},null,2);
}
$("certificateRefresh").addEventListener("click",()=>perform($("certificateRefresh"),"取得中…",certificateMetadata));
$("certificateCsr").addEventListener("click",()=>perform($("certificateCsr"),"作成中…",async()=>{
  const result=await api("/api/certificates/csr","POST",{});$("certificateRequest").value=result.csr_pem;await certificateMetadata();notice("CSRを作成しました。秘密鍵はサーバーから出力されません。");
}));
$("certificateForm").addEventListener("submit",event=>{
  event.preventDefault();perform($("certificateActivate"),"確認中…",async()=>{
    if(!await confirmOperation("運用証明書を切替","保留中CSRの鍵と一致する署名済み証明書を有効化します。通信停止中のみ実行できます。","有効化"))return;
    await api("/api/certificates/activate","POST",{certificate_pem:$("certificatePem").value,issuers_pem:$("certificateIssuers").value,confirm:"ACTIVATE"});
    await certificateMetadata();notice("証明書を有効化しました。");
  });
});
document.addEventListener("workbench-ready",()=>{
  const address=state.status.role==="server"?state.status.network.address.replace(/\/\d+(?=:|$)/,""):"127.0.0.1:47808";
  for(const id of ["alarmAddress","plannerAddress","historyAddress","fileAddress"])$(id).value=address;
  $("alarmSource").value=state.identity.user||"Operator";
});
