const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const {chromium}=require('playwright');
const root=process.env.TRAVEL_REPORT_ROOT || path.resolve(__dirname,'..'),out=path.resolve(__dirname,'../.dev-run/travel-report-20261115');
fs.mkdirSync(out,{recursive:true});
const sample=JSON.parse(fs.readFileSync(path.join(__dirname,'fixtures/travel_report_v1.json'),'utf8'));
(async()=>{const browser=await chromium.launch({channel:'msedge',headless:true});const results=[];
try {for(const width of (process.env.TRAVEL_REPORT_WIDTHS ? process.env.TRAVEL_REPORT_WIDTHS.split(',').map(Number) : [1440,1280,390,360])) {
 const context=await browser.newContext({viewport:{width,height:900},acceptDownloads:true});
 await context.addInitScript(()=>{if(window!==window.top)return;localStorage.setItem('green_agent_session_id','synthetic');localStorage.setItem('green_agent_user_id','synthetic');localStorage.setItem('green_agent_account_id','synthetic');});
 const page=await context.newPage(),errors=[],remote=[];page.on('pageerror',e=>errors.push(e.message));
 await page.route('**/*',async route=>{const u=new URL(route.request().url());if(u.origin!=='https://report.test'){remote.push(u.origin);return route.abort();}
  if(u.pathname==='/travel-report.js')return route.fulfill({path:path.join(root,'skills/low-carbon-travel/assets/report.js'),contentType:'application/javascript'});
  if(!u.pathname.startsWith('/api/')){const p=path.join(root,'web',u.pathname==='/'?'index.html':path.basename(u.pathname));return fs.existsSync(p)?route.fulfill({path:p}):route.fulfill({status:404,body:''});}
  let data={};if(u.pathname==='/api/auth/check')data={valid:true,username:'合成测试',user_id:'synthetic'};
  else if(u.pathname==='/api/chat/capabilities')data={transport:'polling',runs:true};
  else if(u.pathname==='/api/health')data={status:'ok',rag_loaded:true};
  return route.fulfill({json:data});});
 await page.goto('https://report.test/');await page.waitForFunction(()=>typeof addMessage==='function' && !!window.TravelReport);
 await page.evaluate(data=>{window.renderTravelMap=(host,result,focus)=>{window.lastMapFocus=focus;host.textContent='既有地图（测试替身，未联网）';};addMessage('assistant','合成测试路线结果',[],[],[],data);},sample);
 const report=page.locator('.travel-report').first();await report.waitFor();
 assert.equal(await report.locator('iframe').getAttribute('sandbox'),'');
 let preview=report.frameLocator('iframe');await preview.getByRole('heading',{name:'交通方式对比'}).waitFor();
 await report.locator('.travel-report-status[data-state="loaded"]').waitFor();
 assert.match(await report.locator('.travel-report-status').innerText(),/如仍显示空白.*下载 HTML/);
 assert.equal(await preview.locator('tr.chosen').count(),1);assert.match(await preview.locator('body').innerText(),/32 分钟/);
 results.push({width,check:'Full actual page automatically mounts readable sandboxed report',passed:true});
 const navigation = await preview.locator('.doc-nav a').evaluateAll(nodes=>nodes.map(n=>n.getAttribute('href')));
 for (const href of navigation) {
   assert.equal(await preview.locator(href).count(),1);
   await preview.locator('.doc-nav a[href="'+href+'"]').click();
   await preview.getByRole('heading',{name:'交通方式对比'}).waitFor();
   assert.equal(await preview.locator('#app,.travel-report').count(),0);
 }
 results.push({width,check:'Every directory entry targets an existing report section without reloading app',passed:true});

 await page.screenshot({path:path.join(out,'preview-'+width+'.png'),fullPage:true,animations:'disabled'});
 await report.getByRole('button',{name:'展开阅读'}).click();const dialog=page.getByRole('dialog',{name:'完整出行计划'});await dialog.waitFor();
 const df=dialog.frameLocator('iframe');await df.getByRole('heading',{name:'交通方式对比'}).waitFor();
 await dialog.locator('.travel-report-status[data-state="loaded"]').waitFor();
 assert.equal(await dialog.getByRole('button',{name:'下载 HTML'}).count(),1);
 assert.equal(await dialog.evaluate(el=>el.scrollWidth<=el.clientWidth),true);
 await page.screenshot({path:path.join(out,'expanded-'+width+'.png'),animations:'disabled'});
 await page.keyboard.press('Escape');await dialog.waitFor({state:'detached'});assert.equal(await report.getByRole('button',{name:'展开阅读'}).evaluate(el=>el===document.activeElement),true);
 results.push({width,check:'Expanded report, responsive modal, Escape and restored focus',passed:true});
 const downloadPromise=page.waitForEvent('download');await report.getByRole('button',{name:'下载 HTML'}).click();const download=await downloadPromise;const destination=path.join(out,'download-'+width+'.html');await download.saveAs(destination);
 const content=fs.readFileSync(destination,'utf8');assert.match(content,/<!doctype html>/);assert.match(content,/西单/);assert.doesNotMatch(content,/<script/);
 const offline=await context.newPage();await offline.goto('file:///'+destination.replace(/\\/g,'/'));assert.match(await offline.locator('body').innerText(),/碳排依据/);await offline.close();
 results.push({width,check:'HTML download is complete and readable offline',passed:true});
 await report.getByRole('button',{name:'查看交互地图'}).click();assert.match(await page.locator('.travel-map-placeholder').innerText(),/既有地图/);
 results.push({width,check:'Existing interactive-map entry preserved without new SDK',passed:true});
 await report.getByRole('combobox',{name:'选择地图路线'}).selectOption('2');assert.equal(await page.evaluate(()=>window.lastMapFocus),2);
 results.push({width,check:'Report toolbar can focus every original or derived route on existing map',passed:true});
 // Same addMessage entry is used by manual history restoration, no new route request.
 await page.evaluate(data=>{addMessage('assistant','已保存的历史出行结果',[],[],[],data);},sample);
 assert.equal(await page.locator('#chat-container > .message .travel-report').count(),2);
 assert.equal(await page.evaluate(data=>TravelReport.mount(document.querySelector('.message-content'),data),sample),false);
 results.push({width,check:'History snapshot and repeated mount do not duplicate report',passed:true});
 const long=structuredClone(sample);long.destination='跨省公共地点（合成）';long.route_scope='cross_province';long.routes[2].polyline='116.000001,39.000001;'.repeat(90000);long.routes[2].geometry_segments=[long.routes[2].polyline];
 await page.evaluate(data=>addMessage('assistant','长几何报告回归',[],[],[],data),long);
 const lf=page.locator('#chat-container .travel-report').last().frameLocator('iframe');await lf.getByRole('heading',{name:'交通方式对比'}).waitFor();assert.match(await lf.locator('body').innerText(),/跨省出行/);
 results.push({width,check:'More than 1 MiB geometry still yields visible cross-province report',passed:true});
 const trip={request_kind:'itinerary',destination_city:'杭州',itinerary:{schema_version:1,days:[{day:1,city:'杭州',places:[{id:'poi1',name:'西湖',status:'verified'},{id:'poi2',name:'酒店',status:'verified'}],legs:[{origin:'poi1',destination:'poi2',routes:[],status:'not_loaded'}],unresolved_places:[{name:'同名分馆',status:'ambiguous'}]}]}};
 await page.evaluate(data=>{window.mountItineraryCard=(host)=>{host.textContent='既有分日地图';};addMessage('assistant','合成多日行程',[],[],[],data);},trip);
 assert.equal(await page.locator('#chat-container .travel-report').count(),3);
 assert.equal(await page.locator('#chat-container .travel-report-pending').count(),1);
 results.push({width,check:'Incomplete itinerary waits for confirmation before HTML report',passed:true});
 const tripFinal={request_kind:'itinerary',destination_city:'杭州',itinerary:{schema_version:1,missing_fields:[],coverage:{partial:false},arrival_plan:{status:'verified',origin:'北京',destination:'杭州',routes:sample.routes,recommended:sample.routes[0]},days:[{day:1,city:'杭州',requested_places:['西湖'],places:[{id:'poi1',place_index:1,name:'西湖',status:'verified',selection_status:'user_confirmed'}],legs:[],unresolved_places:[]}]}};
 await page.evaluate(data=>addMessage('assistant','确认后的跨城行程',[],[],[],data),tripFinal);
 const tf=page.locator('#chat-container .travel-report').last().frameLocator('iframe');await tf.getByRole('heading',{name:'逐日安排'}).waitFor();assert.match(await tf.locator('body').innerText(),/跨城到达与方案比较/);assert.match(await tf.locator('body').innerText(),/西湖/);
 results.push({width,check:'Confirmed itinerary shows city arrival alternatives in HTML report',passed:true});
 const tripNav=await tf.locator('.doc-nav a').evaluateAll(nodes=>nodes.map(n=>n.getAttribute('href')));
 for (const href of tripNav) {assert.equal(await tf.locator(href).count(),1);await tf.locator('.doc-nav a[href="'+href+'"]').click();await tf.getByRole('heading',{name:'逐日安排'}).waitFor();}
 assert.equal(await tf.locator('.doc-nav a[href="#journeys"],.doc-nav a[href="#evidence"]').count(),0);
 results.push({width,check:'Itinerary directory exposes only real sections and navigates locally',passed:true});

 await page.evaluate(()=>addMessage('assistant','请补充起点',[],[],[],{request_kind:'route',routes:[],missing_fields:['origin']}));
 const ef=page.locator('#chat-container .travel-report').last().frameLocator('iframe');await ef.getByRole('heading',{name:'交通方式对比'}).waitFor();assert.match(await ef.locator('body').innerText(),/没有取得可核验/);assert.match(await ef.locator('body').innerText(),/origin/);
 results.push({width,check:'Unavailable route has readable honest preview instead of fabricated plan',passed:true});
 await page.evaluate(()=>{window.realCreate=URL.createObjectURL;URL.createObjectURL=()=>{throw new Error('synthetic failure');};});
 await report.getByRole('button',{name:'下载 HTML'}).click();assert.match(await report.locator('[role=status]').innerText(),/操作未完成/);await page.evaluate(()=>URL.createObjectURL=window.realCreate);
 results.push({width,check:'Download failure leaves preview available and reports retry',passed:true});
 // Full response malicious strings are inert inside the sandbox and no external URL is requested.
 const attack=structuredClone(sample);attack.origin='<img src="https://evil.test/x" onerror="parent.attacked=1">';attack.routes[0].steps[0].instruction='<script>parent.attacked=1</script>';
 await page.evaluate(data=>addMessage('assistant','恶意输入测试',[],[],[],data),attack);
 const af=page.locator('#chat-container .travel-report').last().frameLocator('iframe');await af.getByRole('heading',{name:'交通方式对比'}).waitFor();
 assert.equal(await af.locator('img,script').count(),0);assert.equal(await page.evaluate(()=>window.attacked),undefined);
 results.push({width,check:'Untrusted HTML cannot execute or load remote assets',passed:true});
 await page.locator('#chat-container .travel-report').last().getByRole('button',{name:'展开阅读'}).click();await page.getByRole('dialog').waitFor();
 await page.evaluate(()=>document.getElementById('chat-container').replaceChildren());await page.getByRole('dialog').waitFor({state:'detached'});
 results.push({width,check:'Clearing conversation removes open report and private snapshot view',passed:true});
 await page.evaluate(data=>{
   const create=URL.createObjectURL;
   URL.createObjectURL=()=>{throw new Error('synthetic preview URL failure');};
   try{addMessage('assistant','合成预览失败',[],[],[],data);}finally{URL.createObjectURL=create;}
 },sample);
 const unavailable=page.locator('#chat-container .travel-report').last();
 await unavailable.locator('.travel-report-status[data-state="failed"]').waitFor();
 assert.equal(await unavailable.locator('iframe').isVisible(),false);
 assert.match(await unavailable.locator('.travel-report-status').innerText(),/下载 HTML/);
 const fallbackDownload=page.waitForEvent('download');await unavailable.getByRole('button',{name:'下载 HTML'}).click();
 assert.equal((await fallbackDownload).suggestedFilename(),'绿色出行计划.html');
 results.push({width,check:'Preview URL failure stays visible and offline download remains available',passed:true});
 await page.evaluate(data=>addMessage('assistant','合成嵌入失败',[],[],[],data),sample);
 const failed=page.locator('#chat-container .travel-report').last();
 await failed.locator('.travel-report-status[data-state="loaded"]').waitFor();
 await failed.locator('iframe').dispatchEvent('error');
 await failed.locator('.travel-report-status[data-state="failed"]').waitFor();
 await failed.getByRole('button',{name:'展开阅读'}).click();
 const failedDialog=page.getByRole('dialog',{name:'完整出行计划'});await failedDialog.waitFor();
 await failedDialog.locator('iframe').dispatchEvent('error');
 await failedDialog.locator('.travel-report-status[data-state="failed"]').waitFor();
 const dialogDownload=page.waitForEvent('download');await failedDialog.getByRole('button',{name:'下载 HTML'}).click();
 assert.equal((await dialogDownload).suggestedFilename(),'绿色出行计划.html');
 await page.keyboard.press('Escape');await failedDialog.waitFor({state:'detached'});
 results.push({width,check:'Embedded preview failure is visible in both card and dialog with offline download',passed:true});
 const timeoutState=await page.evaluate(data=>{
   const schedule=window.setTimeout;
   window.setTimeout=function(callback,delay){if(delay===8000){window.reportTimeout=callback;return 1;}return schedule.apply(this,arguments);};
   try{addMessage('assistant','合成预览超时',[],[],[],data);}finally{window.setTimeout=schedule;}
   window.reportTimeout();
   const reports=document.querySelectorAll('#chat-container .travel-report');
   const status=reports[reports.length-1].querySelector('.travel-report-status');
   return {state:status.dataset.state,text:status.textContent};
 },sample);
 assert.equal(timeoutState.state,'timeout');
 assert.match(timeoutState.text,/加载超时.*下载 HTML/);
 results.push({width,check:'Preview timeout has a visible offline recovery path',passed:true});
 assert.deepEqual(errors,[]);assert.deepEqual(remote,[]);await context.close();
}}finally{await browser.close();fs.writeFileSync(path.join(out,'browser-result.json'),JSON.stringify({passed:results.length,results},null,2));console.log(JSON.stringify({passed:results.length,results}));}})().catch(e=>{console.error(e);process.exitCode=1;});
