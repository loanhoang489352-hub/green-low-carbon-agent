const {chromium}=require('playwright');
const fs=require('fs'),path=require('path'),assert=require('assert/strict');
const root=process.env.SKILL_UI_ROOT||path.resolve(__dirname,'..');
const output=path.resolve(process.argv[2]||path.join(root,'.dev-run/skill-market-20261115/ui'));
fs.mkdirSync(output,{recursive:true});
const items=[
 {name:'same',scope:'builtin',entry_id:'builtin:same',name_cn:'内置同名',description:'builtin description',tools:[],permissions:[]},
 {name:'same',scope:'installed',entry_id:'installed:same',name_cn:'已安装同名',description:'installed description',tools:[],permissions:[],enabled:false},
 {name:'long',scope:'local',entry_id:'local:long',description:'很长说明 '.repeat(900),tools:[],permissions:[],installable:false},
 {name:'malformed',scope:'remote',entry_id:'remote:malformed',description:'无效列表兼容',tools:'tool-string',permissions:[],tags:'tag-string'},
];
(async()=>{
 const browser=await chromium.launch({channel:'msedge',headless:true});let held=null;
 const results=[];
 try{
  for(const width of [1280,390]){
   const context=await browser.newContext({viewport:{width,height:800}});
   await context.addInitScript(()=>localStorage.setItem('green_agent_session_id','synthetic'));
   const page=await context.newPage();const errors=[];page.on('pageerror',e=>errors.push(e.message));
   await page.route('**/*',async route=>{
    const u=new URL(route.request().url());if(u.origin!=='https://skills.test')return route.abort();
    if(u.pathname==='/'){
     const raw=fs.readFileSync(path.join(root,'web/index.html'),'utf8');const css=Array.from(raw.matchAll(/<style>([\s\S]*?)<\/style>/g),m=>m[1]).join('\n');
     return route.fulfill({contentType:'text/html',body:'<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width"><style>'+css+'</style><input id="skill-search"><select id="skill-scope"><option value="all">all</option></select><div id="skill-grid"></div><script src="/skills.js"></script><script>SkillMarket.load();</script>'});
    }
    if(u.pathname==='/skills.js')return route.fulfill({contentType:'application/javascript',body:fs.readFileSync(path.join(root,'web/skills.js'),'utf8')});
    if(u.pathname==='/api/skills'){
     if(u.searchParams.get('q')==='older'){held=route;return;}
     return route.fulfill({json:{skills:u.searchParams.get('q')==='newer'?[{name:'newer',scope:'builtin',description:'latest',tools:[],permissions:[]}]:items}});
    }
    return route.fulfill({status:404,body:''});
   });
   await page.goto('https://skills.test');await page.waitForSelector('.skill-card');
   async function check(name,fn){try{await fn();results.push({width,name,passed:true});}catch(e){results.push({width,name,passed:false,error:e.message.slice(0,250)});await page.evaluate(()=>document.getElementById('skill-detail-overlay')?.remove());}}
   await check('same-name exact source',async()=>{await page.locator('.skill-card').nth(1).locator('button[data-action="detail"]').click();assert((await page.locator('#skill-detail-overlay').innerText()).includes('installed description'));await page.locator('[data-role="close"]').click();});
   await check('long detail scroll and close',async()=>{await page.locator('.skill-card').nth(2).click();const bounds=await page.locator('.skill-detail').evaluate(n=>({top:n.getBoundingClientRect().top,bottom:n.getBoundingClientRect().bottom,height:innerHeight,overflow:getComputedStyle(n).overflowY}));assert(bounds.top>=0&&bounds.bottom<=bounds.height,JSON.stringify(bounds));assert(['auto','scroll'].includes(bounds.overflow));await page.locator('[data-role="close"]').click();});
   await check('keyboard card and Escape',async()=>{const c=page.locator('.skill-card').first();await c.focus();await page.keyboard.press('Enter');await page.waitForSelector('#skill-detail-overlay',{timeout:1500});await page.keyboard.press('Escape');assert.equal(await page.locator('#skill-detail-overlay').count(),0);});
   await check('malformed lists do not crash details',async()=>{await page.locator('.skill-card').nth(3).click();await page.waitForSelector('#skill-detail-overlay .skill-detail',{timeout:1500});await page.locator('[data-role="close"]').click();});
   await check('latest query wins',async()=>{await page.evaluate(()=>{const s=document.getElementById('skill-search');s.value='older';s.dispatchEvent(new Event('input'));});await page.waitForTimeout(320);assert(held);await page.evaluate(()=>{const s=document.getElementById('skill-search');s.value='newer';s.dispatchEvent(new Event('input'));});await page.waitForTimeout(350);await held.fulfill({json:{skills:[{name:'older',scope:'builtin',tools:[],permissions:[]}]}});held=null;await page.waitForTimeout(100);assert.equal(await page.locator('.skill-card h3').innerText(),'newer');});
   await page.screenshot({path:path.join(output,'market-'+width+'.png')});
   results.push({width,name:'no browser errors',passed:errors.length===0,errors});await context.close();
  }
 }finally{await browser.close();fs.writeFileSync(path.join(output,'result.json'),JSON.stringify(results,null,2));console.log(JSON.stringify(results));}
 assert(results.every(r=>r.passed),'Some real-browser contracts failed');
})().catch(e=>{console.error(e.message);process.exitCode=1;});
