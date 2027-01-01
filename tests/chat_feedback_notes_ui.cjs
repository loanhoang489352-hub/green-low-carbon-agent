const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { chromium } = require('playwright');
const root = path.resolve(__dirname, '..');
(async () => {
  const browser = await chromium.launch({channel:'msedge', headless:true});
  const context = await browser.newContext({viewport:{width:1280,height:980}});
  const page = await context.newPage();
  const errors = [], writes = [], saved = [];
  let fail = false, votes = {liked:false,disliked:false,commented:false};
  page.on('pageerror', e => errors.push(e.message));
  await context.addInitScript(() => {
    localStorage.setItem('green_agent_session_id','test-token');
    localStorage.setItem('green_agent_account_id','test-account');
    localStorage.setItem('green_agent_user_id','test-user');
  });
  await page.route('**/*', async route => {
    const req = route.request(), url = new URL(req.url()), p = url.pathname;
    if (url.origin !== 'https://green.test') return route.abort();
    if (!p.startsWith('/api/')) {
      const file = path.join(root,'web',p === '/' ? 'index.html' : path.basename(p));
      return fs.existsSync(file) ? route.fulfill({path:file}) : route.fulfill({status:404,body:''});
    }
    let data = {};
    if (p === '/api/auth/check') data={valid:true,username:'测试用户',user_id:'test-user'};
    else if (p === '/api/feedback') {
      assert.equal(req.headers().authorization,'Bearer test-token');
      const body=req.postDataJSON(); writes.push(body);
      if (fail) { fail=false; return route.fulfill({status:503,contentType:'application/json',body:'{"error":{"message":"测试：服务暂不可用","code":"INTERNAL"}}'}); }
      if (body.type==='like') votes={...votes,liked:true,disliked:false};
      if (body.type==='dislike') votes={...votes,liked:false,disliked:true};
      if (body.type==='remove_like') votes.liked=false;
      if (body.type==='remove_dislike') votes.disliked=false;
      if (body.type==='comment') votes.commented=true;
      data={status:'success',user_status:votes};
    } else if (p === '/api/feedback/status') {
      assert.equal(req.headers().authorization,'Bearer test-token'); data={user_status:votes};
    } else if (p === '/api/feedback/message') throw new Error('must not access public-blocked global feedback');
    else if (p === '/api/notes') {
      assert.equal(req.headers().authorization,'Bearer test-token');
      if (req.method()==='POST') {
        const note={...req.postDataJSON(),id:'note-'+saved.length,created_at:new Date().toISOString()};
        saved.push(note); data={ok:true,created:true,note};
      } else data={ok:true,notes:saved,total:saved.length};
    } else if (p === '/api/notes/delete') {
      const index=saved.findIndex(x=>x.id===req.postDataJSON().id); saved.splice(index,1); data={ok:true,deleted:true};
    }
    return route.fulfill({contentType:'application/json',body:JSON.stringify(data)});
  });
  try {
    await page.goto('https://green.test/');
    await page.getByText('测试用户',{exact:true}).waitFor();
    const color=await page.locator('.auth-username').evaluate(el=>getComputedStyle(el).color);
    assert.equal(color,'rgb(24, 53, 46)','username has dark text on white header');
    const toggle = page.locator('#eco-companion-toggle');
    if (await toggle.getAttribute('aria-expanded') === 'false') await toggle.click();
    await page.locator('#eco-companion-bubble').click();
    assert.match(await page.locator('#message-input').inputValue(),/今天.*低碳小行动/);
    console.log('PASS: visible username and real pointer click on pet quick input');
    await page.evaluate(()=>{ conversationId='test-conversation'; document.getElementById('welcome').classList.add('hidden'); addMessage('assistant','先记录一周用电量。\n\n这是要保存的重要信息：电量乘以排放因子。'); });
    const row=page.locator('.message-feedback').last();
    assert.equal(await row.locator('.fb-count').count(),0);
    assert.equal(await row.locator('svg').count(),5);
    await row.getByRole('button',{name:'有帮助',exact:true}).click();
    await page.waitForFunction(()=>document.querySelector('.like-btn').getAttribute('aria-pressed')==='true');
    await row.getByRole('button',{name:'有帮助',exact:true}).click();
    await page.waitForFunction(()=>document.querySelector('.like-btn').getAttribute('aria-pressed')==='false');
    fail=true;
    await row.getByRole('button',{name:'有帮助',exact:true}).click();
    await page.getByText('测试：服务暂不可用',{exact:true}).waitFor();
    assert.equal(await row.locator('.like-btn').getAttribute('aria-pressed'),'false');
    await row.getByRole('button',{name:'没帮助',exact:true}).click();
    await page.waitForFunction(()=>document.querySelector('.dislike-btn').getAttribute('aria-pressed')==='true');
    await page.locator('.reason-cancel-btn[data-fb-cancel="dislike"]').click();
    await row.getByRole('button',{name:'补充反馈',exact:true}).click();
    await page.locator('.comment-box textarea').fill('希望给出计算依据');
    await page.locator('.reason-submit-btn[data-fb-submit="comment"]').click();
    await page.waitForFunction(()=>document.querySelector('.comment-btn').classList.contains('comment-active'));
    assert(writes.some(x=>x.type==='comment'&&x.comment==='希望给出计算依据'));
    console.log('PASS: authenticated feedback, cancel, optional reason, comment, visible failure and no false success');
    const stable=await row.getAttribute('data-msg-id');
    await page.evaluate(()=>{ document.querySelectorAll('#chat-container .message').forEach(el=>el.remove()); addMessage('assistant','先记录一周用电量。\n\n这是要保存的重要信息：电量乘以排放因子。'); });
    assert.equal(await page.locator('.message-feedback').last().getAttribute('data-msg-id'),stable);
    await page.evaluate(()=>addMessage('assistant','先记录一周用电量。\n\n这是要保存的重要信息：电量乘以排放因子。'));
    assert.notEqual(await page.locator('.message-feedback').last().getAttribute('data-msg-id'),stable);
    console.log('PASS: reopened message keeps feedback key; identical later message gets separate key');
    const para=page.locator('.answer-body p').last();
    await para.evaluate(el=>{ const range=document.createRange(); range.selectNodeContents(el); const selection=getSelection(); selection.removeAllRanges(); selection.addRange(range); });
    await para.click({button:'right'});
    await page.getByRole('menuitem',{name:'保存到笔记'}).click();
    assert.equal(await page.locator('#note-content').inputValue(),'这是要保存的重要信息：电量乘以排放因子。');
    await page.locator('#note-title').fill('用电计算');
    await page.locator('.notes-save').click();
    await page.locator('.note-item').waitFor();
    assert.equal(saved[0].source_type,'selection'); assert.equal(saved[0].conversation_id,'test-conversation');
    await page.getByRole('button',{name:'关闭笔记'}).click();
    await page.locator('#notes-open-btn').click();
    await page.locator('.note-item h3').getByText('用电计算',{exact:true}).waitFor();
    await page.getByRole('button',{name:'＋ 新建笔记'}).click();
    await page.locator('#note-content').fill('<img src=x onerror=alert(1)>');
    await page.locator('.notes-save').click();
    await page.waitForFunction(()=>document.querySelectorAll('.note-item').length===2);
    assert.equal(await page.locator('.note-item img').count(),0);
    const artifacts=path.join(root,'tests','.artifacts','interaction-repairs'); fs.mkdirSync(artifacts,{recursive:true});
    await page.screenshot({path:path.join(artifacts,'notes-desktop.png')});
    await page.setViewportSize({width:390,height:844});
    assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));
    await page.screenshot({path:path.join(artifacts,'notes-mobile.png')});
    await page.evaluate(()=>clearAuthSession());
    assert.equal(await page.locator('.notes-dialog').getAttribute('open'),null);
    assert.equal(await page.locator('.note-item').count(),0);
    assert.equal(await page.locator('#chat-container .message').count(),0);
    assert.equal(await page.locator('#history-panel .history-item').count(),0);
    assert.equal(await page.locator('#message-input').inputValue(),'');
    console.log('PASS: selection right-click excerpt, persistent notes list, escaped text, mobile layout, logout clearing');
    await page.getByRole('button',{name:'登录 / 注册'}).count();
    await page.evaluate(()=>{
      addMessage('assistant','以下为透明的历史情景估算',[],[],[],{origin:'合成起点',destination:'合成终点',routes:[
        {type:'地铁',distance_km:10,duration_min:20,carbon_status:'estimated_scenario',carbon_kg:.286,carbon_kg_range:{low:.286,high:.286},carbon_formula:'距离×参考因子',carbon_assumptions:['2018北京历史参数，非当前实测'],carbon_reference_scope:{reporting_year:2018,geography:'北京',geography_transfer:false}},
        {type:'自驾',distance_km:11,duration_min:18,carbon_status:'estimated_scenario',carbon_kg:2.75,carbon_kg_range:{low:2.5,high:3.0}}
      ]});
    });
    const routes=page.locator('.travel-route');
    // The chat fallback now renders validated scenario estimates & ranges honestly without promoting partial/invalid data.
    assert.match(await routes.first().innerText(), /0\.286 kg .*情景估算/);
    assert.match(await routes.last().innerText(), /2\.500–3\.000 kg .*情景范围/);
    assert.equal(await page.evaluate(r=>travelCarbonLabel(r),{carbon_kg:1.2,carbon_status:'partial'}),'信息不足');
    const sample = {carbon_kg:.286, carbon_unit:'kgCO2/人次', carbon_status:'estimated_scenario'};
    assert.equal(await page.evaluate(r=>travelCarbonLabel(r),sample),'0.2860 kg CO₂/人·次');
    const report = require('../skills/low-carbon-travel/assets/report.js');
    assert.equal(report.carbonLabel({...sample,carbon_kg_range:{low:.286,high:.286}}),'0.286 kg CO₂/人·次（情景估算）');
    assert.equal(report.carbonLabel({...sample,carbon_kg_range:{low:2.5,high:3}}),'2.500–3.000 kg CO₂/人·次（情景范围）');
    await routes.last().click();
    assert.match(await routes.last().getAttribute('class'),/focused/);
    await routes.first().focus(); await page.keyboard.press('Enter');
    assert.match(await routes.first().getAttribute('class'),/focused/);
    await routes.first().locator('summary').click();
    assert.equal(await routes.first().locator('details').getAttribute('open'),'');
    assert.match(await routes.first().innerText(),/2018年北京参考因子/);
    console.log('PASS: carbon scenario label/range/assumptions, pointer and keyboard route selection');
    assert.deepEqual(errors,[]);
  } finally { await context.close(); await browser.close(); }
})().catch(e=>{console.error(e);process.exitCode=1;});

