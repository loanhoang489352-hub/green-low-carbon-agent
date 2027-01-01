// Native functions and minimal DOM, not a real browser/layout or provider test.
const assert=require('assert/strict'), fs=require('fs'),vm=require('vm'),path=require('path');
const [scenario,root]=process.argv.slice(2),html=fs.readFileSync(path.join(root,'web/index.html'),'utf8');
const api=require(path.join(root,'web/chat-commands.js'));
const source=html.slice(html.indexOf('        let _isSending = false;'),html.indexOf('        async function getChatTransport('));
const reset=html.slice(html.indexOf('        function resetIdentityViews()'),html.indexOf('        function stableMessageId('));
const elements=new Map(),calls=[];let next=0,authClears=0;
function element(){return {hidden:false,disabled:false,textContent:'',value:'',style:{},classList:{add(){},remove(){}},replaceChildren(){}};}
const document={getElementById(id){if(!elements.has(id))elements.set(id,element());return elements.get(id);},querySelector(){return null;},querySelectorAll(){return [];}};
const storage={value:null,setItem(k,v){this.value=v},getItem(){return this.value},removeItem(){this.value=null}};
const context={console,AbortController,DOMException,setTimeout,clearTimeout,document,
  window:{ChatCommands:{...api,create(){return api.create({storage,crypto:{getRandomValues(v){v.fill(++next);return v;}}})}}},
  clearAuthSession(){authClears++;},getAuthHeaders(){return {Authorization:'Bearer synthetic-token'};},
  _resetCompanyPanel(){},persistConversationId(){},renderGuestStatus(){},renderAuthRecovery(){},showFeedbackToast(){},openConversation:async()=>true,
  getChatTransport:async()=>{},sendMessage(){assert.fail('cancellation replayed business');},
  setSendButtonLoading(){},setStopButtonVisible(){},removeTypingIndicator(){},hideHistoryPanel(){},
  hideOnboardingModal(){},renderProfileGuestGate(){},updateStats(){}};
vm.createContext(context);
const run=s=>vm.runInContext(s,context);
run(`let accountId='account',userId='synthetic-a',sessionId='token-a',identityEpoch=1,
  _authRecovery=null,historyRequestVersion=0,profileRequestVersion=0,profileRevision=null,
  _activeController=null,lastSentQuickMessage=null,conversationId=null,_forceNewConversation=false,
  isRegistered=true,messageCount=0;`+source+reset);
run(`const handle=_commandClient.begin(commandOwner(),{message:'synthetic-private'});
  _commandClient.markSubmitted(handle,commandOwner());renderCommandRecovery();`);
const ref={schema_version:1,conversation_id:'chat-a',run_id:'b'.repeat(32)};
const pending={status:'pending',cancel_ref:ref,cancellation_requested:false};
const receipt={ok:true,conversation_id:ref.conversation_id,run_id:ref.run_id,run_status:'running',
  request_status:'requested',cancellation_requested:true,underlying_calls_stopped:null,committed_artifacts_rolled_back:false};
const copy=x=>JSON.parse(JSON.stringify(x));
let reply=async()=>pending;
context.fetch=async(url,options={})=>{calls.push({url,options});const value=await reply(url,options);
  if(value instanceof Error)throw value;
  return {ok:(value.http||200)<400,status:value.http||200,json:async()=>copy(value.data||value)};};
const text=()=>document.getElementById('command-recovery-text').textContent;
const cancelButton=()=>document.getElementById('command-cancel-button');
const postCount=()=>calls.filter(c=>c.options.method==='POST').length;
function preserved(){assert.ok(storage.value);assert.deepEqual(Object.keys(JSON.parse(storage.value)).sort(),['command_id','owner_id','schema_version']);assert.ok(!storage.value.includes('run_id')&&!storage.value.includes('chat-a')&&!storage.value.includes('synthetic-private'));}
async function main(){
  assert.equal(cancelButton().hidden,true);assert.equal(calls.length,0);
  if(scenario==='old_helper')delete context.window.ChatCommands.cancelReference;
  await run('recoverLastCommand()');assert.equal(postCount(),0);preserved();
  if(scenario==='old_helper'){assert.equal(cancelButton().hidden,true);return;}
  assert.equal(cancelButton().hidden,false);
  const before=calls.length;
  if(['requested','acknowledged','not_running'].includes(scenario)){
    reply=async(url,options)=>options.method==='POST'?{...receipt,
      run_status:scenario==='acknowledged'?'cancelled':scenario==='not_running'?'done':'running',request_status:scenario}:pending;
    await run('cancelRecoveredRun()');
    assert.equal(calls.length,before+2);assert.equal(postCount(),1);
    assert.deepEqual(JSON.parse(calls.at(-1).options.body),{conversation_id:ref.conversation_id,run_id:ref.run_id});
    assert.ok(calls.every(c=>c.options.cache==='no-store'));
    assert.ok(text().includes(scenario==='requested'?'等待执行边界':scenario==='acknowledged'?'已确认取消':'已结束'));
  }else if(['terminal','already_requested','missing','changed','malformed_ref','legacy'].includes(scenario)){
    reply=async()=>scenario==='terminal'?{status:'done'}:scenario==='already_requested'?{...pending,cancellation_requested:true}:
      scenario==='missing'?{http:404}:scenario==='changed'?{...pending,cancel_ref:{...ref,run_id:'c'.repeat(32)}}:
      scenario==='malformed_ref'?{...pending,cancel_ref:{...ref,extra:'<script>'}}:{status:'pending'};
    await run('cancelRecoveredRun()');assert.equal(postCount(),0);assert.equal(calls.length,before+1);
  }else if(scenario==='double_click'){
    let resolve;const wait=new Promise(r=>resolve=r);reply=async(url,options)=>{if(options.method==='POST')return receipt;await wait;return pending;};
    const one=run('cancelRecoveredRun()'),two=run('cancelRecoveredRun()');resolve();await Promise.all([one,two]);assert.equal(postCount(),1);
  }else if(scenario==='lost_post'||scenario==='bad_receipt'){
    reply=async(url,options)=>options.method==='POST'?(scenario==='lost_post'?new Error('lost receipt'):{...receipt,underlying_calls_stopped:true}):pending;
    await run('cancelRecoveredRun()');assert.equal(postCount(),1);assert.ok(text().includes('回执'));
    await run('cancelRecoveredRun()');assert.equal(postCount(),1); // Explicit new GET is required.
  }else if(scenario==='new_nonce'){
    run(`_commandClient.begin(commandOwner(),{message:'next'});`);await run('cancelRecoveredRun()');assert.equal(calls.length,before);
    preserved();return; // A replaced handle is inert even before the next normal render.
  }else if(scenario==='token_during_json'){
    context.fetch=async(url,options)=>{calls.push({url,options});return {ok:true,status:200,json:async()=>{run("sessionId='token-new'");return pending;}};};
    await run('cancelRecoveredRun()');assert.equal(postCount(),0);
  }else if(scenario==='late_get_identity'||scenario==='late_post_identity'){
    let entered,resolve;const blocked=new Promise(r=>resolve=r),atBoundary=new Promise(r=>entered=r);
    reply=async(url,options)=>{if((options.method==='POST')===(scenario==='late_post_identity')){entered();await blocked;return {http:401};}return pending;};
    const active=run('cancelRecoveredRun()');await atBoundary;
    run(`resetIdentityViews();accountId='account-b';userId='synthetic-b';sessionId='token-b';
      const newer=_commandClient.begin(commandOwner(),{message:'new-owner'});_commandClient.markSubmitted(newer,commandOwner());renderCommandRecovery('new owner');`);
    const retained=storage.value;resolve();await active;
    assert.equal(authClears,0);assert.equal(storage.value,retained);assert.equal(text(),'new owner');
    assert.equal(postCount(),scenario==='late_post_identity'?1:0);
  }else assert.fail('unknown case '+scenario);
  preserved();assert.equal(cancelButton().hidden,true);assert.ok(!text().includes('<script>'));
}
main().catch(error=>{console.error(error);process.exitCode=1;});
