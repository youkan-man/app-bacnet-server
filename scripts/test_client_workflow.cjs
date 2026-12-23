"use strict";
const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const workflow=fs.readFileSync('workbench/static/client_workflow.js','utf8');
const app=fs.readFileSync('workbench/static/app.js','utf8'),ops=fs.readFileSync('workbench/static/operations.js','utf8');
function fixture(){
 const elements=new Map(),requests=[],pending=[];
 const $=id=>{if(!elements.has(id))elements.set(id,{value:'',textContent:'',hidden:false,disabled:false,checked:false,dataset:{},handlers:{},options:{},children:[],
   addEventListener(type,fn){(this.handlers[type]??=[]).push(fn);},dispatchEvent(e){for(const f of this.handlers[e.type]||[])f(e);},
   querySelector(){return this.options;},querySelectorAll(){return [];},replaceChildren(...items){this.children=items;},focus(){this.focused=true;}});return elements.get(id);};
 const target={id:'target-a',name:'Device A',instance:100001,address:'192.0.2.10',transport:'ipv4'};
 const context={console,Promise,Map,Set,Array,JSON,Object,String,Number,Event,$,requests,pending,
   state:{kind:'client',view:'files',status:{phase:'running',transport_ready:true,device:{name:'local'}},selected:{identifier:'analog-output,1',address:target.address},readGeneration:0,valueRevision:0,objects:[],catalog:null,page:0},
   contextState:{target,targetId:target.id,switching:false},dialogState:{view:null,base:null},networkUI:{},operations:{file:null,history:null,plannerUnsupported:false},
   window:{scrollY:100,scrollTo(){}},isServer:()=>false,targetAddress:()=>context.contextState.target.address,contextBusy:()=>false,
   api:async(path,method,body)=>{requests.push({path,method,body});return new Promise(resolve=>pending.push(resolve));},
   draftState:{dirty:new Set()},saveDraft:()=>{},showView:view=>{context.state.view=view;},notice:()=>{},renderObjects:()=>{},
   closeWorkspaceModal:()=>{context.dialogState.view=null;},perform:async(button,label,action)=>action(),browseRemote:async()=>{},
   BACnetValueFormats:{timestampText:()=>''},node:(...args)=>args,textValue:String};
 vm.createContext(context);vm.runInContext(workflow,context);
 vm.runInContext(app.slice(app.indexOf('function readRequest()'),app.indexOf('$("readForm").addEventListener')),context);
 vm.runInContext(ops.slice(ops.indexOf('async function readFile()'),ops.indexOf('$("fileForm").addEventListener')),context);
 vm.runInContext(ops.slice(ops.indexOf('async function readHistory()'),ops.indexOf('$("historyForm").addEventListener')),context);
 $('propertyId').value='present-value';$('fileObject').value='file,2';$('fileMode').value='stream';$('fileStart').value='0';$('fileCount').value='5';
 $('historyObject').value='trend-log,2';$('historyMode').value='position';$('historyFirst').value='1';$('historyCount').value='2';
 return {$,context,requests,pending,run:code=>vm.runInContext(code,context)};
}
(async()=>{
 let n=0;const eq=(a,b)=>{assert.deepEqual(a,b);n++;};
 {
  const {$,run,pending,context}=fixture();const read=run('readSelected()');$('propertyId').value='object-name';pending.shift()({value:21});await read;
  eq($('readResult').textContent,'');eq($('writeValue').value,'');
  $('propertyId').value='present-value';const next=run('readSelected()');$('writeValue').value='26';context.state.valueRevision++;
  pending.shift()({value:21});await next;eq($('writeValue').value,'26');eq($('readResult').textContent,'21');
 }
 {
  const {$,run,pending,context}=fixture();let read=run('readFile()');$('fileObject').value='file,99';$('fileObject').dispatchEvent(new Event('input'));
  pending.shift()({text:'old',eof:false,count:3,start:0});await read;eq(context.operations.file,null);eq($('fileExport').disabled,true);eq($('fileResult').textContent,'未取得');
  $('fileObject').value='file,2';read=run('readFile()');pending.shift()({text:'new',eof:false,count:3,start:0});await read;
  eq(context.operations.file.source.object_id,'file,2');eq(context.operations.file.source.address,'192.0.2.10');eq($('fileExport').disabled,false);
  $('fileMode').dispatchEvent(new Event('change'));eq($('fileNext').disabled,true);eq($('fileExport').disabled,true);
 }
 {
  const {$,run,pending,context}=fixture();let read=run('readHistory()');$('historyObject').value='trend-log,99';$('historyObject').dispatchEvent(new Event('input'));
  pending.shift()({records:[],count:0,more_items:false});await read;eq(context.operations.history,null);eq($('historyExport').disabled,true);
 }
 {
  const {$,run,context,requests}=fixture();run('openObjectTask("subscriptions",state.selected)');
  eq($('covObject').value,'analog-output,1');eq(context.state.view,'subscriptions');eq(requests.length,0);eq($('clientTaskReturn').hidden,false);
  eq(run('objectTaskActions("schedule,2")[0].view'),'planner');eq(run('objectTaskActions("file,2")[0].view'),'files');
  eq(run('objectTaskActions("trend-log,2")[0].view'),'history');eq(run('objectTaskActions("device,1").length'),0);
 }
 {
  const {$,run,context}=fixture();context.contextState.target=null;run('renderClientWorkflow()');
  eq($('fileRead').disabled,true);eq($('clientTaskRecover').hidden,false);eq($('clientTaskRecover').textContent,'機器を選ぶ');
  context.contextState.target={name:'Machine',address:'192.0.2.1',instance:4};context.state.status.phase='stopped';run('renderClientWorkflow()');eq($('clientTaskRecover').textContent,'通信開始');
  context.state.view='profile';run('renderClientWorkflow()');eq($('clientTaskIdentity').textContent,'このクライアント自身の設定・データ');
  context.dialogState.view='object-detail';run('renderClientWorkflow()');assert($('dialogTarget').textContent.includes('Device 4'));n++;
  context.state.catalog={objects:[{name:'analog-input',properties:[{name:'object-name'},{name:'present-value'}]}]};
  eq(Array.from(run('primaryProperties("analog-input,1")')),['object-name','present-value']);
  context.contextState.target={name:'Device 4',instance:4,address:'192.0.2.1'};
  eq(run('clientTargetText()'),'対象: Device 4 · 192.0.2.1');
  context.contextState.target.name='Main AHU';
  eq(run('clientTargetText()'),'対象: Main AHU · Device 4 · 192.0.2.1');
 }
 console.log('Client workflow checks passed: '+n);
})().catch(e=>{console.error(e);process.exitCode=1;});
