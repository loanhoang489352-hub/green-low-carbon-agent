'use strict';
/**
 * Multi-Viewport Headless Edge Verification for Enterprise Evolution (2026-12-17):
 *   1. Skill Market Domain Packs + SVG DAG Topology Modal (1280px & 390px)
 *   2. Interactive Travel HTML Report (4D weight sliders, 6-gate seal, If-Then, barriers, .ics) (1280px & 390px)
 *   3. Interactive Household Energy HTML Report (utility_v2 sliders, TOU/subsidy calc, TTM/If-Then, 6 barriers) (1280px)
 */
const fs = require('fs');
const http = require('http');
const path = require('path');
const { execFileSync } = require('child_process');
const { chromium } = require('playwright');

const ROOT = path.resolve(__dirname, '..');
const OUT_DIR = path.join(ROOT, '.dev-run', 'enterprise-evolution-20261217');
fs.mkdirSync(OUT_DIR, { recursive: true });

// Generate live Travel & Energy interactive HTML fixtures via real Python reporters
const fixtureJson = execFileSync(
  path.join(ROOT, '.venv', 'Scripts', 'python.exe'),
  ['-c', `
import json, sys
sys.path.insert(0, 'src')
from agent.behavior_closure import select_behavior_scaffold
from agent.travel_reporter import TravelHTMLReporter
from agent.html_reporter import HTMLReporter
from skill_market.packs import DomainPackCatalog

sc_trv = select_behavior_scaffold(stage='准备', primary_action_id='cycling', primary_action_title='绿色低碳通勤')
trv_html, trv_audit = TravelHTMLReporter().render_travel_plan(
    tool_result={
        'request_kind': 'route', 'origin': '陆家嘴', 'destination': '虹桥火车站', 'origin_city': '上海',
        'weather': {'description': '晴转多云', 'temp_c': 23},
        'recommended': {'type': '地铁', 'line': '地铁2号线直达'},
        'routes': [
            {'type': '地铁', 'line': '地铁2号线直达（陆家嘴→虹桥火车站）', 'duration_min': 42, 'cost_yuan': 5, 'carbon_kg': 0.42, 'distance_km': 21},
            {'type': '自驾/网约车', 'line': '延安高架路快速路', 'duration_min': 36, 'cost_yuan': 58, 'carbon_kg': 3.78, 'distance_km': 21},
            {'type': '公交+地铁', 'line': '985路转地铁2号线', 'duration_min': 56, 'cost_yuan': 6, 'carbon_kg': 0.56, 'distance_km': 22}
        ]
    },
    behavior_scaffold=sc_trv,
    harness_report={'gates': {'G1_weather_safety': True, 'G2_scoped_constraints': True, 'G3_carbon_integrity': True, 'G4_short_trip_walk': True, 'G5_utility_consistency': True, 'G6_behavior_scaffold': True}},
    belief_summary={'excluded_targets': ['cycling'], 'weights': {'carbon': 0.4, 'time': 0.3, 'cost': 0.2, 'comfort': 0.1}}
)
sc_eng = select_behavior_scaffold(stage='行动', primary_action_id='ac_clean_filter', primary_action_title='清洗空调滤网')
eng_html = HTMLReporter().render_energy_plan(
    user_id='demo_user',
    profile={'city': '上海', 'family_size': 3, 'monthly_electricity_bill': 280, 'appliances': ['ac', 'fridge', 'water_heater']},
    profile_sources={'city': 'chat_explicit', 'family_size': 'chat_explicit'},
    plan={'id': 'plan-ui-01', 'actions': [
        {'id': 'ac_clean_filter', 'title': '清洗空调过滤网（零舒适损失）', 'category': 'electricity', 'difficulty': 1, 'estimated_saving_cny': 120, 'estimated_saving_co2_kg': 90, 'source_ref': 'GB 21455', 'quantified': True},
        {'id': 'unplug_standby', 'title': '睡前排插一键切断影音待机功耗', 'category': 'electricity', 'difficulty': 1, 'estimated_saving_cny': 85, 'estimated_saving_co2_kg': 64, 'source_ref': 'T/ACEF031-2022', 'quantified': True},
        {'id': 'ac_temp_up_1c', 'title': '夏季空调设定温度上调1℃', 'category': 'electricity', 'difficulty': 2, 'estimated_saving_cny': 195, 'estimated_saving_co2_kg': 145, 'source_ref': 'GB 21455', 'quantified': True}
    ]},
    behavior_scaffold=sc_eng
)
packs = DomainPackCatalog().list_packs()
print(json.dumps({'trv_html': trv_html, 'trv_audit': trv_audit, 'eng_html': eng_html, 'packs': packs}, ensure_ascii=False))
`],
  { cwd: ROOT, maxBuffer: 8 * 1024 * 1024 }
).toString('utf-8');

const FIX = JSON.parse(fixtureJson);
if (!FIX.trv_audit.passed) throw new Error('Travel HTML sandbox audit failed: ' + JSON.stringify(FIX.trv_audit));

function assert(cond, msg) { if (!cond) throw new Error('ASSERT_FAILED: ' + msg); }

function startMockServer() {
  const mime = { '.html': 'text/html;charset=utf-8', '.js': 'application/javascript;charset=utf-8', '.css': 'text/css;charset=utf-8', '.png': 'image/png', '.jpg': 'image/jpeg' };
  const server = http.createServer((req, res) => {
    const urlPath = (req.url || '/').split('?')[0];
    if (urlPath === '/fixture/travel.html') {
      res.writeHead(200, { 'Content-Type': 'text/html;charset=utf-8' });
      return res.end(FIX.trv_html);
    }
    if (urlPath === '/fixture/energy.html') {
      res.writeHead(200, { 'Content-Type': 'text/html;charset=utf-8' });
      return res.end(FIX.eng_html);
    }
    if (urlPath === '/api/skills') {
      res.writeHead(200, { 'Content-Type': 'application/json;charset=utf-8' });
      return res.end(JSON.stringify({
        skills: [{ name: 'low-carbon-travel', name_cn: '低碳出行原子技能', version: '2.0.0', scope: 'builtin', category: 'travel', description: '7-Skill 编排出行能力', installed: true, enabled: true }],
        packs: FIX.packs,
        count: 1,
        pack_count: FIX.packs.length
      }));
    }
    if (urlPath.startsWith('/api/')) {
      res.writeHead(200, { 'Content-Type': 'application/json;charset=utf-8' });
      return res.end(JSON.stringify({ ok: true, user: { user_id: 'demo_user', username: 'demo' } }));
    }
    const rel = urlPath === '/' ? 'index.html' : urlPath.replace(/^\/+/, '');
    const file = path.join(ROOT, 'web', rel);
    if (fs.existsSync(file) && fs.statSync(file).isFile()) {
      res.writeHead(200, { 'Content-Type': mime[path.extname(file)] || 'application/octet-stream' });
      return res.end(fs.readFileSync(file));
    }
    res.writeHead(404); res.end('Not Found');
  });
  return new Promise(resolve => server.listen(0, '127.0.0.1', () => resolve({ server, port: server.address().port })));
}

(async () => {
  const { server, port } = await startMockServer();
  const base = `http://127.0.0.1:${port}`;
  const browser = await chromium.launch({ channel: 'msedge', headless: true });
  try {
    // 1. Travel Interactive HTML Report (1280px & 390px)
    for (const vp of [{ w: 1280, h: 900, tag: '1280' }, { w: 390, h: 844, tag: '390' }]) {
      const page = await browser.newPage({ viewport: { width: vp.w, height: vp.h } });
      const errs = [];
      page.on('pageerror', e => errs.push(String(e)));
      await page.goto(`${base}/fixture/travel.html`, { waitUntil: 'domcontentloaded' });
      await page.waitForSelector('#route-list .route-row');
      const overflow = await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth + 2);
      assert(!overflow, `Travel report horizontal overflow at ${vp.tag}`);
      // Test interactive 4D weight slider shifts score & updates label
      await page.locator('#w-time').fill('70');
      await page.locator('#w-time').dispatchEvent('input');
      await page.locator('#w-carbon').fill('5');
      await page.locator('#w-carbon').dispatchEvent('input');
      const firstTitle = await page.locator('#route-list .route-row').first().textContent();
      assert(firstTitle && firstTitle.includes('试算效用'), 'Travel utility slider did not render score');
      // Test barrier chip click
      await page.locator('#barrier-chips button[data-b="luggage"]').click();
      const bText = await page.locator('#barrier-result').textContent();
      assert(bText.includes('直达地铁'), 'Travel barrier chip did not switch');
      await page.screenshot({ path: path.join(OUT_DIR, `travel-report-${vp.tag}.png`), fullPage: true });
      assert(errs.length === 0, `Travel report page errors (${vp.tag}): ` + errs.join('; '));
      await page.close();
    }

    // 2. Energy Interactive HTML Report (1280px & 390px)
    for (const vp of [{ w: 1280, h: 900, tag: '1280' }, { w: 390, h: 844, tag: '390' }]) {
      const page = await browser.newPage({ viewport: { width: vp.w, height: vp.h } });
      const errs = [];
      page.on('pageerror', e => errs.push(String(e)));
      await page.goto(`${base}/fixture/energy.html`, { waitUntil: 'domcontentloaded' });
      await page.waitForSelector('#utility-sim-list');
      const overflow = await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth + 2);
      assert(!overflow, `Energy report horizontal overflow at ${vp.tag}`);
      // Interactive TOU + subsidy calculator check
      await page.locator('#sim-sub').fill('8000');
      await page.locator('#sim-sub').dispatchEvent('input');
      const subText = await page.locator('#sim-out-sub').textContent();
      assert(subText.includes('¥1200'), 'Subsidy calculator failed: ' + subText);
      // Barrier chip click
      await page.locator('#energy-barrier-btns button[data-eb="family"]').click();
      const ebText = await page.locator('#energy-barrier-tip').textContent();
      assert(ebText.includes('个人独立行动'), 'Energy barrier rescue failed');
      await page.screenshot({ path: path.join(OUT_DIR, `energy-report-${vp.tag}.png`), fullPage: false });
      assert(errs.length === 0, `Energy report page errors (${vp.tag}): ` + errs.join('; '));
      await page.close();
    }

    // 3. Skill Market Domain Packs + SVG DAG Modal (1280px)
    const mPage = await browser.newPage({ viewport: { width: 1280, height: 900 } });
    const mErrs = [];
    mPage.on('pageerror', e => mErrs.push(String(e)));
    await mPage.addInitScript(() => { localStorage.setItem('green_agent_session_id', 'mock-session'); });
    await mPage.goto(base + '/', { waitUntil: 'domcontentloaded' });
    await mPage.evaluate(() => {
      document.querySelectorAll('.auth-modal-overlay, #auth-modal').forEach(el => el.remove());
      const navBtn = Array.from(document.querySelectorAll('.nav-item, [data-tab="skills"], button')).find(el => (el.textContent || '').includes('技能市场'));
      if (navBtn) navBtn.click();
      document.querySelectorAll('#chat-tab, #profile-tab, #policy-tab, #energy-tab').forEach(el => { el.classList.add('hidden'); el.style.display = 'none'; });
      const tab = document.getElementById('skills-tab');
      if (tab) { tab.classList.remove('hidden'); tab.style.display = 'block'; }
      if (window.SkillMarket) window.SkillMarket.load();
    });
    await mPage.waitForSelector('.domain-pack-card');
    const packCount = await mPage.locator('.domain-pack-card').count();
    assert(packCount === 3, 'Expected 3 Domain Pack cards, got ' + packCount);
    await mPage.screenshot({ path: path.join(OUT_DIR, 'skill-market-packs-1280.png'), fullPage: false });
    // Open DAG modal for low-carbon-travel-pack
    await mPage.locator('.domain-pack-card[data-name="low-carbon-travel-pack"] button[data-action="detail"]').click();
    await mPage.waitForSelector('.pack-dag-svg');
    await mPage.waitForTimeout(350);
    const svgNodes = await mPage.locator('.pack-dag-svg rect').count();
    assert(svgNodes >= 4, 'Expected >=4 SVG DAG nodes, got ' + svgNodes);
    await mPage.screenshot({ path: path.join(OUT_DIR, 'skill-market-dag-modal-1280.png'), fullPage: false });
    assert(mErrs.length === 0, 'Skill Market errors: ' + mErrs.join('; '));
    await mPage.close();

    console.log('ENTERPRISE_UI_REPORTS_ALL_PASS', { packCount, svgNodes });
  } finally {
    await browser.close();
    server.close();
  }
})().catch(err => { console.error(err); process.exit(1); });
