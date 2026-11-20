// Execute the fixed reference loop with an injected model stream and argument
// validator. No provider package, tool network, or model request is used.
const fs=require('fs'),path=require('path'),vm=require('vm'),assert=require('node:assert/strict'),crypto=require('crypto');
const root=path.resolve(__dirname,'..'),p=path.join(root,'.dev-run/rea-tools/reference/package/dist/agent-loop.js'),original=fs.readFileSync(p,'utf8');
const transformed=original.replace(/import \{[^}]*\} from "@mariozechner\/pi-ai";/,'').replace(/^export /gm,'');
const box={console,Date,Promise,Error,validateToolArguments:(_tool,call)=>call.arguments,EventStream:class{},streamSimple:()=>{throw Error('Real model forbidden');}};
vm.runInNewContext(transformed+'\nthis.runReference=runAgentLoop;',box,{filename:'fixed-pi-agent-loop.js'});
const message=(stopReason='stop',content=[{type:'text',text:'synthetic'}])=>({role:'assistant',content,stopReason,timestamp:1,provider:'synthetic',model:'synthetic'});
function stream(final){return {async *[Symbol.asyncIterator](){yield {type:'start',partial:{...final,content:[]}};yield {type:'text_delta',partial:final,delta:'synthetic'};yield {type:'done'};},result:async()=>final};}
(async()=>{const checks=[];
async function scenario(name,finals,tools=[],verify=()=>{}){let calls=0,transforms=0,conversions=0;const signal=new AbortController().signal,events=[];
 const config={model:{provider:'synthetic'},transformContext:async(m,s)=>{assert.equal(s,signal);transforms++;return m;},convertToLlm:async m=>{conversions++;return m;}};
 const result=await box.runReference([{role:'user',content:'synthetic',timestamp:1}],{systemPrompt:'synthetic',messages:[],tools},config,async e=>events.push(e),signal,async(_model,context,options)=>{assert.equal(options.signal,signal);assert(context.messages.some(m=>m.role==='user'));assert(calls<finals.length,'Unexpected extra model call');return stream(finals[calls++]);});
 assert.equal(transforms,calls);assert.equal(conversions,calls);assert.equal(events.at(-1).type,'agent_end');assert(events.some(e=>e.type==='message_update'));verify({events,result,calls});checks.push({name,passed:true,model_calls_mocked:calls});}
 await scenario('Context converted once at each actual model boundary',[message()]);
 for(const reason of ['error','aborted'])await scenario('Assistant '+reason+' stops without tools',[message(reason)],[],({calls,events})=>{assert.equal(calls,1);assert(!events.some(e=>e.type==='tool_execution_start'));});
 const call={type:'toolCall',id:'t1',name:'tool',arguments:{}};
 await scenario('Tool exception becomes isError result',[message('toolUse',[call]),message()],[{name:'tool',execute:async()=>{throw Error('synthetic failure');}}],({events})=>assert.equal(events.find(e=>e.type==='tool_execution_end').isError,true));
 await scenario('Unknown tool returns explicit error',[message('toolUse',[call]),message()],[],({events})=>assert.equal(events.find(e=>e.type==='tool_execution_end').isError,true));
 await scenario('Explicit terminal tool prevents another model turn',[message('toolUse',[call])],[{name:'tool',execute:async()=>({content:[{type:'text',text:'done'}],terminate:true})}],({calls})=>assert.equal(calls,1));
 const out={reference:'@mariozechner/pi-agent-core@0.73.1',source_sha256:crypto.createHash('sha256').update(original).digest('hex'),transformation:'ESM import/export removed; only provider stream and argument validator substituted',checks,real_model_requests:0,limits:'Does not test pi-ai validation/provider transports or prove reference persistent-memory capabilities'};
 fs.writeFileSync(path.join(root,'.dev-run/sdk-theory-skills-stream-20261115/reference-contracts.json'),JSON.stringify(out,null,2));console.log(JSON.stringify(out));
})().catch(e=>{console.error(e);process.exitCode=1;});
