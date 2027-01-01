const { chromium }=require('playwright');
const fs=require('fs'), crypto=require('crypto');
(async()=>{
const checks=JSON.parse(fs.readFileSync('checks.json','utf8'));
const result={};
await Promise.all(['public','mobile','local'].map(async mode=>{
const b=await chromium.launch({channel:'msedge',headless:true,args:mode=='direct'?['--no-proxy-server','--disable-quic']:[]});
const target=mode==='local'?'http://127.0.0.1:8001/':'https://greenagent.top/';
const p=await b.newPage({viewport:{width:mode==='mobile'?390:1280,height:860}});
const t=Date.now(), ms=()=>Date.now()-t;
const r=result[mode]={errors:[],extra:0};p.on('requestfailed',q=>{if(q.isNavigationRequest())r.failed=q.failure()?.errorText});
p.on('request',q=>{if(['script','stylesheet'].includes(q.resourceType()))r.extra++});
p.on('pageerror',e=>r.errors.push(e.name));
p.on('domcontentloaded',()=>r.dom=ms());
p.on('load',()=>r.load=ms());
try{
const res=await p.goto(target,{waitUntil:'commit',timeout:35000});r.commit=ms();r.status=res.status();
await p.locator('#message-input').waitFor({state:'visible',timeout:25000});r.visible=ms();
await p.waitForFunction(()=>typeof window.sendMessage==='function' && !!window.StreamClient && !!window.MemoryContinuity && !document.getElementById('startup-note'),null,{timeout:25000});
await p.locator('#message-input').fill('仅本机输入框检查，不发送',{timeout:3500});
r.edit=ms();r.usable=(await p.locator('#message-input').inputValue()).length>5 && await p.locator('.send-btn').first().isVisible();
r.hash_matches=crypto.createHash('sha256').update(await res.body()).digest('hex')===checks.browser.sha256;
r.external=await p.evaluate(()=>Array.from(document.querySelectorAll("script[src],link[rel=stylesheet]")).map(n=>{let u=new URL(n.src||n.href);return u.hostname+u.pathname.slice(0,80)})); r.length=(await res.body()).length; r.appAssets=await p.evaluate(()=>document.querySelectorAll("[data-asset]").length); r.paint=await p.evaluate(()=>performance.getEntriesByType('paint').map(x=>Math.round(x.startTime)));
}catch(e){r.failure=e.message.split('\n')[0].slice(0,122)}
finally{console.log(mode,JSON.stringify(r));await b.close()}
}));
fs.writeFileSync(process.argv[2]||'browser-live.json',JSON.stringify(result,null,2));
})().catch(console.error)

