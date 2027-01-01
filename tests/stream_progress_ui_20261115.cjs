const fs=require('fs'),path=require('path'),assert=require('node:assert/strict');const {chromium}=require('playwright');
const root=process.env.STREAM_SOURCE_ROOT||path.resolve(__dirname,'..'),out=path.resolve(__dirname,'../.dev-run/sdk-theory-skills-stream-20261115');
(async()=>{const browser=await chromium.launch({channel:'msedge',headless:true});let result={};try{
 const context=await browser.newContext({viewport:{width:1200,height:800}});await context.addInitScript(()=>{localStorage.setItem('green_agent_session_id','synthetic');localStorage.setItem('green_agent_user_id','synthetic');localStorage.setItem('green_agent_account_id','synthetic');});
 const page=await context.newPage(),errors=[];page.on('pageerror',e=>errors.push(e.name));let held,posts=0,polls=0;
 await page.route('**/*',async route=>{const u=new URL(route.request().url());if(u.origin!=='https://stream.test')return route.abort();
 if(!u.pathname.startsWith('/api/')){const p=path.join(root,'web',u.pathname==='/'?'index.html':path.basename(u.pathname));return fs.existsSync(p)?route.fulfill({path:p}):route.fulfill({status:404,body:''});}
 let data={};if(u.pathname==='/api/auth/check')data={valid:true,username:'合成测试',user_id:'synthetic'};
 else if(u.pathname==='/api/chat/capabilities')data={transport:'polling',commands_version:1,runs:true};
 else if(u.pathname==='/api/runs'&&route.request().method()==='POST'){posts++;data={stream_id:'sr_synthetic',status:'running'};}
 else if(u.pathname==='/api/runs/sr_synthetic/events'){polls++;if(polls===1)data={status:'running',cursor:2,events:[{seq:1,type:'trace',data:{id:1,step:'tool',label:'查询路线',status:'running'}},{seq:2,type:'delta',data:{text:'第一段中文'}}]};else{held=route;return;}}
 else if(u.pathname==='/api/health')data={status:'ok',rag_loaded:true};
 return route.fulfill({json:data});});
 await page.goto('https://stream.test/');await page.waitForFunction(()=>document.querySelector('#header-user-area')?.textContent.includes('合成测试'));
 await page.locator('#message-input').fill('合成流式测试');await page.locator('.send-btn').click();
 await page.waitForFunction(()=>document.querySelector('#chat-container')?.textContent.includes('第一段中文'));assert.equal(await page.evaluate(()=>_isSending),true);result.partial_before_finish=true;
 const tracePanel=page.locator('.trace-panel.live');await tracePanel.waitFor();assert.equal(await tracePanel.getAttribute('open'),null);assert.match(await tracePanel.locator(':scope > summary').innerText(),/查询路线 · 1 步/);await tracePanel.locator(':scope > summary').click();assert.notEqual(await tracePanel.getAttribute('open'),null);
 await page.waitForFunction(()=>document.querySelector('#chat-container')?.textContent.includes('第一段中文'));
 for(let i=0;i<40&&!held;i++)await page.waitForTimeout(100);assert(held,'second poll held');
 await page.screenshot({path:path.join(out,'stream-before-finish.png')});
 await held.fulfill({json:{status:'done',cursor:5,events:[{seq:1,type:'trace',data:{id:1,step:'tool',label:'查询路线',status:'running'}},{seq:2,type:'delta',data:{text:'第一段中文'}},{seq:3,type:'trace',data:{id:1,step:'tool',label:'查询路线',status:'done'}},{seq:4,type:'delta',data:{text:'，第二段'}},{seq:5,type:'result',data:{message:'第一段中文，第二段',conversation_id:'synthetic',intent:'general',suggestions:[],trace:[]}}],result:{message:'第一段中文，第二段',conversation_id:'synthetic',intent:'general',suggestions:[],trace:[]}}});
 await page.waitForFunction(()=>!_isSending);
 const answer=page.locator('#chat-container .message.assistant').last();
 const text=await answer.innerText();
 assert(text.includes('第一段中文，第二段'));
 assert.equal((text.match(/第一段中文/g)||[]).length,1);
 assert.equal(posts,1);
 assert.equal(await answer.locator('.trace-panel.live').count(),1);
 assert.equal(await page.locator('#chat-container > .trace-panel.live').count(),0);
 assert.notEqual(await answer.locator('.trace-panel.live').getAttribute('open'),null);
 assert.equal(await answer.locator('.trace-row').count(),1);
 assert.match(await answer.locator('.trace-panel.live > summary').innerText(),/1 步 · 已完成/);
 await page.setViewportSize({width:390,height:844});
 assert(await answer.locator('.trace-panel.live').isVisible());
 await page.screenshot({path:path.join(out,'stream-mobile-final.png')});
 assert.deepEqual(errors,[]);
 result={...result,final_text:true,replay_deduplicated:true,trace_attached_to_answer:true,mobile_trace_visible:true,start_calls:posts,browser_errors:errors,real_provider_requests:0};
 await context.close();
}finally{await browser.close();fs.writeFileSync(path.join(out,'stream-browser.json'),JSON.stringify(result,null,2));console.log(JSON.stringify(result));}})().catch(e=>{console.error(e);process.exitCode=1;});
