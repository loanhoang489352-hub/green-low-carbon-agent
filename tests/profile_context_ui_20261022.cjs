const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {chromium} = require('playwright');
const root = path.resolve(__dirname, '..');
const gate = () => {let resolve; const promise = new Promise(done => resolve = done); return {promise, resolve};};

(async () => {
  const browser = await chromium.launch({channel: 'msedge', headless: true});
  const context = await browser.newContext({viewport: {width: 1280, height: 960}});
  const page = await context.newPage();
  const errors = [], profileGates = [], domainGates = [], historyGates = [], submissions = [];
  let profileMode = 'normal', domainMode = false, historyMode = false, jobGate = null, profileReads = 0;
  let summary = '合成家庭当前资料', revision = 'revision-initial', commitStatus = 'saved';
  let synthesisStatus = 'running', wikiReads = 0, wikiHash = 'wiki-initial';
  page.on('pageerror', error => errors.push(error.message));
  await context.addInitScript(() => {
    localStorage.setItem('green_agent_session_id', 'synthetic-token');
    localStorage.setItem('green_agent_user_id', 'synthetic-user');
    localStorage.setItem('green_agent_account_id', 'synthetic-account');
    // Accelerate only the bounded Wiki polling timer. Requests/rendering remain real.
    const timeout = window.setTimeout;
    window.setTimeout = (fn, ms, ...args) => timeout(fn, ms === 4000 ? 100 : ms, ...args);
  });
  function ctx(text = summary, rev = revision) {
    return {profile_revision: rev, household_summary: {summary: text, revision: rev, fields: [
      {name: 'monthly_water_bill', label: '每月水费', value: 0, display: '0 元', status: 'confirmed', source: 'chat_explicit', confirmed_at: '2026-10-22T10:10:10'},
      {name: 'uses_gas', label: '使用燃气', value: false, status: 'confirmed', source: 'chat_explicit'},
      {name: 'shower_minutes', label: '单次淋浴时长', value: 8, display: '约 8 分钟', status: 'estimated', estimated: true, period: 'per_shower', source_label: '对话明确提供', observed_at: '2026-10-22T10:20:30'},
      {name: 'appliances', label: '已有家电', value: ['冰箱', '<script>danger</script>'], status: 'confirmed', source: 'user_form'},
      {name: 'shower_flow_lpm', label: '花洒流量', value: null, display: '暂不清楚', status: 'unknown', source_label: '补充问答'},
      {name: 'water_price_per_m3', label: '水价', value: null, display: '已跳过', status: 'skipped', source_label: '补充问答'}
    ]}};
  }
  await page.route('**/*', async route => {
    const request = route.request(), url = new URL(request.url()), p = url.pathname;
    if (url.origin !== 'https://profile-context.test') return route.abort();
    if (!p.startsWith('/api/')) {
      const file = path.join(root, 'web', p === '/' ? 'index.html' : path.basename(p));
      return fs.existsSync(file) ? route.fulfill({path: file}) : route.fulfill({status: 404, body: ''});
    }
    let data = {};
    if (p === '/api/auth/check') data = {valid: true, username: '合成测试账户', user_id: 'synthetic-user'};
    else if (p.startsWith('/api/personalization/')) {
      assert.equal(request.headers().authorization, 'Bearer synthetic-token');
      ++profileReads;
      if (profileMode === 'hold') {
        const pending = gate(); profileGates.push(pending); await pending.promise;
        data = {context: ctx(pending.text, pending.revision)};
      } else data = {context: ctx()};
    } else if (p.startsWith('/api/profile/') && !p.startsWith('/api/profile/wiki/')) {
      if (domainMode) {
        const pending=gate();domainGates.push(pending);await pending.promise;
        data={profile:{},domain_summary:{domains:{travel:{label:'出行',fields:[{field:'commute_mode',label:'通勤方式',value:pending.value,status:'confirmed'}]}}}};
      } else data={profile:{},domain_summary:{domains:{home_energy:{label:'家庭能源',fields:[{field:'monthly_gas_bill',label:'每月燃气费',value:80,status:'estimated',estimated:true,period:'month',source:'chat_explicit',updated_at:'2026-10-22T10:20:30'}]}}}};
    } else if (p === '/api/conversation/history') {
      const pending = gate(); historyGates.push(pending);
      if (historyMode) await pending.promise;
      data = {history: [{role: 'assistant', content: 'SYNTHETIC_OLD_HISTORY'}]};
    } else if (p === '/api/chat/capabilities') data = {transport: 'polling'};
    else if (p === '/api/chat/jobs') {
      submissions.push(request.postDataJSON()); data = {job_id: 'synthetic_job_1234567890', status: 'running'};
    } else if (p.startsWith('/api/chat/jobs/')) {
      if (jobGate) await jobGate.promise;
      data = {status: 'done', cursor: 0, events: [], result: {
        message: '合成回答已完成', conversation_id: 'synthetic-new-conversation', profile_updates: {},
        personalization: {profile_commit: {status: commitStatus, updated_fields: ['shower_minutes'], revision}}
      }};
    } else if (p === '/api/profile/wiki/status') {
      ++wikiReads;
      data = {ok: true, enabled: true, page_count: 2, profile_revision: revision,
        last_success_at: '2026-10-22T10:30:00+08:00', synthesis: [{domain: 'home_energy', status: synthesisStatus, profile_revision: revision}]};
    } else if (p === '/api/profile/wiki/pages') data = {ok: true, pages: [
      {page_id: 'index', title: '合成画像总览 ' + wikiHash, kind: 'confirmed_projection', profile_revision: revision, content_hash: wikiHash},
      {page_id: 'manual.notes', title: '我的补充', kind: 'user_note', content_hash: 'note-hash'}
    ]};
    else if (p === '/api/profile/wiki/page') {
      const body = request.postDataJSON(); data = {ok: true, page: {
        page_id: body.page_id, title: body.page_id === 'index' ? '合成画像总览' : '我的补充',
        kind: body.page_id === 'index' ? 'confirmed_projection' : 'user_note', content: body.page_id === 'index' ? '合成页面 ' + wikiHash : '原始补充', content_hash: 'note-hash', links: []
      }};
    } else if (p === '/api/profile/wiki/sync') data = {ok: true, scan: {issues: []}};
    return route.fulfill({contentType: 'application/json', body: JSON.stringify(data)});
  });
  try {
    await page.goto('https://profile-context.test/');
    await page.getByText('合成测试账户', {exact: true}).waitFor();
    await page.locator('#profile-container .household-profile-field').first().waitFor({state: 'attached'});
    const fields = page.locator('#profile-container');
    assert.match(await fields.innerText(), /0 元/);
    assert.match(await fields.locator('[data-field="uses_gas"]').innerText(), /否/);
    assert.match(await fields.locator('[data-field="shower_minutes"]').innerText(), /用户估计.*对话明确提供.*每次淋浴.*2026-10-22 10:20:30/s);
    assert.equal(await fields.locator('script').count(), 0);
    assert.match(await fields.locator('[data-field="shower_flow_lpm"]').innerText(), /未知，不重复追问/);
    assert.match(await fields.locator('[data-field="water_price_per_m3"]').innerText(), /已跳过，不重复追问/);
    assert.equal(await fields.getAttribute('data-profile-revision'), 'revision-initial');
    await fields.locator('#profile-domain-overview .beta-fact').first().waitFor({state:'attached'});
    assert.match(await fields.locator('#profile-domain-overview').innerText(),/约 80.*用户估计.*每月.*2026-10-22 10:20:30/s);
    console.log('PASS complete fields: zero, false, estimate/source/period/time, escaped values and revision');

    profileMode = 'hold';
    await page.evaluate(() => {window.__olderProfile = loadProfile(); window.__newerProfile = loadProfile();});
    await page.waitForFunction(() => true);
    while (profileGates.length < 2) await new Promise(resolve => setTimeout(resolve, 10));
    profileGates[1].text = 'SYNTHETIC_NEW'; profileGates[1].revision = 'revision-new'; profileGates[1].resolve();
    await page.evaluate(() => window.__newerProfile);
    profileGates[0].text = 'SYNTHETIC_OLD'; profileGates[0].revision = 'revision-old'; profileGates[0].resolve();
    await page.evaluate(() => window.__olderProfile);
    assert.match(await fields.innerText(), /SYNTHETIC_NEW/);
    assert.doesNotMatch(await fields.innerText(), /SYNTHETIC_OLD/);
    assert.equal(await fields.getAttribute('data-profile-revision'), 'revision-new');
    profileMode = 'normal';
    console.log('PASS same-account reverse responses cannot roll back profile values/revision');

    domainMode=true;
    await page.evaluate(()=>{window.__domainA=loadProfile();});
    while(domainGates.length<1)await new Promise(resolve=>setTimeout(resolve,10));
    await page.evaluate(()=>{window.__domainB=loadProfile();});
    while(domainGates.length<2)await new Promise(resolve=>setTimeout(resolve,10));
    domainGates[1].value='SYNTHETIC_DOMAIN_NEW';domainGates[1].resolve();await page.evaluate(()=>window.__domainB);
    domainGates[0].value='SYNTHETIC_DOMAIN_OLD';domainGates[0].resolve();await page.evaluate(()=>window.__domainA);
    assert.match(await fields.innerText(),/SYNTHETIC_DOMAIN_NEW/);
    assert.doesNotMatch(await fields.innerText(),/SYNTHETIC_DOMAIN_OLD/);
    assert.equal(await fields.locator('[data-field="monthly_water_bill"]').count(),1,'domain wrapper preserves complete household view');
    domainMode=false;
    console.log('PASS extra domain-profile wrapper rejects delayed old reads and preserves full household view');

    historyMode = true;
    await page.evaluate(() => {window.__pendingHistory = openConversation('synthetic-old-conversation');});
    while (!historyGates.length) await new Promise(resolve => setTimeout(resolve, 10));
    await page.evaluate(() => startNewConversation());
    historyGates[0].resolve(); await page.evaluate(() => window.__pendingHistory);
    assert.deepEqual(await page.evaluate(() => [conversationId, _forceNewConversation]), [null, true]);
    assert.doesNotMatch(await page.locator('#chat-container').innerText(), /SYNTHETIC_OLD_HISTORY/);
    console.log('PASS pending historical navigation cannot take over a new conversation');

    await page.evaluate(() => {window.__pendingHistory = openConversation('synthetic-old-conversation');});
    while (historyGates.length < 2) await new Promise(resolve => setTimeout(resolve, 10));
    jobGate = gate(); const before = profileReads;
    await page.locator('#message-input').fill('合成消息：补充我的家庭资料');
    await page.evaluate(() => {window.__send = sendMessage();});
    while (!submissions.length) await new Promise(resolve => setTimeout(resolve, 10));
    historyGates[1].resolve(); await page.evaluate(() => window.__pendingHistory);
    assert.doesNotMatch(await page.locator('#chat-container').innerText(), /SYNTHETIC_OLD_HISTORY/);
    assert.equal(submissions[0].start_new, true);
    summary = '本轮同步保存的新家庭资料'; revision = 'revision-chat'; jobGate.resolve();
    await page.evaluate(() => window.__send);
    await page.waitForFunction(() => document.getElementById('profile-container').dataset.profileRevision === 'revision-chat');
    assert.ok(profileReads > before);
    assert.match(await fields.innerText(), /本轮同步保存的新家庭资料/);
    assert.match(await page.locator('#indicator-text').innerText(), /本轮信息已保存/);
    console.log('PASS send invalidates historical navigation; done refreshes profile using commit despite empty profile_updates');

    await page.evaluate(() => refreshProfileAfterChat({personalization: {profile_commit: {status: 'failed', updated_fields: []}}}, identityEpoch));
    assert.match(await page.locator('#indicator-text').innerText(), /本轮信息未保存/);
    console.log('PASS failed fact commit is not reported as saved');

    await page.evaluate(() => openProfileWiki());
    const panel = page.locator('.wiki-panel');
    await panel.getByRole('heading', {name: '合成画像总览'}).waitFor();
    await panel.locator('.wiki-sync-detail summary').click();
    assert.match(await panel.locator('#wiki-facts-state').innerText(), /模型总结单独在后台生成/);
    wikiHash = 'wiki-after-background'; synthesisStatus = 'success';
    await panel.locator('.graph-node-list button').filter({hasText:'合成画像总览 wiki-after-background'}).waitFor();
    assert.match(await panel.locator('.wiki-synthesis').innerText(), /已生成/);
    console.log('PASS open Wiki updates background state and changed current page independently of confirmed facts');

    synthesisStatus = 'running';
    await panel.getByRole('button', {name: '同步与检查', exact: true}).click();
    await panel.getByRole('button', {name: '我的补充', exact: true}).first().click();
    await panel.getByRole('textbox', {name: 'Wiki补充说明'}).fill('合成草稿应被保留');
    wikiHash = 'wiki-another-change';
    await page.waitForTimeout(250);
    assert.equal(await panel.getByRole('textbox', {name: 'Wiki补充说明'}).inputValue(), '合成草稿应被保留');
    const boundedStart = wikiReads;
    await page.waitForTimeout(2000);
    assert.ok(wikiReads - boundedStart <= 15, 'automatic polling has a fixed request budget');
    assert.match(await panel.locator('#wiki-status').innerText(), /自动刷新已暂停/);
    await panel.getByRole('button', {name: '关闭', exact: true}).click();
    await page.waitForTimeout(200); const closedCount = wikiReads;
    await page.waitForTimeout(250); assert.equal(wikiReads, closedCount);
    assert.deepEqual(errors, []);
    console.log('PASS bounded polling preserves edit drafts and stops on close; no page errors');
    const artifacts = path.join(root, 'tests', '.artifacts', 'profile-context-20261022');
    fs.mkdirSync(artifacts, {recursive: true});
    await page.locator('.tab[data-tab="profile"]').click();
    await page.setViewportSize({width: 390, height: 844});
    await fields.locator('[data-field="shower_minutes"]').scrollIntoViewIfNeeded();
    await page.screenshot({path: path.join(artifacts, 'profile-mobile.png'), fullPage: true});
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth > innerWidth + 1);
    assert.equal(overflow, false, 'mobile profile has no horizontal overflow');
    console.log('PASS mobile 390px profile layout');
  } catch(error) {
    console.error('UI diagnostic', JSON.stringify({errors,profileReads,profileHtml:await page.locator('#profile-container').innerHTML().catch(()=>''),url:page.url()}));
    throw error;
  } finally {await browser.close();}
})().catch(error => {console.error(error); process.exitCode = 1;});
