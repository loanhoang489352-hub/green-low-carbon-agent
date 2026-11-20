const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { chromium } = require('playwright');

(async () => {
  const root = path.resolve(__dirname, '..');
  const browser = await chromium.launch({headless: true, channel: 'msedge'});
  const context = await browser.newContext({viewport: {width: 1360, height: 980}});
  const errors = [], submissions = [], modelUpdates = [];
  const questions = [
    {field:'region',question:'你常住在哪个城市或区县？',type:'text_input',options:[]},
    {field:'primary_interests',question:'先改善哪些方面？',type:'multi_choice',options:[{value:'energy_saving',label:'家庭节能'}]},
    {field:'priority',question:'行动优先目标',type:'single_choice',options:[{value:'money',label:'省钱'}]},
    {field:'family_size',question:'家庭人数',type:'number_input',options:[]},
    {field:'commute_mode',question:'通勤方式',type:'single_choice',options:[{value:'subway',label:'地铁'}]},
    {field:'appliances',question:'已有电器',type:'multi_choice',options:[{value:'ac',label:'空调'}]},
    {field:'behavior_stage',question:'行动阶段',type:'single_choice',options:[{value:'行动',label:'已经在行动'}]},
    {field:'response_length',question:'回答偏好',type:'single_choice',options:[{value:'short',label:'简短直接'}]},
  ];
  const domains = {basic:{label:'基础与家庭',fields:[{field:'region',label:'常住地区',value:'上海浦东新区',source:'chat_explicit',status:'confirmed',updated_at:'2026-10-11'}]},
    travel:{label:'日常出行',fields:[{field:'commute_mode',label:'通勤方式',value:'subway',source:'user_form',status:'confirmed'}]},
    preferences:{label:'兴趣与回答偏好',fields:[{field:'primary_interests',label:'关注领域',value:['energy_saving'],source:'topic_learning',status:'inferred'}]}};
  await context.addInitScript(() => {
    localStorage.setItem('green_agent_session_id', 'synthetic-session');
    localStorage.setItem('green_agent_account_id', 'synthetic-account');
    localStorage.setItem('green_agent_user_id', 'synthetic-user');
    class Recognition {
      start() {window.testRecognition=this; this.onstart();}
      stop() {this.onend();}
    }
    window.SpeechRecognition=Recognition;
    Object.defineProperty(navigator,'geolocation',{value:{getCurrentPosition(success, error, options) {
      window.testGPSOptions=options;
      success({coords:{latitude:31.23,longitude:121.47,accuracy:26},timestamp:Date.now()});
    }}});
  });
  const page = await context.newPage();
  page.on('pageerror', error => errors.push(error.message));
  await page.route('**/*', async route => {
    const url = new URL(route.request().url()), p=url.pathname;
    if (p==='/' || p.endsWith('.js') || p.endsWith('.css') || p.endsWith('.jpg') || p.endsWith('.png')) {
      const file=p==='/'?'index.html':path.basename(p);
      if (!fs.existsSync(path.join(root,'web',file))) return route.abort();
      const contentType=file.endsWith('.js')?'application/javascript':file.endsWith('.css')?'text/css':file.endsWith('.jpg')?'image/jpeg':file.endsWith('.png')?'image/png':'text/html';
      return route.fulfill({status:200,contentType,body:fs.readFileSync(path.join(root,'web',file))});
    }
    let body={};
    if (p==='/api/auth/check') body={valid:true,username:'测试用户',user_id:'synthetic-user'};
    if (p==='/api/onboarding/status') body={completed:true,dismissed:false,step:8};
    if (p==='/api/onboarding/questions') body={version:2,questions};
    if (p==='/api/onboarding/submit') {submissions.push(route.request().postDataJSON()); body={success:true};}
    if (p.startsWith('/api/profile/')) body={profile:{basic_info:{region:'上海浦东新区'},eco_profile:{},statistics:{}},domain_summary:{domains}};
    if (p.startsWith('/api/personalization/')) body={context:{primary_interests:[],profile_summary:{fields:{}}}};
    if (p==='/api/settings/model') {
      if(route.request().method()==='POST') {modelUpdates.push(route.request().postDataJSON());body={success:true};}
      else body={provider:'deepseek',model:'deepseek-chat',defaults:{deepseek:'deepseek-chat'},profiles:[{provider:'deepseek',model:'deepseek-chat'}]};
    }
    if (p==='/api/policy/latest') body=[{title:'2026低碳行动新闻',article_type:'news',publish_date:'2026-10-10',fetched_at:'2026-10-11T10:00:00',source:'官方来源',source_url:'https://example.gov/news',summary:'已验证的新闻摘要'},
      {title:'历史绿色政策',article_type:'policy',publish_date:'2024-01-01',source_url:'javascript:alert(1)',summary:'历史政策原文'}];
    if (p==='/api/policy/freshness') body={last_success:'2026-10-11T02:00:00',status:'ok'};
    if (p==='/api/knowledge/stats') body={total_documents:785};
    if (p==='/api/health') body={ok:true};
    if (p==='/api/location/resolve') {
      await new Promise(resolve=>setTimeout(resolve,70));
      body={ok:true,location:{lat:31.228,lng:121.475,accuracy_m:26,coordinate_system:'gcj02',source:'browser',city:'上海',detail:'上海市浦东新区测试地点',acquired_at:Date.now(),precision:'exact',error_code:''}};
    }
    await route.fulfill({status:200,contentType:'application/json',body:JSON.stringify(body)});
  });
  try {
    await page.goto('https://green-agent.test/');
    await page.locator('#eco-companion-stage').waitFor({state:'visible'});
    assert.equal(await page.locator('#eco-companion').getAttribute('data-state'), 'idle');
    await page.locator('#eco-companion-bubble').click();
    assert.match(await page.locator('#message-input').inputValue(), /低碳|绿色/);
    await page.locator('#message-input').fill('');
    await page.locator('#eco-companion-stage').click();
    assert.equal(await page.locator('#eco-companion').getAttribute('data-state'), 'happy');
    await page.locator('#eco-companion-toggle').click();
    assert(await page.locator('#eco-companion').evaluate(el => el.classList.contains('is-compact')));
    await page.locator('#eco-companion-toggle').click();
    await page.locator('#profile-domain-overview').waitFor({state:'attached'});
    await page.locator('[data-tab="profile"]').click();
    assert.match(await page.locator('#profile-domain-overview').innerText(), /上海浦东新区/);
    await page.getByRole('tab',{name:'兴趣与回答偏好',exact:true}).click();
    assert.match(await page.locator('#profile-domain-overview').innerText(), /待确认/);
    await page.getByRole('tab',{name:'基础与家庭',exact:true}).click();
    await page.screenshot({path:path.join(root,'.dev-run/beta-profile-desktop.png'),fullPage:true});
    await page.locator('[onclick="openProfileIntake()"]').click();
    await page.locator('#intake-value').fill('上海浦东新区');
    await page.locator('#intake-next').click();
    await page.locator('.beta-option').click(); await page.locator('#intake-next').click();
    await page.locator('#intake-skip').click();
    await page.locator('#intake-value').fill('3'); await page.locator('#intake-next').click();
    for(let i=0;i<4;i++) await page.locator('#intake-skip').click();
    await page.locator('#profile-intake-dialog').waitFor({state:'detached'});
    assert.equal(submissions.length,1);
    assert.equal(submissions[0].answers.family_size,3);
    assert.deepEqual(submissions[0].answers.primary_interests,['energy_saving']);
    assert(submissions[0].skipped_fields.includes('priority'));
    await page.locator('#header-more summary').click();
    await page.locator('[onclick="showApiKeyModal()"]').click();
    await page.locator('#api-model-input').fill('deepseek-reasoner');
    await page.locator('#api-key-modal .btn-save').click();
    assert.equal(modelUpdates[0].model,'deepseek-reasoner');
    assert(!('api_key' in modelUpdates[0]));
    await page.locator('[data-tab="policy"]').click();
    await page.locator('#policy-type-filter').waitFor();
    assert.equal(await page.locator('.policy-card').count(),2);
    assert.equal(await page.locator('a[href^="javascript:"]').count(),0);
    await page.locator('#policy-type-filter').selectOption('news');
    assert.equal(await page.locator('.policy-card').count(),1);
    await page.screenshot({path:path.join(root,'.dev-run/beta-policy-desktop.png'),fullPage:true});
    await page.locator('[data-tab="chat"]').click();
    await page.locator('#voice-input-button').click();
    await page.evaluate(()=>testRecognition.onresult({resultIndex:0,results:[Object.assign([{transcript:'规划低碳出行'}],{isFinal:true})]}));
    await page.locator('#voice-input-button').click();
    assert.equal(await page.locator('#message-input').inputValue(),'规划低碳出行');
    assert.equal(await page.locator('.message.user').count(),0);
    await page.locator('#header-more').evaluate(el=>el.open=true);
    await page.locator('#browser-location-button').click();
    await page.waitForFunction(()=>document.querySelector('#browser-location-button').disabled===false);
    assert.equal(await page.locator('#header-more').getAttribute('open'),null);
    await page.locator('#header-more summary').click();
    const gps=await page.evaluate(()=>({loc:readBrowserLocation(),options:testGPSOptions}));
    assert.equal(gps.options.enableHighAccuracy,true);
    assert.equal(gps.loc.coordinate_system,'gcj02');
    assert.equal(gps.loc.accuracy_m,26);
    assert.match(await page.locator('#browser-location-detail').innerText(), /浦东新区.*26/);
    await page.setViewportSize({width:390,height:844});
    await page.locator('[data-tab="profile"]').click();
    await page.screenshot({path:path.join(root,'.dev-run/beta-profile-mobile.png'),fullPage:true});
    assert.equal(errors.length,0,errors.join('\n'));
    console.log('PASS: live DOM profile provenance, progressive intake, model switch, policy/news source filtering, voice draft, await GPS normalization, mobile render');
  } finally {await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
