// Execute the complete actual inline script in source order, synthetic DOM/HTTP.
const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict'),path=require('node:path');
const file=process.argv[2]||path.join(__dirname,'../web/index.html');
const html=fs.readFileSync(file,'utf8').replace(/\r\n/g,'\n').replace(/<!--[\s\S]*?-->/g,'');
const scripts=[...html.matchAll(/^[ \t]*<script\b([^>]*)>([\s\S]*?)<\/script>/gmi)]
    .filter(m=>!(/\bsrc\s*=/.test(m[1]))).map(m=>m[2]);
assert.equal(scripts.filter(code=>code.includes("function checkConnection(")).length,1,'one actual main inline script');
const flush=()=>new Promise(resolve=>setImmediate(resolve));
const healthy={ok:true,health:{status:'ok'}};
const response=(status,body)=>({status,ok:status>=200&&status<300,json:async()=>body});
function runtime(healthFetch=async()=>response(200,healthy),signedIn=false){
    const elements=new Map(),events=new Map(),timers=new Map(),intervals=new Map(),calls=[];
    let id=0;
    function element(name){return {id:name,textContent:name==='connection-text'?'连接中...':'',className:'',innerHTML:'',value:'',
        hidden:false,disabled:false,dataset:{},style:{setProperty(){},removeProperty(){}},
        classList:{add(){},remove(){},toggle(){},contains(){return false;}},
        addEventListener(){},removeEventListener(){},querySelectorAll(){return [];},querySelector(){return null;},
        setAttribute(){},removeAttribute(){},getAttribute(){return null;},appendChild(){},replaceChildren(){},
        focus(){},contains(){return false;},closest(){return null;},getBoundingClientRect(){return {height:50,bottom:50};}};}
    const get=name=>{if(!elements.has(name))elements.set(name,element(name));return elements.get(name);};
    const storage=new Map(signedIn?[['green_agent_session_id','synthetic-session'],['green_agent_account_id','synthetic-account']]:[]);
    const localStorage={getItem:key=>storage.get(key)||null,setItem:(key,value)=>storage.set(key,String(value)),removeItem:key=>storage.delete(key)};
    const document={readyState:'loading',visibilityState:'visible',getElementById:get,
        querySelectorAll:()=>[],querySelector:()=>null,createElement:name=>element(name),
        documentElement:element('html'),body:element('body'),
        addEventListener:(name,fn)=>{if(!events.has(name))events.set(name,[]);events.get(name).push(fn);}};
    const context={document,localStorage,sessionStorage:localStorage,AbortController,DOMException,URL,URLSearchParams,
        Date,performance:{now:()=>0},console:{log(){},warn(){},error(){}},navigator:{language:'zh-CN'},
        location:{hash:'',search:'',pathname:'/',href:'https://synthetic.invalid/'},history:{replaceState(){}},
        innerHeight:900,innerWidth:1200,addEventListener(){},removeEventListener(){},
        matchMedia:()=>({matches:false,addEventListener(){}}),requestAnimationFrame:()=>0,
        setTimeout:(fn,ms)=>{timers.set(++id,{fn,ms});return id;},clearTimeout:i=>timers.delete(i),
        setInterval:(fn,ms)=>{intervals.set(++id,{fn,ms});return id;},clearInterval:i=>intervals.delete(i),
        fetch:async(url,options)=>{calls.push({url,options});
            if(url==='/api/health')return healthFetch(url,options);
            if(url==='/api/knowledge/stats')return response(200,{rag_enabled:true,knowledge_base_files:100,
                rag_stats:{vector_store_count:837,bm25_doc_count:837}});
            if(url==='/api/auth/check')return response(200,{valid:false});
            throw new Error('unexpected synthetic request '+url);}};
    context.window=context;vm.createContext(context);
    let startupError=null;
    try{scripts.forEach((source,i)=>new vm.Script(source,{filename:'actual-inline-'+i+'.js'}).runInContext(context));}
    catch(error){startupError={name:error.name,message:error.message};}
    return {context,document,elements,events,timers,intervals,calls,startupError,get,
        check:()=>vm.runInContext('checkConnection()',context),
        healthCalls:()=>calls.filter(x=>x.url==='/api/health')};
}
function completed(ui){
    assert.equal(ui.startupError,null,JSON.stringify(ui.startupError));
    assert.equal(vm.runInContext('BROWSER_LOCATION_TTL',ui.context),600000);
    assert.equal(vm.runInContext('authReady instanceof Promise',ui.context),true);
    assert((ui.events.get('DOMContentLoaded')||[]).some(fn=>fn.name==='loadReportReplyDraft'));
}
const cases=[];const test=(name,fn)=>cases.push({name,fn});
test('whole script finishes and updates healthy state after stats load',async()=>{
    const ui=runtime();await flush();completed(ui);
    assert.equal(ui.get('connection-text').textContent,'服务已连接');
    assert.equal(ui.get('doc-count').textContent,'837');
    assert.equal(ui.healthCalls().length,1);
});
test('authentication initialization continues in the real startup order',async()=>{
    const ui=runtime(undefined,true);await flush();completed(ui);
    assert.equal(ui.calls.filter(x=>x.url==='/api/auth/check').length,1);
    assert.equal(ui.get('connection-text').textContent,'服务已连接');
});
test('initial HTTP failure is rendered instead of leaving connecting placeholder',async()=>{
    const ui=runtime(async()=>response(503,{}));await flush();completed(ui);
    assert.equal(ui.get('connection-text').textContent,'服务暂不可用');
});
test('initial network rejection does not stop later declarations or listeners',async()=>{
    const ui=runtime(async()=>{throw new TypeError('synthetic offline');});await flush();completed(ui);
    assert.equal(ui.get('connection-text').textContent,'网络连接失败');
});
test('a pending first health request is bounded while other initialization finishes',async()=>{
    const ui=runtime((url,{signal})=>new Promise((resolve,reject)=>signal.addEventListener('abort',()=>reject(new Error('aborted')))));
    await flush();completed(ui);
    const timeout=[...ui.timers.values()].find(x=>x.ms===10000);assert(timeout);
    timeout.fn();await flush();assert.equal(ui.get('connection-text').textContent,'连接检查超时');
});
test('only one initial health request and one original thirty-second timer',async()=>{
    const ui=runtime();await flush();completed(ui);
    assert.equal(ui.healthCalls().length,1);
    const timers=[...ui.intervals.values()].filter(x=>x.ms===30000&&x.fn.name==='checkConnection');
    assert.equal(timers.length,1);timers[0].fn();await flush();assert.equal(ui.healthCalls().length,2);
});
test('overlapping checks still share the pending startup request',async()=>{
    let resolve;const ui=runtime(()=>new Promise(done=>resolve=done));completed(ui);
    ui.check();ui.check();assert.equal(ui.healthCalls().length,1);
    resolve(response(200,healthy));await flush();assert.equal(ui.get('connection-text').textContent,'服务已连接');
});
test('visibility recovery remains registered by the complete script',async()=>{
    const ui=runtime();await flush();completed(ui);
    assert((ui.events.get('visibilitychange')||[]).length>=1);
    assert.equal(ui.healthCalls()[0].options.cache,'no-store');
});
(async()=>{const results=[];for(const {name,fn}of cases){try{await fn();results.push({name,passed:true});}
    catch(error){results.push({name,passed:false,error:error.message});}}
    const failed=results.filter(x=>!x.passed).length;
    process.stdout.write(JSON.stringify({file,total:results.length,passed:results.length-failed,failed,results},null,2)+'\n');
    process.exitCode=failed?1:0;
})();
