const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {chromium} = require('playwright');

(async () => {
  const root = path.resolve(__dirname, '..');
  const questions = JSON.parse(fs.readFileSync(path.join(root, '.dev-run/onboarding-questions.json'), 'utf8'));
  const browser = await chromium.launch({headless:true,channel:'msedge'});
  const page = await browser.newPage({viewport:{width:1280,height:900}});
  const submissions = [], errors = [];
  const artifacts = path.join(root,'tests/.artifacts/onboarding-choices-20261029');
  fs.mkdirSync(artifacts,{recursive:true});
  page.on('pageerror',error=>errors.push(error.message));
  await page.addInitScript(()=>{
    localStorage.setItem('green_agent_session_id','synthetic-session');
    localStorage.setItem('green_agent_account_id','synthetic-account');
    localStorage.setItem('green_agent_user_id','synthetic-user');
  });
  await page.route('**/*',async route=>{
    const p=new URL(route.request().url()).pathname;
    if(p==='/' || /\.(js|css|png|jpg)$/.test(p)){
      const file=path.join(root,'web',p==='/'?'index.html':path.basename(p));
      if(!fs.existsSync(file))return route.abort();
      const contentType=p.endsWith('.js')?'application/javascript':p.endsWith('.css')?'text/css':p.endsWith('.png')?'image/png':p.endsWith('.jpg')?'image/jpeg':'text/html';
      return route.fulfill({status:200,contentType,body:fs.readFileSync(file)});
    }
    let body={};
    if(p==='/api/auth/check')body={valid:true,username:'测试用户',user_id:'synthetic-user'};
    if(p==='/api/onboarding/status')body={completed:true,step:8};
    if(p==='/api/onboarding/questions')body={version:2,questions};
    if(p==='/api/onboarding/submit'){submissions.push(route.request().postDataJSON());body={success:true};}
    if(p.startsWith('/api/profile/'))body={profile:{basic_info:{},eco_profile:{},statistics:{}}};
    if(p.startsWith('/api/personalization/'))body={context:{primary_interests:[],profile_summary:{fields:{}}}};
    await route.fulfill({status:200,contentType:'application/json',body:JSON.stringify(body)});
  });
  async function open(){await page.evaluate(()=>window.openProfileIntake());await page.locator('#intake-region-0').waitFor();}
  async function finish(){for(let i=0;i<5;i++)await page.locator('#intake-skip').click();await page.locator('#profile-intake-dialog').waitFor({state:'detached'});}
  async function noOverflow(){assert(await page.locator('#profile-intake-dialog .beta-dialog-panel').evaluate(el=>el.scrollWidth<=el.clientWidth+1));}
  try{
    await page.goto('https://green-agent.test/');
    await page.waitForFunction(()=>typeof window.openProfileIntake==='function');
    await open();
    assert.equal(await page.locator('#intake-options input').count(),0,'Region must be selection');
    await page.locator('#intake-region-0').selectOption({label:'上海市'});
    await page.locator('#intake-next').click();
    assert.match(await page.locator('#intake-error').innerText(),/请选择城市/);
    await page.locator('#intake-region-1').selectOption({label:'上海市'});
    await page.locator('#intake-region-2').selectOption({label:'浦东新区'});
    await page.locator('#intake-next').click();await page.locator('#intake-prev').click();
    assert.equal(await page.locator('#intake-region-2 option:checked').innerText(),'浦东新区');
    for(const width of [1280,390,320]){await page.setViewportSize({width,height:844});await noOverflow();await page.screenshot({path:path.join(artifacts,`region-${width}.png`)});}
    await page.locator('#intake-region-0').selectOption({label:'广东省'});
    assert.equal(await page.locator('#intake-region-1').inputValue(),'');
    assert.equal(await page.locator('#intake-region-2').inputValue(),'');
    await page.locator('#intake-region-1').selectOption({label:'东莞市'});
    assert(await page.locator('#intake-region-2').isDisabled());
    await page.locator('#intake-region-0').selectOption({label:'海南省'});
    assert.equal(await page.locator('#intake-region-1 option', {hasText:'省直辖县级行政区划'}).count(),0);
    await page.locator('#intake-region-1').selectOption({label:'文昌市'});
    await page.locator('#intake-region-0').selectOption({label:'香港特别行政区'});
    assert(await page.locator('#intake-region-1').isDisabled());
    await page.locator('#intake-region-0').selectOption({label:'广东省'});
    await page.locator('#intake-region-1').selectOption({label:'东莞市'});
    await page.locator('#intake-next').click();await page.locator('#intake-skip').click();
    await page.getByRole('button',{name:'其他',exact:true}).click();
    await page.locator('#intake-next').click();assert.match(await page.locator('#intake-error').innerText(),/请填写其他/);
    await page.locator('#intake-other-value').fill('长'.repeat(121));await page.locator('#intake-next').click();
    assert.equal(await page.locator('#intake-other-value').getAttribute('aria-invalid'),'true');
    await page.locator('#intake-other-value').fill('🙂'.repeat(120));await page.locator('#intake-other-value').press('Enter');
    await page.locator('#intake-prev').click();
    assert.equal(await page.locator('#intake-other-value').inputValue(),'🙂'.repeat(120));
    const custom='照顾老人，避免长时间步行';
    await page.locator('#intake-other-value').fill(custom);
    await page.getByRole('button',{name:'其他',exact:true}).click();
    assert.equal(await page.locator('#intake-other-value').inputValue(),custom);
    await page.locator('#intake-next').click();await page.locator('#intake-prev').click();
    assert.equal(await page.locator('#intake-other-value').inputValue(),custom);
    for(const width of [390,1280]){await page.setViewportSize({width,height:900});await noOverflow();await page.screenshot({path:path.join(artifacts,`priority-${width}.png`)});}
    await page.locator('#intake-next').click();await finish();
    assert.equal(submissions[0].answers.region,'广东省东莞市');
    assert.deepEqual(submissions[0].answers.priority,{choice:'other',text:custom});
    await open();await page.locator('#intake-skip').click();await page.locator('#intake-skip').click();
    await page.getByRole('button',{name:'其他',exact:true}).click();await page.locator('#intake-other-value').fill('不应提交的草稿');
    await page.getByRole('button',{name:'省钱',exact:true}).click();
    assert.equal(await page.locator('#intake-other-value').count(),0);
    await page.locator('#intake-next').click();await finish();
    assert.equal(submissions[1].answers.priority,'money');assert(submissions[1].skipped_fields.includes('region'));
    await open();await page.locator('#intake-skip').click();await page.locator('#intake-skip').click();
    await page.getByRole('button',{name:'其他',exact:true}).click();await page.locator('#intake-other-value').fill('跳过的草稿');
    await page.locator('#intake-skip').click();await finish();
    assert(!('priority' in submissions[2].answers));assert(submissions[2].skipped_fields.includes('priority'));
    assert.deepEqual(errors,[]);
    console.log('PASS: real question schema, cascading region selection, city-only, parent reset, retained drafts, custom/standard/skip submissions, 320/390/1280 layout');
  }finally{await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
