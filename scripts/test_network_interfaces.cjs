"use strict";
// Exercise the real form functions and event handlers without a network or dependencies.
async function checkNetworkInterfaces(source,draftSource){
  let checks=0;
  const equal=(actual,expected,message)=>{checks++;if(actual!==expected)throw Error(message+": "+JSON.stringify(actual)+" !== "+JSON.stringify(expected));};
  const interfaces=[
    {name:"lo",address:"127.0.0.1",prefix:8,family:"ipv4",loopback:true},
    {name:"eth0",address:"192.0.2.10",prefix:24,family:"ipv4",loopback:false},
    {name:"eth0",address:"192.0.2.11",prefix:24,family:"ipv4",loopback:false},
    {name:"vpn0",address:"10.20.0.2",prefix:16,family:"ipv4",loopback:false},
    {name:"lo",address:"::1",prefix:128,family:"ipv6",loopback:true},
    {name:"eth0",address:"2001:db8::10",prefix:64,family:"ipv6",loopback:false},
    {name:"vpn0",address:"fe80::2",prefix:64,family:"ipv6",loopback:false},
  ];
  function fixture(server=false){
    const elements=new Map();
    const $=id=>{
      if(!elements.has(id)){
        let value="";
        elements.set(id,{id,options:[],handlers:{},fields:[],checked:false,disabled:false,readOnly:false,type:"text",
          get value(){return value;},set value(v){value=String(v);if(id==="networkInterface"&&!this.options.some(x=>x.value===value))value="";},
          addEventListener(type,fn){(this.handlers[type]??=[]).push(fn);},
          dispatch(type){for(const fn of this.handlers[type]||[])fn({target:this,preventDefault(){}});},
          replaceChildren(...children){this.options=children;if(id==="networkInterface")value=children[0]?.value||"";},
          querySelectorAll(){return this.fields;}});
      }return elements.get(id);
    };
    const document={addEventListener(){}},window={addEventListener(){}};
    const state={kind:server?"server":"client",view:"connections",initialized:true,revision:7},storage=new Map();
    const network={transport:"ipv4",address:"192.0.2.10/24:49001",mode:"normal",network_number:0,timeout_seconds:2,
      allow_broadcast:false,bbmd_address:null,foreign_ttl:60,bbmd_peers:[],allowed_networks:[],secure_connect:null,mstp:null,ipv6_interface:null};
    let form;
    form=new Function("$","document","node","isServer","location","structuredClone","crypto","window","state","sessionStorage","api","showView","notice",source+"\n"+draftSource+
      "\nreturn {networkUI,fillNetwork,readNetworkForm,networkKind,applyNetworkInterface,chooseNetworkInterface,networkPort,applyFields,openConnectionEditor,draftState,saveDrafts,saveDraft,restoreDrafts,forgetDraft};")(
      $,document,(tag,attrs,text)=>({...attrs,textContent:text}),()=>server,{origin:"http://localhost"},x=>JSON.parse(JSON.stringify(x)),{randomUUID:()=>"test-uuid"},
      window,state,{getItem:k=>storage.get(k)||null,setItem:(k,v)=>storage.set(k,v),removeItem:k=>storage.delete(k)},
      async()=>({network,revision:7,interfaces}),
      view=>{form.saveDrafts();state.view=view;},()=>{});
    const fill=(extra={},rows=interfaces)=>form.fillNetwork({network:{...network,...extra},revision:7,interfaces:rows});
    fill();
    $("view-connection-edit").fields=["networkTransport","networkInterface","networkAddress","networkMode","destinationName","destinationAddress","destinationInstance"].map($);
    return {$,form,fill,state,storage,applyFields:form.applyFields};
  }
  {
    const {$,form,fill}=fixture();
    equal($("networkInterface").value,"eth0|192.0.2.10","saved NIC inferred on load");
    equal($("networkAddress").value,"192.0.2.10/24:49001","saved address and port retained");
    $("networkInterface").value="vpn0|10.20.0.2";$("networkInterface").dispatch("change");
    equal($("networkAddress").value,"10.20.0.2/16:49001","NIC switch fills IPv4 and prefix");
    equal(form.networkUI.dirty,true,"NIC switch marks draft dirty");
    equal($("networkRevision").textContent,"未保存 · r7","NIC switch updates state");
    $("networkInterface").value="eth0|192.0.2.11";$("networkInterface").dispatch("change");
    equal($("networkAddress").value,"192.0.2.11/24:49001","second address on same NIC");
    $("networkMode").value="foreign";$("networkMode").dispatch("change");
    equal($("networkInterface").value,"eth0|192.0.2.11","mode rerender retains selected address");
    $("networkAddress").value="192.0.2.11/24:49002";$("networkAddress").dispatch("input");
    equal($("networkInterface").value,"eth0|192.0.2.11","port edit retains NIC");
    equal(form.readNetworkForm().address,"192.0.2.11/24:49002","submission uses selected NIC and port");
    $("networkAddress").value="192.0.2.11/24:";$("networkAddress").dispatch("input");
    equal($("networkInterface").value,"eth0|192.0.2.11","partially edited port retains NIC");
    $("networkAddress").value="192.0.2.11/24:invalid";$("networkAddress").dispatch("input");
    equal(form.readNetworkForm().address,"192.0.2.11/24:invalid","invalid port reaches validation rather than silently defaulting");
    $("networkAddress").value="127.0.0.2:49003";$("networkAddress").dispatch("input");
    equal($("networkInterface").value,"manual","explicit IP edit switches to manual");
    equal(form.readNetworkForm().address,"127.0.0.2:49003","manual IP never overwritten");
    fill({address:"192.0.2.10/32:49004"});
    equal($("networkInterface").value,"manual","custom saved prefix remains manual");
    equal(form.readNetworkForm().address,"192.0.2.10/32:49004","custom prefix preserved");
    fill({address:"127.0.0.1:49005"});
    equal($("networkInterface").value,"lo|127.0.0.1","saved loopback matched rather than replaced by LAN");
    equal(form.readNetworkForm().address,"127.0.0.1:49005","editing another field preserves the exact saved bind");
    $("networkAddress").value="127.0.0.1:49006";$("networkAddress").dispatch("input");
    equal($("networkInterface").value,"lo|127.0.0.1","port-only edit on saved address retains NIC");
  }
  {
    const {$,form,fill}=fixture(true);
    $("networkTransport").value="ipv6";$("networkTransport").dispatch("change");
    equal($("networkInterface").value,"eth0|2001:db8::10","transport change retains NIC name");
    equal($("networkAddress").value,"[2001:db8::10]:49001","IPv6 automatic address with custom port");
    equal(form.readNetworkForm().ipv6_interface,"eth0","IPv6 interface submitted");
    $("networkInterface").value="vpn0|fe80::2";$("networkInterface").dispatch("change");
    equal($("networkAddress").value,"[fe80::2]:49001","link-local IPv6 formatting");
    equal(form.readNetworkForm().ipv6_interface,"vpn0","link-local scope submitted");
    $("networkTransport").value="ipv4";$("networkTransport").dispatch("change");
    equal($("networkAddress").value,"10.20.0.2/16:49001","IPv4 return selects same NIC and port");
    fill({address:"192.0.2.10"});form.applyNetworkInterface();
    equal($("networkAddress").value,"192.0.2.10/24:47808","server fallback port");
    fill({address:"0.0.0.0:47808"});form.chooseNetworkInterface();
    equal($("networkAddress").value,"192.0.2.10/24:47808","default prefers LAN over loopback");
    fill({},interfaces.filter(x=>x.family==="ipv4"));
    $("networkTransport").value="ipv6";$("networkTransport").dispatch("change");
    equal($("networkAddress").value,"","no address of selected family does not reuse IPv4");
    equal($("networkInterface").value,"manual","no NIC explicitly requires manual input");
  }
  {
    const {$,form,fill,applyFields}=fixture();
    fill({address:"192.0.2.10"});form.applyNetworkInterface();
    equal($("networkAddress").value,"192.0.2.10/24:47809","client fallback port");
    applyFields("connection-edit",{networkTransport:"ipv4",networkInterface:"vpn0|10.20.0.2",networkAddress:"192.0.2.10/24:49009"});
    equal($("networkAddress").value,"10.20.0.2/16:49009","restored NIC overrides stale draft IP and retains port");
    equal($("networkInterface").value,"vpn0|10.20.0.2","restored NIC selected");
    applyFields("connection-edit",{networkTransport:"ipv6",networkInterface:"eth0|2001:db8::10",networkAddress:"[::1]:49010"});
    equal($("networkAddress").value,"[2001:db8::10]:49010","IPv6 draft rehydration");
    applyFields("connection-edit",{networkTransport:"ipv4",networkInterface:"gone|192.0.2.200",networkAddress:"192.0.2.200/24:49011"});
    equal($("networkAddress").value,"","removed draft NIC does not leave stale IP");
    applyFields("connection-edit",{networkTransport:"ipv4",networkInterface:"manual",networkAddress:"127.0.0.2:49012"});
    equal($("networkAddress").value,"127.0.0.2:49012","manual draft survives");
    $("networkTransport").value="mstp";$("networkTransport").dispatch("change");
    equal($("networkAddress").value,"2","MS/TP not replaced by IP");
    $("networkTransport").value="sc";$("networkTransport").dispatch("change");
    equal($("networkAddress").value,"0x020000000001","SC not replaced by IP");
  }
  {
    const {$,form,state,storage}=fixture();
    form.networkUI.destinations=["one","two"].map(id=>({id,name:id,address:"198.51.100.10",instance:123,network:JSON.parse(JSON.stringify(form.networkUI.document))}));
    await form.openConnectionEditor("one");
    $("networkInterface").value="vpn0|10.20.0.2";$("networkInterface").dispatch("change");
    form.draftState.dirty.add("connection-edit");form.saveDraft("connection-edit");
    form.saveDrafts();state.view="connections";
    await form.openConnectionEditor("one");
    equal($("networkInterface").value,"vpn0|10.20.0.2","completed editor navigation restores NIC");
    equal($("networkAddress").value,"10.20.0.2/16:49001","navigation cannot overwrite draft before restoring it");
    equal($("networkRevision").textContent,"未保存 · r7","restored draft visibly remains unsaved");
    equal(form.networkUI.dirty,true,"restored draft dirty state");
    equal(JSON.parse(storage.get("bacnet.connection.draft:client:one")).fields.networkInterface,"vpn0|10.20.0.2","stored draft retains NIC");
    await form.openConnectionEditor("two");
    equal($("networkAddress").value,"192.0.2.10/24:49001","another connection does not inherit previous draft");
    equal($("destinationName").value,"two","another connection retains its identity");
    await form.openConnectionEditor("one");
    equal($("networkAddress").value,"10.20.0.2/16:49001","return to prior connection restores its own NIC");
    form.forgetDraft("connection-edit");await form.openConnectionEditor("one",false);
    equal($("networkInterface").value,"eth0|192.0.2.10","reload deliberately restores saved NIC");
    equal($("networkRevision").textContent,"保存済み · r7","reload clears draft state");
  }
  return checks;
}

const fs=require("node:fs");
checkNetworkInterfaces(fs.readFileSync("workbench/static/connections.js","utf8"),fs.readFileSync("workbench/static/drafts.js","utf8"))
  .then(checks=>console.log("NIC autofill checks passed: "+checks))
  .catch(error=>{console.error(error);process.exitCode=1;});
