const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const {chromium}=require('playwright');
const root=process.env.COMPANION_ROOT||path.resolve(__dirname,'..');
const out=path.resolve(__dirname,'../.dev-run/companion-appearance-20261206');fs.mkdirSync(out,{recursive:true});
(async()=>{const browser=await chromium.launch({headless:true,channel:'msedge'});
try{
 const context=await browser.newContext();const page=await context.newPage();const errors=[];page.on('pageerror',e=>errors.push(e.message));
 const aside=fs.readFileSync(path.join(root,'web/index.html'),'utf8').match(/<aside class="eco-companion"[\s\S]*?<\/aside>/)[0];
 let configured=false, providerSaves=0, imageRequests=0, prepareRequests=0, backgroundRemoved=true, generatedPng='', generatedAvatar='';
 await page.route('https://appearance.test/**',route=>{const p=new URL(route.request().url()).pathname;
 if(p==='/')return route.fulfill({contentType:'text/html',body:'<meta charset="UTF-8"><link rel="stylesheet" href="/pet-companion.css"><style>*{box-sizing:border-box}body{margin:0;background:#eaf3ed}</style><div class="welcome-pet"><img width="50"></div><div id="chat-container"><div class="message assistant"><div class="message-avatar"><img width="30"></div></div></div>'+aside+'<script src="/pet-companion.js"></script>'});
 if(p==='/api/companion/provider')return route.fulfill({json:{provider:'minimax',configured}});
 if(p==='/api/companion/provider-key'){const body=route.request().postDataJSON();assert.equal(body.api_key,'minimax-synthetic');assert.match(route.request().headers().authorization,/^Bearer synthetic-token$/);configured=true;providerSaves++;return route.fulfill({json:{provider:'minimax',configured:true}});}
 if(p==='/api/companion/generate'){
   imageRequests++;
   if(!configured)return route.fulfill({status:400,json:{ok:false,error:{code:'BAD_REQUEST',message:'请在设置中保存你自己的 MiniMax Key，再生成专属角色。',status:400}}});
   const body=route.request().postDataJSON();assert.equal(body.consent,true);assert.match(body.image,/^data:image/);return route.fulfill({json:{job_id:'synthetic',status:'running'}});
 }
 if(p==='/api/companion/generation')return route.fulfill({json:{status:'done',image:generatedPng,avatar:generatedAvatar,background_removed:backgroundRemoved}});
 if(p==='/api/companion/prepare'){prepareRequests++;assert.match(route.request().postDataJSON().image,/^data:image/);return route.fulfill({json:{image:generatedPng,avatar:generatedAvatar,background_removed:true}});}
 const file=path.join(root,'web',path.basename(p));return route.fulfill({path:file});});
 await page.goto('https://appearance.test/');await page.waitForFunction(()=>window.greenPet);
 ({generatedPng,generatedAvatar}=await page.evaluate(()=>{const c=document.createElement('canvas');c.width=240;c.height=320;const x=c.getContext('2d');x.fillStyle='#15744d';x.fillRect(60,55,120,250);x.fillStyle='#efd3ac';x.beginPath();x.arc(120,55,45,0,Math.PI*2);x.fill();const h=document.createElement('canvas');h.width=100;h.height=100;const y=h.getContext('2d');y.fillStyle='#efd3ac';y.beginPath();y.arc(50,50,42,0,Math.PI*2);y.fill();return {generatedPng:c.toDataURL('image/png'),generatedAvatar:h.toDataURL('image/png')};}));
 const open=async()=>{if(await page.locator('#eco-companion').evaluate(el=>el.classList.contains('is-compact')))await page.locator('#eco-companion-toggle').click();await page.getByRole('button',{name:'定制小绿形象',exact:true}).click();return page.getByRole('dialog',{name:'定制小绿形象'});};
 let dialog=await open();await dialog.locator('[name=nickname]').fill('Leaf绿');await dialog.getByRole('button',{name:'头像伙伴',exact:true}).click();
 await dialog.getByRole('button',{name:'晴空蓝'}).click();
 for(const width of [1440,1280,390,360]){await page.setViewportSize({width,height:900});await page.screenshot({path:path.join(out,'editor-'+width+'.png'),animations:'disabled'});assert(await dialog.evaluate(el=>el.scrollWidth<=el.clientWidth));}
 await dialog.getByRole('button',{name:'保存形象',exact:true}).click();
 assert.equal(await page.locator('.eco-companion-status strong').innerText(),'Leaf绿');
 assert.equal(await page.locator('#eco-companion-stage img').getAttribute('src'),'/agent-avatar.jpg');
 await page.reload();await page.waitForFunction(()=>window.greenPet);assert.equal(await page.locator('.eco-companion-status strong').innerText(),'Leaf绿');
 dialog=await open();await dialog.locator('[name=nickname]').fill('取消的昵称');await dialog.getByRole('button',{name:'取消',exact:true}).click();assert.equal(await page.locator('.eco-companion-status strong').innerText(),'Leaf绿');
 dialog=await open();await dialog.locator('input[type=file]').setInputFiles({name:'bad.svg',mimeType:'image/svg+xml',buffer:Buffer.from('<svg/>')});assert.match(await dialog.getByRole('status').innerText(),/PNG/);
 await dialog.locator('input[type=file]').setInputFiles({name:'large.png',mimeType:'image/png',buffer:Buffer.alloc(2*1024*1024+1)});assert.match(await dialog.getByRole('status').innerText(),/2 MB/);
 await page.evaluate(()=>localStorage.setItem('green_agent_session_id','synthetic-token'));
 const png=await page.evaluate(()=>{const c=document.createElement('canvas');c.width=32;c.height=32;c.getContext('2d').fillRect(0,0,32,32);return c.toDataURL().split(',')[1];});
 await dialog.locator('input[type=file]').setInputFiles({name:'custom.png',mimeType:'image/png',buffer:Buffer.from(png,'base64')});await dialog.getByText('参考照片已准备好，请点击生成专属静态立绘，或明确选择直接使用照片。').waitFor();await dialog.getByRole('button',{name:'保存形象',exact:true}).click();assert.match(await dialog.getByRole('status').innerText(),/请先生成/);
 await dialog.locator('[name=generationConsent]').check();await dialog.getByRole('button',{name:'生成专属静态立绘',exact:true}).click();
 await dialog.getByText('请在设置中保存你自己的 MiniMax Key，再生成专属角色。').waitFor();
 assert.equal(await dialog.locator('.companion-provider-settings').getAttribute('open'),'');
 await dialog.locator('[name=miniMaxKey]').fill('minimax-synthetic');
 await dialog.getByRole('button',{name:'保存图片生成 Key'}).click();
 await dialog.getByText('图片生成 Key 已保存到当前账号，聊天模型未切换。').waitFor();
 assert.equal(await dialog.locator('[name=miniMaxKey]').inputValue(),'');
 assert.equal(providerSaves,1);
 await dialog.getByRole('button',{name:'生成专属静态立绘',exact:true}).click();await dialog.getByText('已生成并裁去浅色背景；请预览后保存。').waitFor();await dialog.getByRole('button',{name:'保存形象',exact:true}).click();
 assert.equal(imageRequests,2);
 assert.match(await page.locator('#eco-companion-stage img').getAttribute('src'),/^data:image/);
 assert(await page.locator('#eco-companion-stage img').evaluate(img=>img.complete && img.naturalWidth>0));
 assert.equal(await page.locator('.message.assistant .message-avatar img').getAttribute('src'),generatedAvatar);
 backgroundRemoved=false;dialog=await open();
 await dialog.locator('input[type=file]').setInputFiles({name:'custom.png',mimeType:'image/png',buffer:Buffer.from(png,'base64')});
 await dialog.getByText('参考照片已准备好，请点击生成专属静态立绘，或明确选择直接使用照片。').waitFor();
 await dialog.locator('[name=generationConsent]').check();await dialog.getByRole('button',{name:'生成专属静态立绘',exact:true}).click();
 await dialog.getByText(/未达到宠物立绘门槛，不能保存/).waitFor();
 await dialog.getByRole('button',{name:'保存形象',exact:true}).click();assert.match(await dialog.getByRole('status').innerText(),/请先生成/);
 await dialog.getByRole('button',{name:'取消',exact:true}).click();backgroundRemoved=true;
 await page.reload();await page.waitForFunction(()=>window.greenPet);assert.match(await page.locator('#eco-companion-stage img').getAttribute('src'),/^data:image/);
 dialog=await open();await dialog.getByRole('button',{name:'优化已保存形象：裁去浅色背景'}).click();await dialog.getByText('已裁去浅色背景并裁出聊天头像；预览后点击保存。').waitFor();assert.equal(prepareRequests,1);await dialog.getByRole('button',{name:'保存形象',exact:true}).click();
 dialog=await open();await page.keyboard.press('Escape');assert.equal(await page.getByRole('dialog').count(),0);assert.equal(await page.locator('.eco-companion-customize').evaluate(el=>el===document.activeElement),true);
 await page.evaluate(()=>{const d=document.createElement('div');d.className='message assistant';d.innerHTML='<div class="message-avatar"><img></div>';document.getElementById('chat-container').appendChild(d);});
 await page.waitForFunction(()=>document.querySelector('#chat-container .message:last-child img').src.startsWith('data:image'));
 dialog=await open();await page.evaluate(()=>{window.oldSet=Storage.prototype.setItem;Storage.prototype.setItem=function(){throw new Error('quota');};});await dialog.getByRole('button',{name:'保存形象',exact:true}).click();assert.match(await dialog.getByRole('status').innerText(),/未保存/);await page.evaluate(()=>Storage.prototype.setItem=window.oldSet);
 await dialog.getByRole('button',{name:'恢复默认',exact:true}).click();await dialog.getByRole('button',{name:'保存形象',exact:true}).click();assert.equal(await page.locator('#eco-companion-stage img').getAttribute('src'),'/eco-companion-v1.png');assert.equal(await page.locator('.eco-companion-status strong').innerText(),'小绿');assert.equal(errors.length,0,errors.join('\n'));
 console.log(JSON.stringify({status:'passed',checks:['four widths','nickname','preset','theme','save reload','cancel','invalid type','oversize','missing key message','provider-only save','decodable generated avatar','unremoved background blocked','local saved-image cutout','future assistant avatars','storage failure','restore default'],pageErrors:errors}));
}finally{await browser.close();}})().catch(e=>{console.error(e);process.exitCode=1;});
