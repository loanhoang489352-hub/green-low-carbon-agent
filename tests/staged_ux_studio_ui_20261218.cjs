/**
 * Headless Edge browser E2E & visual verification for U1-A / U2-A / U3-A / U4-A:
 *   1. Energy draft: 0 top iframe, 0 UtilityMixer, 0 TheoryShowcase, 0 duplicate recommendations,
 *      prominent [✓ 确认此方案并生成完整报告] CTA, .message-feedback strictly at bottom.
 *   2. Energy confirmed: 44px collapsed Studio dock by default, single HTML report link,
 *      Tab 1 UtilityMixer live-syncs Slot 3 .energy-card in-place + saves weights,
 *      Tab 2 Action Closure passes real plan_id on check-in + Energy barriers + .ics,
 *      on-demand sandbox <dialog> opens & closes cleanly.
 *   3. Travel choosing (intra-city + multi-day stop): 0 Studio, 0 If-Then, 0 Mixer,
 *      prominent [✓ 确认按此方案出发] button on route card, dynamic AMap mode mapping.
 *   4. Travel confirmed (intra-city + multi-day strategies): 44px collapsed Studio dock,
 *      Tab 1 UtilityMixer live-syncs .travel-card tiles + map focus,
 *      Tab 2 uses Travel-specific barriers (zero Energy shower/appliance copy leakage),
 *      confirmed multi-day strategies mount UtilityMixer too.
 *   5. Desktop (1280x860) & Mobile (390x844): 0 console/page errors, 0 horizontal overflow.
 */
const http = require('http');
const fs = require('fs');
const path = require('path');
const { chromium } = require('playwright');

const ROOT = path.resolve(__dirname, '..');
const WEB_DIR = path.join(ROOT, 'web');
const OUT_DIR = path.join(ROOT, '.dev-run', 'staged-ux-20261218');
fs.mkdirSync(OUT_DIR, { recursive: true });

const MIME = {
  '.html': 'text/html; charset=utf-8',
  '.js': 'application/javascript; charset=utf-8',
  '.css': 'text/css; charset=utf-8',
  '.svg': 'image/svg+xml',
  '.png': 'image/png',
  '.jpg': 'image/jpeg',
  '.json': 'application/json; charset=utf-8',
};

function startServer() {
  return new Promise((resolve) => {
    const server = http.createServer((req, res) => {
      const cleanPath = (req.url || '/').split('?')[0];
      if (cleanPath === '/' || cleanPath === '/index.html') {
        res.writeHead(200, { 'Content-Type': 'text/html; charset=utf-8' });
        res.end(fs.readFileSync(path.join(WEB_DIR, 'index.html')));
        return;
      }
      const fp = path.join(WEB_DIR, cleanPath.replace(/^\/+/, ''));
      if (fp.startsWith(WEB_DIR) && fs.existsSync(fp) && fs.statSync(fp).isFile()) {
        res.writeHead(200, { 'Content-Type': MIME[path.extname(fp)] || 'application/octet-stream' });
        res.end(fs.readFileSync(fp));
        return;
      }
      res.writeHead(200, { 'Content-Type': 'application/json; charset=utf-8' });
      res.end(JSON.stringify({ ok: true }));
    });
    server.listen(0, '127.0.0.1', () => resolve({ server, url: `http://127.0.0.1:${server.address().port}` }));
  });
}

function assert(cond, msg) {
  if (!cond) throw new Error('ASSERTION FAILED: ' + msg);
}

(async () => {
  const { server, url } = await startServer();
  const browser = await chromium.launch({ channel: 'msedge', headless: true });
  const errors = [];
  const checkinPayloads = [];
  const savedWeights = [];

  try {
    const ctx = await browser.newContext({ viewport: { width: 1280, height: 860 } });
    const page = await ctx.newPage();
    page.on('pageerror', (e) => errors.push('PAGEERROR: ' + e.message));
    page.on('console', (msg) => { if (msg.type() === 'error') errors.push('CONSOLE: ' + msg.text()); });

    await page.addInitScript(() => {
      try {
        localStorage.setItem('green_agent_session_id', 'staged-test-token');
        localStorage.setItem('green_agent_account_id', 'u-staged');
        localStorage.setItem('green_agent_username', 'StagedTester');
      } catch (_) {}
    });

    await page.route('**/api/**', async (route) => {
      const req = route.request();
      const u = req.url();
      if (u.includes('/api/utility-weights')) {
        if (req.method() === 'POST') {
          const b = JSON.parse(req.postData() || '{}');
          savedWeights.push(b);
          await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ ok: true, weights: b.weights }) });
          return;
        }
        await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ ok: true, weights: null }) });
        return;
      }
      if (u.includes('/api/behavior/quick-checkin')) {
        const b = JSON.parse(req.postData() || '{}');
        checkinPayloads.push(b);
        await route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify({
            ok: true, recorded: true,
            adaptive_difficulty: {
              band: 'stretch', max_difficulty: 3, posterior_mean: 0.78,
              eligible_successes: 5, eligible_failures: 0,
              posterior: { alpha: 7, beta: 2, mean: 0.78 },
              reason: '近 5 次可行动日全部完成，升级进阶档位。'
            },
            message: '打卡已写入真实方案。'
          }),
        });
        return;
      }
      if (u.includes('/api/behavior/barrier-rescue')) {
        const b = JSON.parse(req.postData() || '{}');
        await route.fulfill({
          status: 200, contentType: 'application/json',
          body: JSON.stringify({
            ok: true, barrier: b.barrier,
            adaptation: { coaching_notes: ['已为你切换零舒适损失微步方案。'], step_down_variants: { a: '先试午后调高0.5°C' } },
            if_then_plan: { fallback: '遇阻随时恢复原设定，不计失败' },
          }),
        });
        return;
      }
      if (u.includes('/api/auth/check')) {
        await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ valid: true, username: 'StagedTester', user_id: 'u-staged' }) });
        return;
      }
      if (u.includes('/api/knowledge/stats') || u.includes('/api/stats')) {
        await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ rag_enabled: true, knowledge_base_files: 62, total_documents: 62, rag_stats: { vector_store_count: 953, bm25_doc_count: 791 } }) });
        return;
      }
      await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ ok: true, conversations: [], count: 0 }) });
    });

    await page.goto(url, { waitUntil: 'domcontentloaded' });
    await page.waitForFunction(() => Boolean(window.TheoryShowcase && window.TheoryShowcase.version === 'theory-showcase-v2' && typeof window.addMessage === 'function'), { timeout: 10000 });

    // ========== SCENARIO 1: ENERGY DRAFT (Zero premature iframe / mixer / studio / check-in) ==========
    const draftInfo = await page.evaluate(() => {
      document.getElementById('welcome')?.classList.add('hidden');
      const energyDraftTr = {
        request_kind: 'energy',
        energy: {
          schema_version: 1, plan_stage: 'draft', plan_status: 'draft', plan_id: 'ep-draft-1',
          priority: 'comfort', title: '家庭节能行动方案 · 保持舒适优先', default_variant: 'recommended',
          basis: '按已确认的3人家庭及空调、冰箱、洗衣机筛选。',
          estimate_note: '年度情景估算，不代表保证收益。',
          weights: { cost: 0.1, carbon: 0.1, comfort: 0.65, effort: 0.15 },
          utility_rows: [
            { id: 'ac_clean_filter', title: '定期清洗空调滤网', cny: 60, co2: 50, comfort_norm: 0.95, effort_norm: 0.9, soft_penalized: false },
            { id: 'ac_temp_up_1c', title: '夏季空调温度上调 1°C', cny: 180, co2: 260, comfort_norm: 0.42, effort_norm: 0.75, soft_penalized: true },
          ],
          variants: {
            recommended: { title: '本次推荐', description: '先选 1 项低摩擦试水', actions: [
              { id: 'ac_clean_filter', title: '定期清洗空调滤网', description: '保持出风通畅零舒适损失', estimate_label: '约 ¥60 · 50 kgCO₂/年', fit_reason: '零舒适损失', source_ref: '国标参考' },
              { id: 'ac_temp_up_1c', title: '夏季空调温度上调 1°C', description: '配合微风模式', estimate_label: '约 ¥180 · 260 kgCO₂/年', fit_reason: '高减碳潜力', source_ref: '发改委参考' },
            ]},
            carbon: { title: '减碳优先', description: '减碳量优先', actions: [
              { id: 'ac_temp_up_1c', title: '夏季空调温度上调 1°C', description: '配合微风模式', estimate_label: '约 ¥180 · 260 kgCO₂/年', fit_reason: '减碳最高', source_ref: '发改委参考' },
            ]},
          },
        },
      };
      addMessage('assistant', '**家庭节能建议 · 保持舒适优先**\n\n1. **定期清洗空调滤网**：零舒适损失。\n2. **夏季空调温度上调 1°C**：高减碳潜力。\n\n满意后点击下方「确认此方案并生成完整报告」。',
        ['确认方案并生成完整报告', '补充精算信息'], [], [{ action: '定期清洗空调滤网' }], energyDraftTr, null, [{ step: 'energy', title: '筛选家庭措施' }], false);
      const msg = document.querySelector('#chat-container .message.assistant:last-of-type');
      mountAssistantExtras(msg, { plan_stage: 'draft', plan_id: 'ep-draft-1', constraint_application: { kept_ids: ['ac_clean_filter'] } }, energyDraftTr);
      const content = msg.querySelector('.message-content');
      const children = Array.from(content.children).map((c) => c.className);
      return {
        children,
        iframeCount: msg.querySelectorAll('iframe').length,
        mixerCount: msg.querySelectorAll('.umx').length,
        studioCount: msg.querySelectorAll('.thx-card').length,
        intentCount: msg.querySelectorAll('.codex-intent-card').length,
        dupRecsCount: msg.querySelectorAll('.recommendations').length,
        confirmBtnText: msg.querySelector('.energy-confirm-btn')?.textContent || '',
        feedbackIsLast: content.lastElementChild?.classList.contains('msg-slot-footer') && content.lastElementChild.querySelector('.message-feedback') !== null,
      };
    });
    assert(draftInfo.iframeCount === 0, 'Energy draft MUST have 0 inline iframes, got ' + draftInfo.iframeCount);
    assert(draftInfo.mixerCount === 0, 'Energy draft MUST have 0 UtilityMixer, got ' + draftInfo.mixerCount);
    assert(draftInfo.studioCount === 0, 'Energy draft MUST have 0 TheoryShowcase, got ' + draftInfo.studioCount);
    assert(draftInfo.intentCount === 0, 'Energy draft MUST have 0 codex-intent-card, got ' + draftInfo.intentCount);
    assert(draftInfo.dupRecsCount === 0, 'Energy draft MUST suppress duplicate .recommendations');
    assert(draftInfo.confirmBtnText.includes('确认此方案'), 'Energy draft MUST display confirm CTA');
    assert(draftInfo.feedbackIsLast, 'Feedback bar MUST be strictly inside bottom footer slot');
    await page.screenshot({ path: path.join(OUT_DIR, '01_energy_draft_desktop.png'), fullPage: false });

    // ========== SCENARIO 2: ENERGY CONFIRMED (44px collapsed dock -> live sync -> real plan_id check-in -> dialog) ==========
    const confInit = await page.evaluate(() => {
      document.getElementById('chat-container').innerHTML = '';
      const energyConfTr = {
        request_kind: 'energy',
        energy: {
          schema_version: 1, plan_stage: 'confirmed', plan_status: 'active', plan_id: 'ep-active-99',
          priority: 'comfort', title: '家庭节能行动方案 · 保持舒适优先', default_variant: 'recommended',
          basis: '按已确认的3人家庭及空调、冰箱、洗衣机筛选。',
          estimate_note: '年度情景估算，不代表保证收益。',
          weights: { cost: 0.1, carbon: 0.1, comfort: 0.65, effort: 0.15 },
          utility_rows: [
            { id: 'ac_clean_filter', title: '定期清洗空调滤网', cny: 60, co2: 50, comfort_norm: 0.95, effort_norm: 0.9, soft_penalized: false },
            { id: 'ac_temp_up_1c', title: '夏季空调温度上调 1°C', cny: 180, co2: 260, comfort_norm: 0.42, effort_norm: 0.75, soft_penalized: true },
          ],
          variants: {
            recommended: { title: '本次推荐', description: '已锁定方案', actions: [
              { id: 'ac_clean_filter', title: '定期清洗空调滤网', description: '保持出风通畅零舒适损失', estimate_label: '约 ¥60 · 50 kgCO₂/年', fit_reason: '零舒适损失', source_ref: '国标参考' },
              { id: 'ac_temp_up_1c', title: '夏季空调温度上调 1°C', description: '配合微风模式', estimate_label: '约 ¥180 · 260 kgCO₂/年', fit_reason: '高减碳潜力', source_ref: '发改委参考' },
            ]},
          },
        },
      };
      const pers = {
        plan_stage: 'confirmed', plan_id: 'ep-active-99',
        html_report_url: '/api/reports/by-user/u-staged/2026/12/energy_plan_ep99.html',
        belief_projection: { effective_priority: 'comfort', active_facts: { family_size: 3 }, baseline_habits: ['led'], expired_or_lifted_constraints: ['wash_night'] },
        behavior_scaffold: {
          stage: '准备', perceived_control: 'high',
          if_then_plan: { cue: '周末打扫客厅时', action: '取下空调滤网冲洗晾干', fallback: '只清洁够得到的内机' },
          adaptive_difficulty: { band: 'steady', max_difficulty: 2, posterior_mean: 0.5, eligible_successes: 1, eligible_failures: 1, posterior: { alpha: 3, beta: 3, mean: 0.5 }, reason: '稳态推进' },
        },
      };
      addMessage('assistant', '✅ **已确认并激活本轮家庭节能方案**，完整交互式报告已生成。', ['记录今日执行打卡'], [], [], energyConfTr, null, null, false);
      const msg = document.querySelector('#chat-container .message.assistant:last-of-type');
      mountAssistantExtras(msg, pers, energyConfTr);
      const studio = msg.querySelector('.thx-card.ga-studio');
      const bodyCollapsed = studio?.querySelector('.thx-body')?.classList.contains('collapsed');
      return {
        studioMounted: Boolean(studio),
        dockHeight: studio ? Math.round(studio.getBoundingClientRect().height) : 999,
        bodyCollapsed,
        reportLinkCount: msg.querySelectorAll('.thx-report-link').length,
        inlineIframeCount: msg.querySelectorAll('iframe').length,
      };
    });
    assert(confInit.studioMounted, 'Confirmed Energy MUST mount Studio');
    assert(confInit.bodyCollapsed === true, 'Confirmed Energy Studio MUST default collapsed (U4-A)');
    assert(confInit.dockHeight <= 72, 'Collapsed Studio dock height should be compact (<=72px), got ' + confInit.dockHeight);
    assert(confInit.reportLinkCount === 1, 'Must show EXACTLY 1 HTML report link, got ' + confInit.reportLinkCount);
    assert(confInit.inlineIframeCount === 0, 'Must have 0 inline iframes (U3-A)');
    await page.screenshot({ path: path.join(OUT_DIR, '02_energy_confirmed_collapsed.png'), fullPage: false });

    // Open Tab 1 (Mixer), click '极客减碳' -> verify in-place sync to Slot 3 .energy-card & save weights
    await page.click('.ga-dock-pill[data-studio-tab="mixer"]');
    await page.click('.umx-preset:has-text("极客减碳")');
    await page.click('.umx-actions button.primary');
    await page.waitForTimeout(150);
    const mixerSynced = await page.evaluate(() => ({
      topId: document.querySelector('.umx')?.getAttribute('data-top'),
      diffShown: document.querySelector('.umx-diff')?.classList.contains('show'),
      energyCardSyncedTop: document.querySelector('.energy-card .energy-card-actions li.umx-synced-top strong')?.textContent || '',
    }));
    assert(mixerSynced.topId === 'ac_temp_up_1c', '极客减碳 should flip UtilityMixer top to ac_temp_up_1c');
    assert(mixerSynced.diffShown, 'Diff banner should show on top-1 flip');
    assert(mixerSynced.energyCardSyncedTop.includes('空调温度上调'), 'Slot 3 Energy card should live-sync in-place!');
    assert(savedWeights.length === 1 && savedWeights[0].domain === 'energy', 'Should POST energy weights');

    // Open Tab 2 (Action Closure), click check-in -> verify REAL plan_id='ep-active-99' passed!
    await page.click('.ga-dock-pill[data-studio-tab="action"]');
    await page.click('button[data-checkin-level="full"]');
    await page.waitForTimeout(150);
    assert(checkinPayloads.length === 1 && checkinPayloads[0].plan_id === 'ep-active-99', 'Check-in MUST send real plan_id');
    await page.click('.thx-bchip[data-barrier="comfort"]');
    await page.waitForTimeout(150);
    assert(await page.locator('.thx-rescue-box.show').isVisible(), 'Energy barrier rescue box should show');
    await page.screenshot({ path: path.join(OUT_DIR, '03_energy_confirmed_studio_open.png'), fullPage: false });

    // Test on-demand sandbox preview dialog (U3-A)
    await page.click('button:has-text("摘要弹窗")');
    assert(await page.locator('dialog.energy-report-dialog iframe[sandbox=""]').isVisible(), 'On-demand sandbox dialog should open');
    await page.click('dialog.energy-report-dialog button:has-text("关闭")');

    // Same mode, different lines. The ID must follow the clicked card.
    await page.evaluate(() => {
      document.getElementById('chat-container').innerHTML = '';
      window.savedSubmit = window.submitPlanAction;
      window.submitPlanAction = (_,a) => {window.lastAction=a; return false};
      const routes=[65,92,78,43,20].map((n,i)=>({type:i<3?'公交+地铁':i===3?'骑行':'自驾',
        duration_min:n,choice_id:String(i+1).repeat(32),distance_km:12}));
      addMessage('assistant','选择路线',[],[],[],{request_kind:'route',travel_stage:'choosing',
        origin:'合成起点',destination:'合成终点',routes,recommended:routes[4]},null,null,false);
    });
    assert(await page.locator('.travel-route').count()===5,'fifth recommendation must stay visible');
    await page.locator('.travel-route').nth(1).click();
    await page.locator('.travel-confirm-btn').click();
    assert(await page.evaluate(()=>window.lastAction?.choice_id==='2'.repeat(32)), 'wrong route ID');
    assert(await page.locator('.travel-confirm-btn').isEnabled(),'retry should be possible');
    await page.evaluate(()=>{window.submitPlanAction=window.savedSubmit});
    // JSON transport loses reference identity. Keep the original route indexes after filtering.
    const states = await page.evaluate(() => {
      const routes = [50,35,12].map(duration_min=>({type:'地铁',duration_min, distance_km:10}));
      function inspect(overrides) {
        document.getElementById('chat-container').innerHTML = '';
        const data = JSON.parse(JSON.stringify({request_kind:'route',travel_stage:'choosing',
          routes, recommended:routes[2], ...overrides}));
        addMessage('assistant','比较',[],[],[],data,null,null,false);
        const card = document.querySelector('.travel-card');
        return [card.querySelector('.focused')?.dataset.routeIndex ?? null,
          card.querySelector('.recommended')?.dataset.routeIndex ?? null,
          !!card.querySelector('.travel-confirm-btn'),
          card.querySelector('.travel-route-mode')?.textContent ?? null];
      }
      return [inspect({}),inspect({preview_indexes:[1], recommended:routes[0]}),
        inspect({preview_indexes:[]}),inspect({routes:[routes[2],routes[2]]}),
        inspect({recommended:{...routes[2],choice_id:'expired'}})];
    });
    require("node:assert/strict").deepEqual(states, [
      ['2','2',true,'地铁 · 方案1'],['1',null,true,'地铁'],[null,null,false,null],
      ['0',null,true,'地铁 · 方案1'],['0',null,true,'地铁 · 方案1']
    ]);
    // ========== SCENARIO 3: TRAVEL CHOOSING (Intra-City + Multi-Day Stop -> ZERO premature Studio/If-Then!) ==========
    const travelChoosing = await page.evaluate(() => {
      document.getElementById('chat-container').innerHTML = '';
      window.originalMap = window.renderTravelMap;
      window.renderTravelMap = (el,data,index) => { el.dataset.testFocus = String(index); };
      const routeChoose = { route_scope:'local', preview_indexes:[0,1],
        request_kind: 'route', travel_stage: 'choosing', origin: '北京西单', destination: '北京国贸',
        origin_coord: { lng: 116.37, lat: 39.91 }, destination_coord: { lng: 116.46, lat: 39.91 },
        routes: [
          { type: '地铁', polyline:'116.37,39.91;116.46,39.91', distance_km: 8.2, duration_min: 24, cost_yuan: 4.0, carbon_kg: 0.28 },
          { type: '骑行', polyline:'116.37,39.91;116.45,39.91', distance_km: 7.5, duration_min: 29, cost_yuan: 1.5, carbon_kg: 0.0 },
        ],
        recommended: { type: '地铁', polyline:'116.37,39.91;116.46,39.91', distance_km: 8.2, duration_min: 24, cost_yuan: 4.0, carbon_kg: 0.28 },
        weather: { description: '晴', temp_c: 22, cycling_ok: true },
      };
      addMessage('assistant', '🚲 **北京西单 → 北京国贸** 低碳出行方案比选\n\n🌟 **推荐：地铁**（约 24 分钟 · ¥4.0 · 碳排 0.28 kg）', ['就选推荐的地铁出发'], [], [], routeChoose, null, null, false);
      const m1 = document.querySelector('#chat-container .message.assistant:last-of-type');
      mountAssistantExtras(m1, { travel_stage: 'choosing', travel_harness: { gates_passed: true, gates: { G1: true } } }, routeChoose);

      const stopChoose = {
        request_kind: 'itinerary', travel_stage: 'choosing', destination_city: '南京',
        itinerary: {
          schema_version: 1, choice_stage: 'stop', task_id: 't1', task_version: 1,
          days: [{ day: 1, city: '南京', requested_places: ['中山陵'], places: [{ place_index: 1, name: '中山陵', id: 'p1', status: 'verified', candidate_alternatives: [{ id: 'p1', name: '中山陵' }] }] }],
        },
      };
      addMessage('assistant', '**第1天 · 第1站** 请先选定具体地点。', [], [], [], stopChoose, null, null, false);
      const m2 = document.querySelector('#chat-container .message.assistant:last-of-type');
      mountAssistantExtras(m2, { travel_stage: 'choosing', travel_harness: { gates_passed: true } }, stopChoose);
      return {
        routeConfirmBtn: m1.querySelector('.travel-confirm-btn')?.textContent || '',
        routeStudioCount: m1.querySelectorAll('.thx-card, .codex-intent-card').length,
        preview: !!m1.querySelector('.ga-route-preview .umx'),
        stopStudioCount: m2.querySelectorAll('.thx-card, .umx, .codex-intent-card').length,
      };
    });
    assert(travelChoosing.preview, 'verified local preview missing');
    const preview = page.locator('.ga-route-preview');
    assert((await preview.locator('dd').nth(2).innerText()).includes('口径待核实'), 'unknown carbon unit must stay unknown');
    const viewport = page.viewportSize();
    await preview.locator('summary').click();
    await preview.locator('.umx-preset',{hasText:'减碳优先'}).click();
    assert((await preview.locator('h4').first().textContent()).includes('骑行'), 'preview should follow mixer');
    const selected = page.locator('.travel-card .travel-route.focused.recommended');
    assert(await selected.getAttribute('data-route-index') === '1','selection differs from ranking');
    assert(await page.locator('.travel-map-placeholder').first().getAttribute('data-test-focus') === '1','map differs from ranking');
    assert((await page.locator('.travel-nav-btn').first().innerText()).includes('骑行'),'navigation mode differs');
    const partial = await page.evaluate(() => {
      const card = document.querySelector('.travel-card');
      const route = card._toolResult.routes[1];
      const saved = {...route};
      try {
        Object.assign(route, {cost_yuan:-1, carbon_status:'partial', carbon_kg:1.25});
        card._updatePreview(1);
        return Array.from(card.querySelectorAll('.ga-route-preview dl > div'), el=>el.textContent);
      } finally {
        delete route.carbon_status;
        Object.assign(route,saved);
        card._updatePreview(1);
      }
    });
    assert(partial[1].includes('未知') && !partial[1].includes('最低'),'invalid fare was ranked');
    assert(partial[2].includes('信息不足') && !partial[2].includes('最低'),'partial carbon was ranked');
    await page.evaluate(()=>{window.renderTravelMap=window.originalMap;});
    for(const width of [360,390,768,1366]) {
      await page.setViewportSize({width,height:850});
      assert(await preview.evaluate(el=>el.scrollWidth<=el.clientWidth+1),'preview overflow '+width);
      if(width===390 || width===1366) await preview.screenshot({path:path.join(OUT_DIR,'preview-'+width+'.png')});
    }
    await page.setViewportSize(viewport);
    assert(travelChoosing.routeConfirmBtn.includes('确认按此方案出发'), 'Travel choosing MUST show confirm button');
    assert(travelChoosing.routeStudioCount === 0, 'Travel route choosing MUST have 0 premature action controls');
    assert(travelChoosing.stopStudioCount === 0, 'Travel stop choosing MUST have 0 premature Studio/Mixer/If-Then');
    await page.screenshot({ path: path.join(OUT_DIR, '04_travel_choosing_clean.png'), fullPage: false });

    // ========== SCENARIO 4: TRAVEL CONFIRMED (Live Map Sync + Travel-Specific Barriers + Itinerary Strategies Mixer) ==========
    const travelConf = await page.evaluate(() => {
      document.getElementById('chat-container').innerHTML = '';
      window.__selectTravelCalls = [];
      const origSelect = window.selectTravelRoute;
      window.selectTravelRoute = function (mid, idx) {
        window.__selectTravelCalls.push({ mid, idx });
        if (typeof origSelect === 'function') origSelect(mid, idx);
      };
      const routeConf = {
        request_kind: 'route', travel_stage: 'confirmed', confirmed_route: '地铁',
        origin: '北京西单', destination: '北京国贸',
        origin_coord: { lng: 116.37, lat: 39.91 }, destination_coord: { lng: 116.46, lat: 39.91 },
        weights: { carbon: 0.4, cost: 0.2, time: 0.2, comfort: 0.2 },
        routes: [
          { type: '地铁', distance_km: 8.2, duration_min: 24, cost_yuan: 4.0, carbon_kg: 0.28 },
          { type: '骑行', distance_km: 7.5, duration_min: 35, cost_yuan: 1.5, carbon_kg: 0.0 },
          { type: '自驾', distance_km: 9.4, duration_min: 14, cost_yuan: 25.0, carbon_kg: 1.95 },
        ],
        recommended: { type: '地铁', distance_km: 8.2, duration_min: 24, cost_yuan: 4.0, carbon_kg: 0.28 },
        weather: { description: '晴', temp_c: 22, cycling_ok: true },
      };
      const pers = {
        travel_stage: 'confirmed', confirmed_route: '地铁',
        html_report_url: '/api/reports/by-user/u-staged/2026/12/travel_plan_1.html',
        travel_harness: { gates_passed: true, gates: { G1_evidence_integrity: true, G2_weather_and_scope_safety: true, G3_carbon_boundary_honesty: true, G4_privacy_and_ownership: true, G5_ranking_consistency: true, G6_delivery_completeness: true } },
        belief_projection: { effective_priority: 'balanced', active_facts: { city: '北京' } },
        behavior_scaffold: {
          stage: '准备',
          if_then_plan: { cue: '出发前10分钟确认地铁首末班（北京西单 → 北京国贸）', action: '按已确认的「地铁」方案出发', fallback: '遇拥堵可切骑行接驳' },
          adaptive_difficulty: { band: 'steady', max_difficulty: 2, posterior_mean: 0.5, eligible_successes: 0, eligible_failures: 0, posterior: { alpha: 2, beta: 2, mean: 0.5 } },
        },
      };
      addMessage('assistant', '✅ **已确认出行方案：北京西单 → 北京国贸（地铁）**', ['记录本次低碳出行打卡'], [], [], routeConf, null, null, false);
      const msg = document.querySelector('#chat-container .message.assistant:last-of-type');
      mountAssistantExtras(msg, pers, routeConf);
      return {
        confirmedBadge: msg.querySelector('.travel-confirmed-badge')?.textContent || '',
        studioCollapsed: msg.querySelector('.thx-card .thx-body')?.classList.contains('collapsed'),
        reportLinks: msg.querySelectorAll('.thx-report-link').length,
      };
    });
    assert(travelConf.confirmedBadge.includes('地铁'), 'Confirmed travel card must show confirmed badge');
    assert(travelConf.studioCollapsed === true, 'Confirmed travel Studio must default collapsed');
    assert(travelConf.reportLinks === 1, 'Must show exactly 1 travel HTML report link');

    // Open Travel Mixer -> switch to '赶时间省时' -> verify route tiles reorder + selectTravelRoute invoked!
    await page.click('.ga-dock-pill[data-studio-tab="mixer"]');
    await page.click('.umx-preset:has-text("赶时间省时")');
    const trvSync = await page.evaluate(() => ({
      topMode: document.querySelector('.umx')?.getAttribute('data-top'),
      firstTileMode: document.querySelector('.travel-card-routes .travel-route')?.getAttribute('data-mode'),
      selectCalls: window.__selectTravelCalls.length,
      nav: document.querySelector('.travel-nav-btn')?.textContent,
      badge: document.querySelector('.travel-confirmed-badge')?.textContent,
    }));
    assert(trvSync.nav.includes(trvSync.topMode), 'Navigation must name the route currently being compared');
    assert(trvSync.badge.includes('已确认：地铁') && trvSync.badge.includes('正在比较：' + trvSync.topMode), 'Preview must not change consent');
    assert(trvSync.selectCalls >= 1, 'Travel mixer MUST live-call selectTravelRoute to focus map!');
    assert(trvSync.firstTileMode === trvSync.topMode, 'Travel route tiles must reorder to match UtilityMixer top!');

    // Open Travel Action Tab -> verify Travel-specific barriers (NO shower/appliance copy!)
    await page.click('.ga-dock-pill[data-studio-tab="action"]');
    const barrierLabels = await page.locator('.thx-bchip').allTextContents();
    assert(barrierLabels.includes('突发恶劣天气'), 'Travel barriers must show 突发恶劣天气, got ' + barrierLabels.join(','));
    assert(!barrierLabels.includes('设备不支持'), 'Travel barriers must NOT leak Energy label 设备不支持');
    await page.screenshot({ path: path.join(OUT_DIR, '05_travel_confirmed_studio.png'), fullPage: false });

    // Verify confirmed multi-day itinerary strategies ALSO get UtilityMixer!
    const itMixerOk = await page.evaluate(() => {
      const itConf = {
        request_kind: 'itinerary', travel_stage: 'confirmed', report_allowed: true, destination_city: '南京',
        itinerary: {
          schema_version: 1,
          days: [{ day: 1, city: '南京', places: [{ place_index: 1, name: '中山陵', selection_status: 'user_confirmed' }], legs: [] }],
          strategies: [
            { title: '高铁 + 市内地铁', description: '约 140 分钟 · ¥120 · 4.2 kgCO₂', duration_min: 140, cost_yuan: 120, carbon_kg: 4.2 },
            { title: '全程自驾', description: '约 115 分钟 · ¥260 · 36.0 kgCO₂', duration_min: 115, cost_yuan: 260, carbon_kg: 36.0 },
          ],
        },
      };
      addMessage('assistant', '**你确认的南京行程**', [], [], [], itConf, null, null, false);
      const m = document.querySelector('#chat-container .message.assistant:last-of-type');
      mountAssistantExtras(m, { travel_stage: 'confirmed' }, itConf);
      return Boolean(m.querySelector('.ga-dock-pill[data-studio-tab="mixer"]'));
    });
    assert(itMixerOk, 'Confirmed multi-day itinerary with strategies MUST unlock UtilityMixer tab!');

    // Desktop & Mobile overflow check
    const deskOverflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    assert(deskOverflow <= 2, 'Desktop overflow: ' + deskOverflow);

    await page.setViewportSize({ width: 390, height: 844 });
    await page.waitForTimeout(150);
    const mobOverflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    assert(mobOverflow <= 2, 'Mobile 390px overflow: ' + mobOverflow);
    await page.screenshot({ path: path.join(OUT_DIR, '06_mobile_390_confirmed.png'), fullPage: false });

    assert(errors.length === 0, 'Browser errors: ' + errors.join(' | '));
    console.log('ALL STAGED UX STUDIO CHECKS PASSED (6 screenshots saved to ' + OUT_DIR + ')');
  } finally {
    await browser.close();
    server.close();
  }
})().catch((err) => {
  console.error(err);
  process.exit(1);
});
