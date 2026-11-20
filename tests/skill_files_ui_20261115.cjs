const fs=require('fs'),path=require('path'),assert=require('node:assert/strict');
const {chromium}=require('playwright');const workspace=path.resolve(__dirname,'..'),root=process.env.SKILL_UI_ROOT||workspace,out=path.join(workspace,'.dev-run/skill-files-20261115');
const entry={name:'合成技能',entry_id:'skill-'+'a'.repeat(24),scope:'local',version:'1.0.0',description:'可读文件',tools:[],permissions:[],origins:[]};
const files=[{path:'SKILL.md',size:20,sha256:'a'.repeat(64),previewable:true},{path:'scripts/a.py',size:16,sha256:'b'.repeat(64),previewable:true},{path:'assets/icon.png',size:10,sha256:'c'.repeat(64),previewable:false,reason:'此文件不提供文本预览。'}];
(async()=>{const browser=await chromium.launch({channel:'msedge',headless:true});const results=[];
try{for(const width of [1100,390]){
 const context=await browser.newContext({viewport:{width,height:850}});await context.addInitScript(()=>localStorage.setItem('green_agent_session_id','synthetic'));
 const page=await context.newPage(),errors=[];page.on('pageerror',e=>errors.push(e.message));let held=null,hold=false,treeError=false,conflict=false;
 await page.route('**/*',async route=>{const u=new URL(route.request().url());if(u.origin!=='https://skills.test')return route.abort();
  if(u.pathname==='/'){const html=fs.readFileSync(path.join(root,'web/index.html'),'utf8');const css=[...html.matchAll(/<style>([\s\S]*?)<\/style>/g)].map(m=>m[1]).join('\n');const links=[...html.matchAll(/<link[^>]+rel="stylesheet"[^>]*>/g)].map(m=>m[0]).join('\n');return route.fulfill({contentType:'text/html; charset=utf-8',body:'<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width"><style>'+css+'</style>'+links+'<div id="skill-grid"></div><script src="/skills.js"></script><script>SkillMarket.load()</script>'});}
  if(/^\/[a-z-]+\.css$/.test(u.pathname)){const file=path.join(root,'web',path.basename(u.pathname));return fs.existsSync(file)?route.fulfill({path:file}):route.abort();}
  if(u.pathname==='/skills.js')return route.fulfill({contentType:'text/javascript; charset=utf-8',body:fs.readFileSync(path.join(root,'web/skills.js'),'utf8')});
  if(u.pathname==='/api/skills')return route.fulfill({json:{skills:[entry]}});
  if(u.pathname==='/api/skills/files'){
   if(treeError)return route.fulfill({status:503,json:{error:{message:'合成目录故障'}}});
   const remote=u.searchParams.get('origin_id')==='remote';return route.fulfill({json:{entry_id:entry.entry_id,origin_id:remote?'remote':'local',version:remote?'2':'1.0.0',origins:[{origin_id:'local',label:'仓库内 v1'},{origin_id:'remote',label:'远程 v2'}],available:!remote,files:remote?[]:files,reason:remote?'远程技能尚未下载':'',source_url:remote?'https://github.com/example/skill':undefined}});
  }
  if(u.pathname==='/api/skills/file'){
   if(hold&&u.searchParams.get('path')==='scripts/a.py'){held=route;return;}
   if(conflict)return route.fulfill({status:409,json:{error:{message:'文件已更新'}}});
   const p=u.searchParams.get('path');return route.fulfill({json:{path:p,size:20,sha256:'a'.repeat(64),content:p==='SKILL.md'?'# 技能原文\n<img src=x onerror="window.attacked=true">':'print("synthetic")'}});
  }
  return route.abort();});
 await page.goto('https://skills.test/');await page.getByRole('button',{name:'详情',exact:true}).click();await page.waitForFunction(()=>document.querySelector('.skill-file-preview code')?.textContent.includes('# 技能原文'));
 assert.equal(await page.locator('.skill-file-preview img').count(),0);assert.equal(await page.evaluate(()=>window.attacked),undefined);await page.screenshot({path:path.join(out,'file-preview-'+width+'.png'),animations:'disabled'});results.push({width,check:'Default SKILL.md raw text and XSS inert',passed:true});
 await page.getByRole('button',{name:'scripts/a.py',exact:true}).click();await page.waitForFunction(()=>document.querySelector('.skill-file-preview code').textContent.includes('print('));results.push({width,check:'Nested source file opens',passed:true});
 await page.getByRole('button',{name:'assets/icon.png',exact:true}).click();assert.match(await page.locator('.skill-file-preview code').innerText(),/不提供文本预览/);results.push({width,check:'Binary reason visible',passed:true});
 conflict=true;await page.getByRole('button',{name:'SKILL.md',exact:true}).click();await page.waitForFunction(()=>document.querySelector('.skill-file-preview code').textContent.includes('文件已更新'));assert.match(await page.locator('.skill-file-preview code').innerText(),/重新打开/);conflict=false;results.push({width,check:'Version conflict shown with refresh instruction',passed:true});
 hold=true;await page.getByRole('button',{name:'scripts/a.py',exact:true}).click();await page.waitForTimeout(50);await page.getByRole('button',{name:'SKILL.md',exact:true}).click();await page.waitForFunction(()=>document.querySelector('.skill-file-preview code').textContent.includes('# 技能原文'));await held.fulfill({json:{path:'scripts/a.py',size:5,sha256:'b'.repeat(64),content:'STALE'}});held=null;hold=false;await page.waitForTimeout(50);assert.doesNotMatch(await page.locator('.skill-file-preview code').innerText(),/STALE/);results.push({width,check:'Late previous file response rejected',passed:true});
 await page.getByRole('button',{name:'远程 v2',exact:true}).click();await page.waitForFunction(()=>document.querySelector('.skill-file-status').textContent.includes('尚未下载'));assert.equal(await page.getByRole('link',{name:'查看源仓库'}).getAttribute('href'),'https://github.com/example/skill');results.push({width,check:'Remote origin honest state and source link',passed:true});
 await page.keyboard.press('Escape');treeError=true;await page.getByRole('button',{name:'详情',exact:true}).click();await page.waitForFunction(()=>document.querySelector('.skill-file-status').textContent.includes('合成目录故障'));assert.equal(await page.getByRole('button',{name:'关闭',exact:true}).isVisible(),true);results.push({width,check:'File failure keeps metadata and close usable',passed:true});
 await page.screenshot({path:path.join(out,'file-browser-'+width+'.png')});assert.deepEqual(errors,[]);await context.close();
 }}finally{await browser.close();fs.writeFileSync(path.join(out,'ui-result.json'),JSON.stringify(results,null,2));console.log(JSON.stringify({passed:results.length,results}));}})().catch(e=>{console.error(e);process.exitCode=1;});
