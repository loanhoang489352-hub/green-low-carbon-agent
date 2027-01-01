const assert=require('node:assert/strict'), path=require('path'), fs=require('fs');
const {chromium}=require('playwright');
const web=path.resolve(__dirname,'../web');
(async()=>{
 const browser=await chromium.launch();
 try {
 for(const width of [360,390,1280,1440]){
  const page=await browser.newPage({viewport:{width,height:width<500?760:900}});
  page.setDefaultTimeout(6000);
  const calls=[],errors=[],notes=[];
  page.on('pageerror',e=>errors.push(e.message));
  await page.addInitScript(()=>{
    for (const k of ['user','session','account']) localStorage.setItem('green_agent_'+k+'_id','test-'+k);
    localStorage.setItem('green_agent_browser_location',JSON.stringify({lat:30,lng:120,coordinate_system:'wgs84',acquired_at:Date.now()}));
  });
  await page.route('**/*',route=>{
    const req=route.request(),u=new URL(req.url()),p=u.pathname;
    if(u.origin!=='https://steps.test')return route.abort();
    if(!p.startsWith('/api/')){
      const file=path.join(web,path.basename(p)||'index.html');
      return fs.existsSync(file)?route.fulfill({path:file}):route.fulfill({status:404});
    }
    if(req.method()==='POST')calls.push([p,req.postDataJSON()]);
    if(p==='/api/notes'){
      if(req.method()==='GET')return route.fulfill({json:{ok:true,notes,total:notes.length}});
      const note={...req.postDataJSON(),id:String(notes.length+1),created_at:'2026-12-20T10:00:00Z'};
      notes.unshift(note);
      return route.fulfill({json:{ok:true,created:true,note}});
    }
    if(p==='/api/chat/stream-trace')return route.fulfill({contentType:'text/event-stream',body:'event: done\ndata: {"message":"收到","conversation_id":"c"}\n\n'});
    return route.fulfill({json:({'/api/auth/check':{valid:true,username:'测试用户',user_id:'test-user'},'/api/chat/capabilities':{transport:'sse'},'/api/models':{models:[]},'/api/conversations':{conversations:[]}})[p]||{}});
  });
  await page.goto('https://steps.test');
  await page.waitForFunction(()=>isRegistered);
  const count=calls.length;
  await page.fill('#message-input','家庭用电怎么节省？');
  await page.focus('#turn-plan');await page.keyboard.press('Enter');
  await page.locator('#turn-review[open]').waitFor();
  assert.match(await page.inputValue('#plan-steps'),/用电/);
  await page.keyboard.press('Escape');
  assert.equal(calls.length,count);
  await page.click('#turn-plan');
  await page.fill('#plan-steps','');
  await page.click('#plan-send');
  assert.equal(calls.length,count);
  await page.fill('#plan-steps','核对电量\n比较两种节能方法');
  await page.click('#plan-save');
  await page.fill('#plan-steps','待撤销');
  await page.selectOption('#plan-revision','1');
  assert.match(await page.inputValue('#plan-steps'),/核对电量/);
  assert.equal(await page.isChecked('#plan-location'),false);
  await page.screenshot({path:'plan-'+width+'.png'});
  assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1 && document.querySelector('#turn-review').scrollWidth<=document.querySelector('#turn-review').clientWidth+1));
  await page.click('#plan-send');await page.waitForFunction(()=>!_isSending);
  const posts=calls.filter(([p])=>p==='/api/chat/stream-trace');
  assert.equal(posts.length,1);assert.match(posts[0][1].message,/核对电量/);assert(!posts[0][1].location);
  await page.click('#turn-plan');
  await page.fill('#plan-goal','节电 <script>test</script>');
  await page.fill('#plan-steps','核对记录');
  await page.check('#plan-location');
  await page.click('#plan-library > summary');
  await page.click('#plan-store');
  await page.waitForFunction(()=>document.querySelector('#plan-storage-status').textContent.includes('已保存'));
  assert.equal(notes.length,1);
  assert.deepEqual(Object.keys(notes[0]).sort(),['content','created_at','id','source_type','title']);
  await page.keyboard.press('Escape');
  await page.fill('#message-input','另一个目标');
  await page.click('#turn-plan');
  await page.click('#plan-library > summary');
  await page.click('#plan-browse');
  await page.locator('#plan-versions button').first().click();
  assert.equal(await page.locator('#plan-comparison script').count(),0);
  assert.match(await page.innerText('#plan-comparison'),/另一个目标/);
  assert.match(await page.innerText('#plan-comparison'),/核对记录/);
  await page.screenshot({path:'compare-'+width+'.png'});
  assert(await page.evaluate(()=>document.querySelector('#turn-review').scrollWidth<=document.querySelector('#turn-review').clientWidth+1));
  await page.click('#plan-restore');
  assert.equal(await page.inputValue('#plan-steps'),'核对记录');
  assert.equal(await page.isChecked('#plan-location'),false);
  assert.equal(await page.inputValue('#message-input'),'另一个目标');
  assert.equal(calls.filter(([p])=>p==='/api/chat/stream-trace').length,1);
  await page.check('#plan-new-chat');
  await page.click('#plan-send');await page.waitForFunction(()=>!_isSending);
  const latest=calls.filter(([p])=>p==='/api/chat/stream-trace').at(-1)[1];
  assert.equal(latest.start_new,true);assert.equal(latest.conversation_id,null);
  assert(!latest.location);
  await page.click('#turn-plan');await page.fill('#plan-goal','出行');
  await page.check('#plan-location');
  await page.evaluate(()=>{historyRequestVersion++});
  await page.click('#plan-send');
  assert.equal(calls.filter(([p])=>p==='/api/chat/stream-trace').length,2);
  await page.keyboard.press('Escape');
  await page.evaluate(()=>{
    const trace=[{id:1,parent_id:0,label:'地图',step:'tool',status:'done',duration_ms:1700,ts:'2026-12-20T00:00:00Z',finished_at:'2026-12-20T00:00:01.700Z'},
    {id:2,parent_id:0,label:'图谱',step:'graph',status:'error',detail:{summary:'无结果',debug_secret:'hidden'}},
    {id:0,label:'处理出行',step:'travel_planning',status:'done'}];
    addMessage('assistant','演示',[],[],[],null,null,trace);
  });
  const panel=page.locator('.trace-panel').last();
  await panel.locator(':scope > summary').click();
  assert.match(await panel.innerText(),/1\/2/);
  assert.equal(await panel.locator('.trace-children > .trace-row').count(),2);
  assert(!((await panel.textContent()).includes('hidden')));
  assert.match(await panel.textContent(),/开始/);
  assert.equal(await page.evaluate(()=>{
    const card=document.createElement('div');
    card.className='travel-card';card.innerHTML='<button class="travel-nav-btn"></button>';
    card._toolResult={origin_coord:{lat:30,lng:120},destination_coord:{lat:31,lng:121},destination:'测试终点'};
    let opened=false, asked=false;
    window.confirm=s=>{asked=s.includes('高德')&&s.includes('测试终点');return false};
    window.open=()=>{opened=true};
    openAMapNav({target:card.firstChild,preventDefault(){}});
    return asked&&!opened;
  }),true);
  if(width===390){
    await page.evaluate(()=>{
      _chatTransport=null;
      getChatTransport=()=>new Promise(resolve=>setTimeout(()=>resolve('sse'),400));
    });
    await page.fill('#message-input','stop-before-create');
    await page.click('.send-btn');
    await page.click('#stop-btn');
    await page.waitForFunction(()=>!_isSending);
    assert.equal(calls.filter(([p])=>p==='/api/chat/stream-trace').length,2);
  }
  if(width===360){
    await page.click('#turn-plan');
    await page.click('#plan-library > summary');
    await page.route('**/api/notes?*',r=>r.fulfill({status:500,json:{ok:false}}),{times:1});
    await page.click('#plan-browse');
    await page.getByText('读取失败，请稍后重试。',{exact:true}).waitFor();
    let held;
    await page.route('**/api/notes?*',r=>{held=r},{times:1});
    await page.click('#plan-browse');
    await page.getByText('正在读取…',{exact:true}).waitFor();
    await page.evaluate(()=>identityEpoch++);
    await held.fulfill({json:{ok:true,notes,total:notes.length}});
    await page.getByText('对话已变化，请重新打开计划。',{exact:true}).waitFor();
    assert.equal(await page.locator('#plan-versions button').count(),0);
  }
  assert.deepEqual(errors,[]);
  await page.close();console.log('PASS plan, permissions and trace',width);
 }
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
