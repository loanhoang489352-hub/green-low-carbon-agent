// Actual recovery functions and helpers, minimal native DOM; no browser/provider.
const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm'),path=require('node:path');
const [scenario,root]=process.argv.slice(2),html=fs.readFileSync(path.join(root,'web/index.html'),'utf8');
const api=require(path.join(root,'web/chat-commands.js'));
const source=html.slice(html.indexOf('        let _isSending = false;'),html.indexOf('        async function getChatTransport('));
const elements=new Map(),calls=[];let next=0;
const element=()=>({hidden:false,disabled:false,textContent:'',value:'',style:{},classList:{add(){},remove(){}},replaceChildren(){}});
const document={getElementById(id){if(!elements.has(id))elements.set(id,element());return elements.get(id);}};
const storage={value:null,getItem(){return this.value},setItem(k,v){this.value=v},removeItem(){this.value=null}};
const context={AbortController,DOMException,setTimeout,clearTimeout,document,console,
 window:{ChatCommands:{...api,create(){return api.create({storage,crypto:{getRandomValues(v){v.fill(++next);return v}}})}}},
 getAuthHeaders(){return {Authorization:'Bearer synthetic'}},clearAuthSession(){},renderGuestStatus(){},renderAuthRecovery(){},
 showFeedbackToast(){},openConversation:async()=>true,getChatTransport:async()=>{},sendMessage(){assert.fail('business replay')},};
vm.createContext(context);const run=s=>vm.runInContext(s,context);
run(`let accountId='account',userId='synthetic-a',sessionId='token',identityEpoch=1,_authRecovery=null;`+source);
run(`const handle=_commandClient.begin(commandOwner(),{message:'synthetic-private'});_commandClient.markSubmitted(handle,commandOwner());renderCommandRecovery();`);
const commandId=run('handle.commandId'),ref={schema_version:1,command_id:commandId,job_id:'b'.repeat(32)};
const pending={status:'pending',admission_cancel_ref:ref,admission_cancellation_requested:false};
const receipt={ok:true,command_id:commandId,job_id:ref.job_id,admission_status:'accepted',request_status:'requested',
 cancellation_requested:true,cancellation_mode:'before_command_claim',underlying_calls_stopped:null,committed_artifacts_rolled_back:false};
const copy=x=>JSON.parse(JSON.stringify(x));let reply=async()=>pending;
context.fetch=async(url,options={})=>{calls.push({url,options});const v=await reply(url,options);if(v instanceof Error)throw v;
 return {ok:(v.http||200)<400,status:v.http||200,json:async()=>copy(v.data||v)}};
const button=()=>document.getElementById('command-cancel-button'),text=()=>document.getElementById('command-recovery-text').textContent;
const posts=()=>calls.filter(c=>c.options.method==='POST');
async function main(){
 if(scenario==='old_helper')delete context.window.ChatCommands.admissionCancelReference;
 if(scenario==='foreign_command')reply=async()=>({...pending,admission_cancel_ref:{...ref,command_id:'c'.repeat(32)}});
 await run('recoverLastCommand()');assert.equal(posts().length,0);
 if(['old_helper','foreign_command'].includes(scenario)){assert(button().hidden);return;}
 assert.equal(button().hidden,false);
 if(['requested','acknowledged','transitioned','not_pending'].includes(scenario)){
  reply=async(url,o)=>o.method==='POST'?{...receipt,request_status:scenario,
    admission_status:scenario==='acknowledged'?'cancelled':scenario==='not_pending'?'done':'accepted'}:pending;
  await run('cancelRecoveredRun()');assert.equal(posts().length,1);
  assert.equal(posts()[0].url,'/api/agent/admission/cancel');
  assert.deepEqual(JSON.parse(posts()[0].options.body),{command_id:commandId,job_id:ref.job_id});
  assert(text().includes(scenario==='requested'?'等待执行边界':scenario==='acknowledged'?'已确认取消':scenario==='transitioned'?'已进入执行':'已结束'));
 }else if(['already_requested','changed','malformed','canonical_handoff'].includes(scenario)){
  reply=async()=>scenario==='already_requested'?{...pending,admission_cancellation_requested:true}:
    scenario==='changed'?{...pending,admission_cancel_ref:{...ref,job_id:'c'.repeat(32)}}:
    scenario==='malformed'?{...pending,admission_cancel_ref:{...ref,extra:'unsafe'}}:
    {status:'pending',cancel_ref:{schema_version:1,conversation_id:'chat',run_id:'d'.repeat(32)},cancellation_requested:false};
  await run('cancelRecoveredRun()');assert.equal(posts().length,0);
  if(scenario==='canonical_handoff')assert.equal(run('_commandCancelTarget.kind'),'run');
 }else if(scenario==='double_click'){
  let resolve;const wait=new Promise(r=>resolve=r);reply=async(url,o)=>{if(o.method==='POST')return receipt;await wait;return pending};
  const a=run('cancelRecoveredRun()'),b=run('cancelRecoveredRun()');resolve();await Promise.all([a,b]);assert.equal(posts().length,1);
 }else if(['lost_post','bad_receipt'].includes(scenario)){
  reply=async(url,o)=>o.method==='POST'?(scenario==='lost_post'?new Error('lost'):{...receipt,underlying_calls_stopped:true}):pending;
  await run('cancelRecoveredRun()');assert.equal(posts().length,1);assert(text().includes('回执'));
  await run('cancelRecoveredRun()');assert.equal(posts().length,1);
 }else if(scenario==='identity_change'){
  reply=async()=>{run("identityEpoch++;sessionId='other';renderCommandRecovery()");return pending};
  await run('cancelRecoveredRun()');assert.equal(posts().length,0);
 }else if(scenario==='validators'){
  assert.equal(api.admissionCancelReference({...ref,extra:true}),null);
  assert.equal(api.admissionCancelReference({...ref,job_id:'../bad'}),null);
  assert.equal(api.sameAdmissionCancelReference(ref,{...ref,command_id:'d'.repeat(32)}),false);
  for(const patch of [{job_id:'d'.repeat(32)},{cancellation_mode:'kill'},{underlying_calls_stopped:true},
    {committed_artifacts_rolled_back:true},{request_status:'requested',cancellation_requested:false}]){
   assert.equal(api.admissionCancellationOutcome({...receipt,...patch},ref),null);
  }
 }
 assert(calls.every(c=>c.options.cache==='no-store'));
 const saved=JSON.parse(storage.value);assert.deepEqual(Object.keys(saved).sort(),['command_id','owner_id','schema_version']);
 assert(!storage.value.includes('job_id')&&!storage.value.includes('synthetic-private'));
}
main().catch(error=>{console.error(error);process.exitCode=1});
