// Exact product recovery/trace functions in a pure VM; no browser or network.
const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm'),path=require('node:path');
const [scenario,root]=process.argv.slice(2),html=fs.readFileSync(path.join(root,'web/index.html'),'utf8');
const api=require(path.join(root,'web/chat-commands.js'));
const extract=(start,end)=>{const a=html.indexOf(start),b=html.indexOf(end,a);assert(a>=0&&b>a);return html.slice(a,b)};
async function main(){
 if(scenario==='cancel'){
  const ref={schema_version:1,conversation_id:'chat-a',run_id:'synthetic-run'};
  const value={ok:true,...ref,request_status:'not_running',run_status:'waiting_user',cancellation_requested:false,
   underlying_calls_stopped:null,committed_artifacts_rolled_back:false};
  assert.equal(api.cancellationOutcome(value,ref),'not_running');
  assert.equal(api.cancellationOutcome({...value,run_status:'synthetic-unknown'},ref),null);
  console.log('PASS '+scenario);return;
 }
 if(scenario==='trace'){
  const context={traceDetailText(){return ''},traceDurationText(){return ''},escapeHtml:v=>String(v)};
  vm.createContext(context);vm.runInContext(extract('        function traceRowContent(', '        // P6.S.23:'),context);
  const rendered=vm.runInContext("traceRowContent({label:'合成澄清',status:'waiting_user'})",context);
  assert(rendered.includes('等待补充')&&!rendered.includes('已完成'));console.log('PASS '+scenario);return;
 }
 const handle=Object.freeze({commandId:'a'.repeat(32),owner:'synthetic-a'}),calls=[],messages=[];
 const state=['done','partial','waiting_user','pending'].includes(scenario)?scenario:'waiting_user';
 const data={schema_version:1,status:state,conversation_id:'chat-a',result:scenario==='missing'?null:{message:'合成问题'}};
 let context;
 context={AbortController,setTimeout(){return 1},clearTimeout(){},document:{getElementById(){return {disabled:false}}},
  _isSending:false,_commandRecovering:false,_commandRetryAllowed:false,_commandRecoveryController:null,sessionId:'synthetic-token',
  identityEpoch:1,_commandsVersion:1,commandOwner(){return 'synthetic-a'},getAuthHeaders(){return {}},
  _commandClient:{current(){return handle},isCurrent(){return true},body(){throw Error('request body read')},settle(h,o){assert.equal(h,handle);assert.equal(o,'synthetic-a');calls.push('settle')}},
  async fetch(url,options){calls.push(options.method||'GET');assert.equal(options.cache,'no-store');assert(url.startsWith('/api/chat/commands/'));
   if(scenario==='foreign')context.identityEpoch++;return {status:200,json:async()=>data}},
  async chatResponseOrError(response){return response},async openConversation(cid,a,b){assert.equal(cid,'chat-a');assert.equal(a,false);assert.equal(b,true);calls.push('open');return true},
  renderCommandRecovery(text){messages.push(text||'')},showFeedbackToast(){calls.push('toast')},
  sendMessage(){throw Error('business replay')},getChatTransport(){throw Error('transport renegotiation')}};
 vm.createContext(context);vm.runInContext(extract('        async function recoverLastCommand(', '        async function cancelRecoveredAdmission('),context);
 await vm.runInContext('recoverLastCommand()',context);
 assert.equal(context._commandRecovering,false);assert.equal(calls.filter(x=>x==='GET').length,1);
 if(['done','partial','waiting_user'].includes(scenario)){
  assert.deepEqual(calls,['GET','open','settle','toast']);assert(!messages.some(x=>x.includes('尚未取得完成回执')));
 }else{assert(!calls.includes('open')&&!calls.includes('settle'));}
 if(scenario==='pending')assert(messages.some(x=>x.includes('尚未取得完成回执')));
 if(scenario==='missing')assert(messages.some(x=>x.includes('不可恢复')));
 console.log('PASS '+scenario);
}
main().catch(error=>{console.error(error);process.exitCode=1});
