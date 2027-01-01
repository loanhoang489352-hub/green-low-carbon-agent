const {chromium}=require('playwright'),fs=require('fs'),crypto=require('crypto'),path=require('path');
(async()=>{
 const receipt=JSON.parse(fs.readFileSync('checks.json','utf8'));
 const root=path.join('verify-'+receipt.release_id,'web');
 const sha=x=>crypto.createHash('sha256').update(x).digest('hex');
 const browser=await chromium.launch({channel:'msedge',headless:true});
 try{
 const output={};
 for(const host of ['http://127.0.0.1:8001','https://greenagent.top']){
  const page=await browser.newPage();
  const res=await page.goto(host+'/',{waitUntil:'domcontentloaded',timeout:35000});
  if(sha(await res.body())!==receipt.browser.sha256) throw Error('unexpected page');
  const tests = await page.evaluate(async()=>{
   const checks={};
   const routes=['/api/ready','/memory-continuity.js','/energy-card.js','/theory-showcase.js','/travel-map.js','/codex-ui.css','/api/memory/overview','/api/memory/export-obsidian','/api/conversations','/api/memory/pin','/api/memory/forget','/api/memory/correct','/api/memory/remember'];
   for(const route of routes){
    const asset=!route.startsWith('/api/');
    const post=['pin','forget','correct','remember'].includes(route.split('/').pop());
    const url=asset?route+'?v=20261219.3':route;
    const options={cache:'no-store',credentials:'omit',signal:AbortSignal.timeout(12000)};
    if(post) Object.assign(options,{method:'POST',body:'{}',headers:{'Content-Type':'application/json'}});
    try{
      const r=await fetch(url,options);
      const item=checks[route]={status:r.status,ok:r.status===(asset||route==='/api/ready'?200:401)};
      if(asset) item.sha256=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',await r.arrayBuffer()))).map(x=>x.toString(16).padStart(2,'0')).join('');
    }catch(e){checks[route]={ok:false,error:e.name}}
   }
   return checks;
  });
  for(const [k,item] of Object.entries(tests)){
   if(!k.startsWith('/api/')){
    let file=fs.readFileSync(path.join(root,k.slice(1)));
    if(k==='/travel-map.js')file=Buffer.from(file.toString('utf8').replace(/\r\n/g,'\n'));
    item.ok=item.ok&&item.sha256===sha(file);
   }
   output[host+k]=item;
  }
  await page.close();
 }
 const failed=Object.keys(output).filter(k=>!output[k].ok);
 fs.writeFileSync('edge-checks.json',JSON.stringify({checks:output,all_ok:!failed.length,release_id:receipt.release_id},null,2));
 console.log(Object.keys(output).length,failed);
 }finally{await browser.close()}
})().catch(e=>{console.error(e.message.slice(0,170));process.exitCode=1});
