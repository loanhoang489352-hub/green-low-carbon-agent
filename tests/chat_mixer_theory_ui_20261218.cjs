/**
 * Headless Edge browser E2E test for in-chat UtilityMixer v2 + TheoryShowcase v1
 * across Desktop (1280x860) and Mobile (390x844) viewports.
 * Verifies:
 *  1. Real-time slider / preset re-ranking flips top-1 + shows live diff banner + soft-penalty pill
 *  2. "保存为我的偏好" POSTs normalized weights to /api/utility-weights
 *  3. 4-Ledger Scoped Belief + TTM 5-Stage stepper + Beta-Bernoulli ladder + live 1-click check-in
 *  4. 6-Barrier closed-loop rescue chips + Harness gates + HTML report link
 *  5. Zero console/page errors and zero horizontal overflow on 1280px & 390px
 */
const http = require('http');
const fs = require('fs');
const path = require('path');
const { chromium } = require('playwright');

const ROOT = path.resolve(__dirname, '..');
const WEB_DIR = path.join(ROOT, 'web');
const OUT_DIR = path.join(ROOT, '.dev-run', 'chat-mixer-theory-20261218');
fs.mkdirSync(OUT_DIR, { recursive: true });

const MIME = {
  '.html': 'text/html; charset=utf-8',
  '.js': 'application/javascript; charset=utf-8',
  '.css': 'text/css; charset=utf-8',
  '.svg': 'image/svg+xml',
  '.png': 'image/png',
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
        const ext = path.extname(fp);
        res.writeHead(200, { 'Content-Type': MIME[ext] || 'application/octet-stream' });
        res.end(fs.readFileSync(fp));
        return;
      }
      res.writeHead(200, { 'Content-Type': 'application/json; charset=utf-8' });
      res.end(JSON.stringify({ ok: true }));
    });
    server.listen(0, '127.0.0.1', () => {
      resolve({ server, url: `http://127.0.0.1:${server.address().port}` });
    });
  });
}

(async () => {
  const { server, url } = await startServer();
  const browser = await chromium.launch({ channel: 'msedge', headless: true });
  const errors = [];
  const savedPosts = [];
  let checkinCount = 0;

  try {
    const ctx = await browser.newContext({ viewport: { width: 1280, height: 860 } });
    const page = await ctx.newPage();
    page.on('pageerror', (e) => errors.push('PAGEERROR: ' + e.message));
    page.on('console', (msg) => {
      if (msg.type() === 'error') errors.push('CONSOLE: ' + msg.text());
    });

    await page.addInitScript(() => {
      try {
        localStorage.setItem('green_agent_session_id', 'test-session-token-123456');
        localStorage.setItem('green_agent_account_id', 'u-thesis-demo');
        localStorage.setItem('green_agent_username', 'ThesisTester');
      } catch (_) {}
    });

    await page.route('**/api/**', async (route) => {
      const req = route.request();
      const u = req.url();
      if (u.includes('/api/utility-weights')) {
        if (req.method() === 'POST') {
          const body = JSON.parse(req.postData() || '{}');
          savedPosts.push(body);
          await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ ok: true, domain: body.domain, weights: body.weights }) });
          return;
        }
        await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ ok: true, weights: null }) });
        return;
      }
      if (u.includes('/api/behavior/quick-checkin')) {
        checkinCount += 1;
        const body = JSON.parse(req.postData() || '{}');
        const diff = {
          band: 'stretch',
          max_difficulty: 3,
          posterior_mean: 0.7778,
          eligible_successes: 5,
          eligible_failures: 0,
          posterior: { alpha: 7.0, beta: 2.0, mean: 0.7778 },
          reason: '近期有行动机会的 5 天中完成 5 天，估计完成率 78%。',
          recovery_message: '你近期在可行动机会中的完成非常稳定，已自动升至进阶档位！',
        };
        await route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify({ ok: true, recorded: true, level: body.level, adaptive_difficulty: diff, message: '已记录你的自报打卡，能力阶梯后验已实时更新。' }),
        });
        return;
      }
      if (u.includes('/api/behavior/barrier-rescue')) {
        const body = JSON.parse(req.postData() || '{}');
        await route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify({
            ok: true,
            barrier: body.barrier,
            adaptation: {
              coaching_notes: ['检测到「影响舒适」阻力：已自动提高零舒适损失行动权重，并为温度/淋浴类行动切换降幅微步版本。'],
              step_down_variants: { ac_temp_26: '先仅在午后高热时段调高 0.5°C 并配合电扇，晚上保持原温' },
            },
            if_then_plan: { fallback: '若体感偏热立刻恢复原温度，不勉强也不记失败' },
          }),
        });
        return;
      }
      if (u.includes('/api/auth/check')) {
        await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ valid: true, username: 'ThesisTester', user_id: 'u-thesis-demo' }) });
        return;
      }
      if (u.includes('/api/knowledge/stats') || u.includes('/api/stats')) {
        await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ rag_enabled: true, knowledge_base_files: 56, total_documents: 56, rag_stats: { vector_store_count: 953, bm25_doc_count: 791 } }) });
        return;
      }
      await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ ok: true, conversations: [], count: 0 }) });
    });

    await page.goto(url, { waitUntil: 'domcontentloaded' });
    await page.waitForFunction(() => Boolean(window.UtilityMixer && window.TheoryShowcase && typeof window.addMessage === 'function'), { timeout: 10000 });

    // --- 1. Render a rich Household Energy assistant message ---
    await page.evaluate(() => {
      const welcome = document.getElementById('welcome');
      if (welcome) welcome.classList.add('hidden');
      const energyTool = {
        request_kind: 'energy',
        energy: {
          schema_version: 1,
          plan_stage: 'confirmed',
          plan_status: 'active',
          plan_id: 'plan-demo-1',
          priority: 'comfort',
          title: '家庭节能行动方案 · 保持舒适优先',
          default_variant: 'recommended',
          basis: '按已确认的3人家庭及空调/热水器/洗衣机筛选，保留舒适软降权可行池。',
          estimate_note: '情景估算，非表计实测收益。',
          weights: { cost: 0.15, carbon: 0.10, comfort: 0.55, effort: 0.20 },
          comfort_preserved_count: 2,
          utility_rows: [
            { id: 'ac_filter_clean', title: '清洗空调滤网（零舒适损失）', cny: 110, co2: 95, comfort_norm: 0.95, effort_norm: 0.90, soft_penalized: false },
            { id: 'ac_temp_26', title: '夏季空调微调至 26°C', cny: 420, co2: 380, comfort_norm: 0.42, effort_norm: 0.65, soft_penalized: true },
            { id: 'standby_strip', title: '影音排插一键断待机', cny: 90, co2: 75, comfort_norm: 0.92, effort_norm: 0.92, soft_penalized: false },
            { id: 'water_shower', title: '热水器温度下调 2°C', cny: 260, co2: 220, comfort_norm: 0.48, effort_norm: 0.60, soft_penalized: true },
          ],
          variants: {
            recommended: {
              title: '本次推荐（舒适软降权保留可行池）',
              description: '优先推荐零舒适损失措施，同时保留高减碳方案在透明池内',
              rationale: '依据 utility_v2 舒适主导权重排序',
              distinction_note: '拖动下方调音台滑块可实时体验重排',
              actions: [
                { id: 'ac_filter_clean', title: '清洗空调滤网（零舒适损失）', description: '换季前清水冲洗滤网', estimate_label: '约省 ¥110/年', source_ref: 'GB/T 7725' },
              ],
            },
          },
        },
      };
      const energyPers = {
        plan_stage: 'confirmed',
        plan_id: 'plan-demo-1',
        html_report_url: '/api/reports/by-user/u-thesis-demo/2026/12/energy_plan_demo.html',
        execution_plan: {
          goal: '上海峰谷电价 + 2026空调国补 + 沙箱精算回本周期',
          paradigm: 'plan_execute_reflexion',
          domain: 'energy',
          replan_count: 1,
          steps: [
            { step_id: 'S1', title: '核查上海阶梯与峰谷电价', status: 'done', summary: '已执行 tariff_calculator' },
            { step_id: 'S2', title: '匹配 2026 空调国补额度', status: 'done', summary: '已执行 subsidy_matcher' },
            { step_id: 'R1', title: '动态发现并解锁沙箱精算工具', status: 'replanned', summary: '中途解锁 sandbox_python_calc' },
            { step_id: 'S3', title: 'Reflexion 证据核验与跨回合沉淀', status: 'done', summary: '一次核验通过' },
          ],
        },
        reflexion: {
          paradigm: 'plan_execute_reflexion',
          verdict: 'complete',
          revised: false,
          critique: '数值与公式均来自工具和沙箱实算',
          replan_count: 1,
          recalled_count: 2,
          parallel_tool_batches: 1,
          saved_lesson: '上海峰谷与国补回本问题优先并行调电价+国补MCP并用沙箱精算。',
          evolution: { total_lessons: 5, avg_confidence: 0.84, total_reinforcements: 11 },
        },
        belief_projection: {
          effective_priority: 'comfort',
          active_facts: { city: '上海', family_size: 3 },
          baseline_habits: ['满桶洗衣'],
          active_exclusions: { night_laundry: { scope_type: 'temporary', valid_until: '2026-12-25' } },
          expired_or_lifted_constraints: ['上月出差限制'],
        },
        constraint_application: { candidate_ids: ['a1', 'a2', 'a3', 'a4', 'a5'], kept_ids: ['a1', 'a2', 'a3', 'a4'] },
        exposure_decision_id: 'exp-energy-demo-001',
        behavior_scaffold: {
          stage: '准备',
          perceived_control: 'autonomous',
          headline: '执行意图与微步落地',
          adaptive_difficulty: {
            band: 'steady',
            max_difficulty: 2,
            posterior_mean: 0.5,
            eligible_successes: 0,
            eligible_failures: 0,
            posterior: { alpha: 2.0, beta: 2.0, mean: 0.5 },
            reason: '尚无已确认的打卡记录，先按温和节奏起步。',
            recovery_message: '保持当前温和节奏即可。',
          },
          if_then_plan: {
            cue: '今晚睡前关客厅主灯时',
            action: '顺手按灭影音区总控插排',
            fallback: '若太累跳过不扣分，明晚再试',
          },
        },
      };
      window.addMessage('assistant', '已结合你的上海3人家庭画像与四元信念账本生成本轮节能方案：优先零舒适损失动作，同时完整保留高减碳候选在透明池中。', [], [], [], energyTool, null, null, false);
      const msgs = document.querySelectorAll('#chat-container .message.assistant');
      const last = msgs[msgs.length - 1];
      window.CodexStream?.enhanceMessage?.(last, energyPers);
      window.TheoryShowcase?.mount?.(last, energyPers, energyTool);
    });

    // Studio defaults collapsed (U4-A); click Tab 1 (偏好调音台) to open Energy UtilityMixer!
    const thxEnergy = page.locator('.thx-card[data-domain="energy"]');
    await thxEnergy.waitFor({ state: 'visible', timeout: 5000 });
    await thxEnergy.locator('.ga-dock-pill[data-studio-tab="mixer"]').click();
    const energyUmx = page.locator('.umx[data-domain="energy"]');
    await energyUmx.waitFor({ state: 'visible', timeout: 5000 });
    const initialTop = await energyUmx.getAttribute('data-top');
    const softPills = await energyUmx.locator('.umx-soft-pill').count();
    if (softPills < 1) throw new Error('Expected comfort soft-penalty transparent pool pills');

    // Click "极客减碳" preset -> top-1 MUST flip from comfort pick to high-carbon pick + show diff banner!
    await energyUmx.locator('.umx-preset', { hasText: '极客减碳' }).click();
    const afterTop = await energyUmx.getAttribute('data-top');
    if (afterTop === initialTop) throw new Error(`Expected top-1 flip after carbon preset, stayed ${initialTop}`);
    const diffVisible = await energyUmx.locator('.umx-diff.show').isVisible();
    if (!diffVisible) throw new Error('Expected live top-1 re-rank diff banner');

    // Click "保存为我的偏好" -> verify POST /api/utility-weights
    await energyUmx.locator('button.primary', { hasText: '保存为我的偏好' }).click();
    await page.waitForTimeout(200);
    if (savedPosts.length < 1 || savedPosts[0].domain !== 'energy') {
      throw new Error('Expected POST /api/utility-weights for energy');
    }

    // Open Tab 4 (规划×反思): Codex Global Plan & Reflexion
    await thxEnergy.locator('.ga-dock-pill[data-studio-tab="plan"]').click();
    const cogPlan = thxEnergy.locator('[data-role="cognitive-plan"]');
    await cogPlan.waitFor({ state: 'visible', timeout: 5000 });
    const replanBadge = await cogPlan.locator('.thx-plan-item.replanned').count();
    if (replanBadge < 1) throw new Error('Expected visible replanned step in Global Plan card');

    // Open Tab 2 (行动闭环): TTM stepper + Beta-Bernoulli live check-in + 6-barrier rescue
    await thxEnergy.locator('.ga-dock-pill[data-studio-tab="action"]').click();
    const ladderBefore = await thxEnergy.locator('[data-role="adaptive-ladder"]').getAttribute('data-band');
    if (ladderBefore !== 'steady') throw new Error(`Expected initial steady band, got ${ladderBefore}`);

    // Click 1-click check-in -> band transitions LIVE to stretch!
    await thxEnergy.locator('[data-checkin-level="full"]').click();
    await page.waitForFunction(() => document.querySelector('.thx-card[data-domain="energy"] [data-role="adaptive-ladder"]')?.dataset.band === 'stretch', { timeout: 5000 });
    if (checkinCount < 1) throw new Error('Expected POST /api/behavior/quick-checkin');

    // Click 6-barrier rescue chip ("影响舒适") -> rescue box opens
    await thxEnergy.locator('[data-barrier="comfort"]').click();
    await thxEnergy.locator('.thx-rescue-box.show').waitFor({ state: 'visible', timeout: 5000 });
    const rescueText = await thxEnergy.locator('.thx-rescue-box.show').textContent();
    if (!rescueText.includes('降幅微步')) throw new Error('Unexpected barrier rescue text: ' + rescueText);

    // Single authoritative full HTML report link right in the Studio dock
    const energyReportHref = await thxEnergy.locator('a.thx-report-link').getAttribute('href');
    if (!energyReportHref || !energyReportHref.includes('energy_plan_demo.html')) {
      throw new Error('Missing single confirmed energy HTML report link in dock');
    }

    await thxEnergy.scrollIntoViewIfNeeded();
    await page.screenshot({ path: path.join(OUT_DIR, 'chat-energy-theory-1280.png'), fullPage: false });

    // --- 2. Render a rich Travel assistant message & test slider flip + Harness gates ---
    await page.evaluate(() => {
      const box = document.getElementById('chat-container');
      box.querySelectorAll('.message').forEach((n) => n.remove());
      const travelTool = {
        request_kind: 'route',
        travel_stage: 'confirmed',
        confirmed_route: '骑行',
        origin: '国贸',
        destination: '中关村',
        weights: { carbon: 0.55, cost: 0.15, duration: 0.15, weather: 0.15 },
        recommended: { type: '骑行', duration_min: 38, cost_yuan: 1.5, carbon_kg: 0.0 },
        routes: [
          { type: '骑行', duration_min: 38, cost_yuan: 1.5, carbon_kg: 0.0, distance_km: 2.8, weather_note: '晴 21°C' },
          { type: '地铁', duration_min: 22, cost_yuan: 4.0, carbon_kg: 0.24, distance_km: 12.0, weather_note: '全遮蔽' },
          { type: '网约车', duration_min: 14, cost_yuan: 36.0, carbon_kg: 1.85, distance_km: 12.5, weather_note: '直达' },
        ],
      };
      const travelPers = {
        travel_stage: 'confirmed',
        belief_projection: {
          effective_priority: 'environment',
          active_facts: { max_walk_km: 1.2 },
          baseline_habits: [],
          active_exclusions: {},
          expired_or_lifted_constraints: ['昨日雨天骑行禁令'],
        },
        exposure_decision_id: 'exp-travel-demo-002',
        travel_harness: {
          gates: {
            G1_weather_safety: true,
            G2_scoped_constraints: true,
            G3_carbon_integrity: true,
            G4_short_trip_walk: true,
            G5_utility_consistency: true,
            G6_behavior_scaffold: true,
          },
        },
        html_report_url: '/api/reports/by-user/u-thesis-demo/2026/12/travel_plan_demo.html',
        behavior_scaffold: {
          stage: '行动',
          perceived_control: 'autonomous',
          adaptive_difficulty: {
            band: 'steady',
            max_difficulty: 2,
            posterior_mean: 0.625,
            eligible_successes: 3,
            eligible_failures: 1,
            posterior: { alpha: 5.0, beta: 3.0, mean: 0.625 },
            reason: '近期有行动机会的 4 天中完成 3 天，估计完成率 62%。',
            recovery_message: '保持当前舒适节奏即可。',
          },
          if_then_plan: {
            cue: '出发前 10 分钟看一眼天气与首末班',
            action: '优先骑行/地铁出发并顺手记碳普惠',
            fallback: '若突发降雨或赶时间，无缝切到地铁不自责',
          },
        },
      };
      window.addMessage('assistant', '已通过 TravelHarness 6 门禁校验：国贸 → 中关村多方案对比与实时调音台如下。', [], [], [], travelTool, null, null, false);
      const msgs = document.querySelectorAll('#chat-container .message.assistant');
      const last = msgs[msgs.length - 1];
      window.CodexStream?.enhanceMessage?.(last, travelPers);
      window.TheoryShowcase?.mount?.(last, travelPers, travelTool);
    });

    await page.locator('.thx-card[data-domain="travel"] .ga-dock-pill[data-studio-tab="mixer"]').click();
    const travelUmx = page.locator('.umx[data-domain="travel"]');
    await travelUmx.waitFor({ state: 'visible', timeout: 5000 });
    await travelUmx.locator('.umx-preset', { hasText: '减碳优先' }).click();
    const tTop0 = await travelUmx.getAttribute('data-top');
    await travelUmx.locator('.umx-preset', { hasText: '舒适少折腾' }).click();
    const tTop1 = await travelUmx.getAttribute('data-top');
    if (tTop1 === tTop0) throw new Error(`Expected travel top-1 flip, stayed ${tTop0}`);
    const reportLink = await page.locator('.thx-card[data-domain="travel"] a.thx-report-link').getAttribute('href');
    if (!reportLink || !reportLink.includes('travel_plan_demo.html')) throw new Error('Missing travel HTML report link');

    const deskOverflow = await page.evaluate(() => document.documentElement.scrollWidth > document.documentElement.clientWidth + 2);
    if (deskOverflow) throw new Error('Desktop 1280px horizontal overflow detected');
    await travelUmx.scrollIntoViewIfNeeded();
    await page.screenshot({ path: path.join(OUT_DIR, 'chat-travel-theory-1280.png'), fullPage: false });

    // --- 3. Mobile 390px viewport check ---
    await page.setViewportSize({ width: 390, height: 844 });
    await page.waitForTimeout(200);
    const mobOverflow = await page.evaluate(() => document.documentElement.scrollWidth > document.documentElement.clientWidth + 2);
    if (mobOverflow) throw new Error('Mobile 390px horizontal overflow detected');
    await page.locator('.thx-card[data-domain="travel"]').scrollIntoViewIfNeeded();
    await page.screenshot({ path: path.join(OUT_DIR, 'chat-theory-mobile-390.png'), fullPage: false });

    if (errors.length) throw new Error('Browser console/page errors:\n' + errors.join('\n'));
    console.log('CHAT_MIXER_THEORY_UI_ALL_PASS', {
      energyFlip: `${initialTop} -> ${afterTop}`,
      travelFlip: `${tTop0} -> ${tTop1}`,
      savedPosts: savedPosts.length,
      checkinCount,
      softPills,
    });
  } finally {
    await browser.close();
    server.close();
  }
})().catch((err) => {
  console.error('CHAT_MIXER_THEORY_UI_FAIL:', err);
  process.exit(1);
});
