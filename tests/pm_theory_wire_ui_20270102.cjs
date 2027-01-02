/**
 * PM & Thesis Theory Surface 4-Viewport Playwright E2E (2027-01-02)
 * Verifies P0-1, P0-2, P0-3, P1-1, P1-2 across 4 viewports (1280x800, 360x740, 1440x900, 390x844),
 * enforces pageerror == 0 & console.error == 0, and saves screenshots to .dev-run/pm-theory-wire-20270102/.
 */
const http = require('http');
const fs = require('fs');
const path = require('path');
const { chromium } = require('playwright');

const ROOT = path.resolve(__dirname, '..');
const WEB_DIR = path.join(ROOT, 'web');
const SHOT_DIR = path.join(ROOT, '.dev-run', 'pm-theory-wire-20270102');
fs.mkdirSync(SHOT_DIR, { recursive: true });

const MIME = {
  '.html': 'text/html; charset=utf-8',
  '.js': 'application/javascript; charset=utf-8',
  '.css': 'text/css; charset=utf-8',
  '.svg': 'image/svg+xml',
  '.png': 'image/png',
  '.json': 'application/json; charset=utf-8',
};

function startMockServer() {
  return new Promise((resolve) => {
    const server = http.createServer((req, res) => {
      const urlPath = (req.url || '/').split('?')[0];
      if (urlPath.startsWith('/api/')) {
        res.writeHead(200, { 'Content-Type': 'application/json; charset=utf-8' });
        if (urlPath === '/api/auth/me') {
          return res.end(JSON.stringify({ authenticated: true, user: { id: 'u_pm', username: 'tester', display_name: '测试用户' } }));
        }
        if (urlPath === '/api/knowledge/stats') {
          return res.end(JSON.stringify({ total_documents: 12, total_chunks: 48, vector_count: 48, categories: {} }));
        }
        if (urlPath === '/api/behavior/commit-intention') {
          return res.end(JSON.stringify({ ok: true, summary_sentence: '如果今晚22点睡前关灯前，我就把空调调高1℃', bandit_updated: true }));
        }
        if (urlPath === '/api/behavior/barrier-rescue') {
          return res.end(JSON.stringify({ ok: true, if_then_plan: { fallback: '改为睡前开启定时2小时关闭空调（零舒适度损失）' } }));
        }
        if (urlPath === '/api/energy/bill-verify') {
          return res.end(JSON.stringify({
            ok: true,
            honest_status_badge: '未核证 · 样本不足待累积（仅展示日均对比）',
            comparison: { summary: '上期日均 10.0 度，本期日均 8.67 度，变化 -13.3%。' },
            ipmvp_verification: { status: 'unverified', reason_codes: ['SHORT_SAMPLE'] },
          }));
        }
        if (urlPath === '/api/behavior/growth-summary') {
          return res.end(JSON.stringify({
            ok: true,
            ttm_stage: 'action',
            completed_count: 4,
            estimated_savings_cny: 26.0,
            estimated_co2e_kg: 9.6,
          }));
        }
        if (urlPath === '/api/profile/theory') {
          return res.end(JSON.stringify({ ok: true, items: [], stage: 'action' }));
        }
        return res.end(JSON.stringify({ ok: true, items: [], conversations: [], skills: [], packs: [], memories: [], profile: {} }));
      }
      const rel = urlPath === '/' ? 'index.html' : urlPath.replace(/^\/+/, '');
      const fullPath = path.join(WEB_DIR, rel);
      if (fs.existsSync(fullPath) && fs.statSync(fullPath).isFile()) {
        const ext = path.extname(fullPath).toLowerCase();
        res.writeHead(200, { 'Content-Type': MIME[ext] || 'application/octet-stream' });
        fs.createReadStream(fullPath).pipe(res);
      } else {
        res.writeHead(404);
        res.end('Not Found');
      }
    });
    server.listen(0, '127.0.0.1', () => resolve({ server, port: server.address().port }));
  });
}

function assert(cond, msg) {
  if (!cond) throw new Error('ASSERTION FAILED: ' + msg);
}

async function runViewport(browser, baseUrl, vp) {
  const ctx = await browser.newContext({ viewport: { width: vp.width, height: vp.height } });
  const page = await ctx.newPage();
  const pageErrors = [];
  const consoleErrors = [];
  page.on('pageerror', (e) => pageErrors.push(String(e)));
  page.on('console', (m) => { if (m.type() === 'error') consoleErrors.push(m.text()); });

  await page.goto(baseUrl, { waitUntil: 'domcontentloaded' });
  await page.waitForTimeout(500);

  // Mount a realistic Energy Card with wallet-first headline & top actions
  await page.evaluate(() => {
    const host = document.createElement('div');
    host.id = 'pm-test-energy-host';
    host.style.maxWidth = '680px';
    host.style.margin = '12px auto';
    document.body.prepend(host);
    window.mountEnergyCard(host, {
      energy: {
        schema_version: 1,
        plan_stage: 'draft',
        title: '家庭夏季省电方案',
        basis: '依据上海市阶梯电价与生态环境部 2024 电网因子 0.5089 估算',
        default_variant: 'recommended',
        headline_benefit: { monthly_saving_cny: 48, monthly_co2_kg: 18.4, fuel_liters_equiv: 8.0, framing_label: '省钱优先' },
        framing_arm: { arm_id: 'money_loss' },
        variants: {
          recommended: {
            title: '推荐平衡版',
            actions: [
              { id: 'ac_26', title: '空调设 26℃ + 睡眠定时', description: '每调高 1℃ 可省约 7% 空调电费', estimate_label: '预计月省 ¥28' },
              { id: 'standby_off', title: '睡前关机顶盒与饮水机待机', description: '消除夜间无效待机功耗', estimate_label: '预计月省 ¥20' },
            ],
          },
          money: {
            title: '猛省钱版',
            actions: [
              { id: 'tou_shift', title: '洗衣机改 22:00 后谷电运行', description: '谷段电价低至 0.307 元/度', estimate_label: '预计月省 ¥36' },
            ],
          },
          easy: {
            title: '零折腾保舒适版',
            actions: [
              { id: 'ac_filter', title: '顺手清洗空调滤网', description: '制冷更快且不牺牲体感', estimate_label: '预计月省 ¥15' },
            ],
          },
        },
      },
    });
  });

  // P0-3: Wallet-first hero + collapsible evidence fold
  const heroText = await page.locator('#pm-test-energy-host .pm-hero-headline').textContent();
  assert(heroText.includes('¥48') && heroText.includes('18.4'), `[${vp.name}] Wallet hero missing: ${heroText}`);
  const foldClosed = await page.evaluate(() => !document.querySelector('#pm-test-energy-host .ga-evidence-fold').open);
  assert(foldClosed, `[${vp.name}] Evidence fold should be collapsed by default`);

  // P0-1: 3-scenario chip instant re-rank + scope toggle
  await page.locator('#pm-test-energy-host .pm-scenario-chip[data-scenario-id="money"]').click();
  await page.waitForTimeout(100);
  const panelTitle = await page.locator('#pm-test-energy-host .energy-card-panel h4').textContent();
  assert(panelTitle.includes('猛省钱'), `[${vp.name}] Scenario chip did not re-rank panel: ${panelTitle}`);
  await page.locator('#pm-test-energy-host .pm-scope-btn[data-scope-type="standing"]').click();
  await page.waitForTimeout(100);
  const scopeStatus = await page.locator('#pm-test-energy-host .pm-scope-status').textContent();
  assert(scopeStatus.includes('长期习惯'), `[${vp.name}] Scope toggle status missing: ${scopeStatus}`);

  // P0-2: Surfaced '今晚试试' & '做不到换一个'
  await page.locator('#pm-test-energy-host .pm-cta-commit').first().click();
  await page.waitForTimeout(150);
  const fbText = await page.locator('#pm-test-energy-host .pm-cta-feedback').first().textContent();
  assert(fbText.includes('如果'), `[${vp.name}] If-Then feedback missing: ${fbText}`);
  await page.locator('#pm-test-energy-host .pm-cta-rescue').first().click();
  await page.waitForTimeout(150);
  const rescueText = await page.locator('#pm-test-energy-host .pm-cta-feedback').first().textContent();
  assert(rescueText.includes('定时2小时') || rescueText.includes('更低门槛'), `[${vp.name}] Rescue feedback missing: ${rescueText}`);

  await page.screenshot({ path: path.join(SHOT_DIR, `card-${vp.name}.png`), fullPage: false });

  // P1-1: Bill verify modal
  await page.locator('#pm-test-energy-host .pm-bill-cta').click();
  await page.waitForTimeout(150);
  await page.locator('#pm-bill-verify-modal .pm-primary-btn').click();
  await page.waitForTimeout(200);
  const badgeText = await page.locator('#pm-bill-verify-modal .pm-honest-badge').textContent();
  assert(badgeText.includes('未核证'), `[${vp.name}] Honest IPMVP badge missing: ${badgeText}`);
  await page.locator('#pm-bill-verify-modal .pm-modal-close').click();

  // P1-2: '我的低碳成长' drawer
  await page.evaluate(() => window.PMTheoryUX.openGrowthDrawer());
  await page.waitForTimeout(200);
  const growthText = await page.locator('#pm-growth-modal .pm-growth-kpi').textContent();
  assert(growthText.includes('¥26.0'), `[${vp.name}] Growth drawer KPI missing: ${growthText}`);
  if (vp.name === 'desktop-1280' || vp.name === 'mobile-360') {
    await page.screenshot({ path: path.join(SHOT_DIR, `growth-${vp.name}.png`), fullPage: false });
  }
  await page.locator('#pm-growth-modal .pm-modal-close').click();

  // Zero horizontal overflow
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
  assert(overflow <= 2, `[${vp.name}] Horizontal overflow: ${overflow}px`);

  assert(pageErrors.length === 0, `[${vp.name}] pageerror: ${pageErrors.join(' | ')}`);
  assert(consoleErrors.length === 0, `[${vp.name}] console.error: ${consoleErrors.join(' | ')}`);
  await ctx.close();
}

(async () => {
  const { server, port } = await startMockServer();
  const baseUrl = `http://127.0.0.1:${port}/`;
  const browser = await chromium.launch({ headless: true });
  const viewports = [
    { name: 'desktop-1280', width: 1280, height: 800 },
    { name: 'mobile-360', width: 360, height: 740 },
    { name: 'desktop-1440', width: 1440, height: 900 },
    { name: 'mobile-390', width: 390, height: 844 },
  ];
  try {
    for (const vp of viewports) {
      await runViewport(browser, baseUrl, vp);
      console.log(`PASS [${vp.name}] (${vp.width}x${vp.height}) pageerror=0 console.error=0`);
    }
    console.log('ALL 4 VIEWPORTS PM THEORY WIRE E2E PASSED');
  } finally {
    await browser.close();
    server.close();
  }
})().catch((err) => {
  console.error(err);
  process.exit(1);
});
