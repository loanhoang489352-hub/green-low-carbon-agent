const {chromium}=require('playwright');
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const root=process.env.COMPANION_ROOT||path.resolve(__dirname,'..');
const out=path.resolve(__dirname,'../.dev-run/companion-visual-quality-20261206');
fs.mkdirSync(out,{recursive:true});
(async()=>{
 const browser=await chromium.launch({headless:true,channel:'msedge'});
 try{
  const context=await browser.newContext();
  const page=await context.newPage();const errors=[];page.on('pageerror',error=>errors.push(error.message));
  await page.route('https://companion-quality.test/**',route=>{
   const url=new URL(route.request().url());
   if(url.pathname.startsWith('/api/'))return route.fulfill({json:{}});
   const file=path.join(root,'web',url.pathname==='/'?'index.html':path.basename(url.pathname));
   return fs.existsSync(file)?route.fulfill({path:file}):route.fulfill({status:404,body:''});
  });
  await page.goto('https://companion-quality.test/',{waitUntil:'domcontentloaded'});
  await page.waitForFunction(()=>window.greenPet);
  const appearance=await page.evaluate(()=>{
   const c=document.createElement('canvas');c.width=240;c.height=320;
   const x=c.getContext('2d');x.fillStyle='#267a52';x.fillRect(60,90,120,210);
   x.fillStyle='#e9c6a4';x.beginPath();x.arc(120,70,50,0,Math.PI*2);x.fill();
   const h=document.createElement('canvas');h.width=100;h.height=100;
   const y=h.getContext('2d');y.fillStyle='#e9c6a4';y.beginPath();y.arc(50,50,45,0,Math.PI*2);y.fill();
   return {name:'合成角色',image:c.toDataURL('image/png'),avatar:h.toDataURL('image/png'),color:'#047857'};
  });
  await page.evaluate(value=>localStorage.setItem('green_companion_appearance_v1',JSON.stringify(value)),appearance);
  await page.reload({waitUntil:'domcontentloaded'});await page.waitForFunction(()=>window.greenPet);
  await page.evaluate(()=>{const chat=document.getElementById('chat-container');if(chat){const item=document.createElement('div');item.className='message assistant';item.innerHTML='<div class="message-avatar"><img></div>';chat.appendChild(item);}});
  for(const width of [1440,1280,390,360]){
   await page.setViewportSize({width,height:900});
   if(await page.locator('#eco-companion').evaluate(el=>el.classList.contains('is-compact')))await page.locator('#eco-companion-toggle').click();
   await page.waitForFunction(()=>document.querySelector('#eco-companion-stage img')?.naturalWidth>0);
   assert.equal(await page.locator('.welcome-pet img').getAttribute('src'),appearance.image);
   assert.equal(await page.locator('.message.assistant .message-avatar img').last().getAttribute('src'),appearance.avatar);
   assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));
   const rect=await page.locator('#eco-companion-stage img').boundingBox();assert(rect && rect.width>40);
   await page.screenshot({path:path.join(out,'cutout-'+width+'.png'),animations:'disabled'});
  }
  assert.equal(errors.length,0,errors.join('\n'));
  console.log(JSON.stringify({status:'passed',checks:'decoded cutout in full page, separate close-up avatar, four widths, no overflow, zero page errors'}));
 }finally{await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
