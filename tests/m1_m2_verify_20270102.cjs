// 4-viewport Playwright E2E verification for Wave 2 (8-Pack Progressive Roadmap, New Policy & Carbon Account Packs, Factor Version & 3-State Specs)
const fs = require('fs');
const path = require('path');
const { spawn } = require('child_process');
const { chromium } = require('playwright');

const OUT_DIR = path.resolve('D:/green-agent/.dev-run/m1-m2-verify-20270102');
fs.mkdirSync(OUT_DIR, { recursive: true });

const PORT = 18945;
const BASE_URL = `http://127.0.0.1:${PORT}`;
const TMP_DATA = path.resolve('D:/green-agent/.dev-run/m1-m2-verify-20270102/data_iso');
fs.rmSync(TMP_DATA, { recursive: true, force: true });
fs.mkdirSync(TMP_DATA, { recursive: true });

function startServer() {
  const env = Object.assign({}, process.env, {
    PYTHONPATH: 'D:/green-agent/src',
    DATA_DIR: TMP_DATA,
    GREEN_AGENT_DATA_DIR: TMP_DATA,
    SKILL_MARKET_DIR: path.join(TMP_DATA, 'skill_market'),
    HOST: '127.0.0.1',
    PORT: String(PORT),
    INVITE_CODE: '',
    REGISTRATION_OPEN: 'true',
    PYTHONIOENCODING: 'utf-8',
  });
  const pyCode = `
import os
from pathlib import Path
import paths
base = Path(os.environ['DATA_DIR'])
paths.DATA_DIR = base
paths.SKILL_MARKET_DIR = base / 'skill_market'
paths.SKILL_MARKET_CACHE = paths.SKILL_MARKET_DIR / 'cache'
paths.SKILL_MARKET_TMP = paths.SKILL_MARKET_DIR / 'tmp'
paths.SKILL_MARKET_DB = paths.SKILL_MARKET_DIR / 'market.db'
from server.app import init_app, create_handler, BoundedThreadingHTTPServer
init_app()
srv = BoundedThreadingHTTPServer(('127.0.0.1', int(os.environ['PORT'])), create_handler())
print('SERVER_READY', flush=True)
srv.serve_forever()
`;
  const proc = spawn('python', ['-u', '-c', pyCode], { env, cwd: 'D:/green-agent' });
  return new Promise((resolve, reject) => {
    let logs = '';
    const timer = setTimeout(() => reject(new Error('Server timeout: ' + logs)), 20000);
    proc.stdout.on('data', d => {
      const s = d.toString();
      logs += s;
      if (s.includes('SERVER_READY')) {
        clearTimeout(timer);
        resolve(proc);
      }
    });
    proc.stderr.on('data', d => { logs += d.toString(); });
    proc.on('exit', code => {
      clearTimeout(timer);
      reject(new Error('Server exited early ' + code + ': ' + logs));
    });
  });
}

async function ensureAuth(page) {
  const username = 'e2ew2_' + String(Date.now()).slice(-6);
  const password = 'Wave2!2027';
  const regRes = await page.request.post(`${BASE_URL}/api/auth/register`, { data: { username, password } });
  if (!regRes.ok()) throw new Error('Register failed: ' + await regRes.text());
  const loginRes = await page.request.post(`${BASE_URL}/api/auth/login`, { data: { username, password } });
  const body = await loginRes.json();
  const token = body.session_id || body.token;
  if (!token) throw new Error('No session_id: ' + JSON.stringify(body));
  await page.addInitScript(t => {
    localStorage.setItem('green_agent_session_id', t);
    localStorage.setItem('green_agent_token', t);
  }, token);
  return token;
}

async function run() {
  const server = await startServer();
  const browser = await chromium.launch({ headless: true });
  const results = { viewports: [], assertions: [] };

  try {
    const ctx = await browser.newContext({ viewport: { width: 1280, height: 800 } });
    const page = await ctx.newPage();
    const token = await ensureAuth(page);
    await page.goto(BASE_URL, { waitUntil: 'domcontentloaded' });

    await page.click('.tab[data-tab="skills"]');
    await page.waitForSelector('.domain-pack-card', { timeout: 12000 });

    // Switch to packs view to verify strictly 8 unique packs (4 live + 4 planned)
    await page.click('#skill-views button[data-view="packs"]');
    await page.waitForTimeout(300);

    const packSummary = await page.evaluate(() => {
      const cards = Array.from(document.querySelectorAll('.domain-pack-card'));
      return cards.map(c => ({
        name: c.dataset.name,
        status: c.dataset.releaseStatus,
        buttons: c.querySelectorAll('button').length,
        badge: c.querySelector('[data-role="planned-badge"], [data-role="live-pack-badge"]')?.textContent || ''
      }));
    });
    if (packSummary.length !== 8) {
      throw new Error('Expected strictly 8 pack cards, got: ' + JSON.stringify(packSummary));
    }
    const live = packSummary.filter(p => p.status === 'active');
    const planned = packSummary.filter(p => p.status === 'planned');
    if (live.length !== 4 || planned.length !== 4) {
      throw new Error(`Expected 4 live + 4 planned, got live=${live.length}, planned=${planned.length}`);
    }
    if (planned.some(p => p.buttons > 0)) {
      throw new Error('Planned pack MUST NOT have fake action buttons: ' + JSON.stringify(planned));
    }
    await page.screenshot({ path: path.join(OUT_DIR, '01-eight-packs-roadmap-1280x800.png') });
    results.assertions.push('eight_packs_4live_4planned_no_fake_buttons_ok');

    // Direct API reject check for planned pack (403 PACK_NOT_LAUNCHED)
    const rejectRes = await page.request.post(`${BASE_URL}/api/packs/user/business`, {
      headers: { Authorization: 'Bearer ' + token, 'Content-Type': 'application/json' },
      data: { pack_id: 'behavior-change-review-pack', content: '# illegal' }
    });
    if (rejectRes.status() !== 403) {
      throw new Error('Expected 403 for planned pack write, got ' + rejectRes.status());
    }
    results.assertions.push('planned_pack_api_reject_403_ok');

    // Open new personal-carbon-account-pack 4-Tab detail & verify governance strips
    await page.locator('.domain-pack-card[data-name="personal-carbon-account-pack"] button[data-action="detail"]').click();
    await page.waitForSelector('#skill-detail-overlay .pack-detail-modal', { timeout: 6000 });
    await page.waitForSelector('[data-role="factor-version-strip"]', { timeout: 6000 });
    await page.click('[data-action="toggle-factor-history"]');
    const govText = await page.locator('[data-role="pack-governance-strips"]').textContent();
    if (!govText.includes('0.5306') || !govText.includes('0.5302') || !govText.includes('0.5089') || !govText.includes('生态环境部')) {
      throw new Error('Missing factor version history text: ' + govText);
    }
    if (!govText.includes('补贴待核验') || !govText.includes('已过期') || !govText.includes('需满足地区条件')) {
      throw new Error('Missing 2027 subsidy 3-state labels: ' + govText);
    }
    if (govText.includes('必得') || govText.includes('必领')) {
      throw new Error('Forbidden guaranteed subsidy wording found!');
    }
    if (!govText.includes('✓ 完整执行') || !govText.includes('◐ 部分执行') || !govText.includes('○ 未回复')) {
      throw new Error('Missing 3-state adherence dual-encoded pills: ' + govText);
    }
    await page.screenshot({ path: path.join(OUT_DIR, '02-carbon-account-pack-governance-1280x800.png') });
    results.assertions.push('carbon_account_pack_4tab_and_governance_strips_ok');

    // Check green-policy-audit-pack opens 4-Tab cleanly
    await page.click('#skill-detail-overlay .pack-modal-x');
    await page.locator('.domain-pack-card[data-name="green-policy-audit-pack"] button[data-action="detail"]').click();
    await page.waitForSelector('#skill-detail-overlay .pack-detail-modal', { timeout: 6000 });
    await page.click('[data-pack-tab="skills"]');
    await page.waitForSelector('.pack-mounted-card', { timeout: 6000 });
    await page.screenshot({ path: path.join(OUT_DIR, '03-policy-pack-4tab-skills-1280x800.png') });
    results.assertions.push('policy_pack_4tab_ok');

    results.viewports.push({ name: '1280x800', ok: true });

    // Remaining 3 viewports (360x740, 1440x900, 390x844)
    for (const vp of [
      { width: 360, height: 740, tag: '360x740' },
      { width: 1440, height: 900, tag: '1440x900' },
      { width: 390, height: 844, tag: '390x844' },
    ]) {
      await page.setViewportSize({ width: vp.width, height: vp.height });
      await page.waitForTimeout(300);
      const overflow = await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth + 2);
      if (overflow) throw new Error(`Horizontal overflow at ${vp.tag}`);
      await page.screenshot({ path: path.join(OUT_DIR, `04-pack-modal-${vp.tag}.png`) });
      results.viewports.push({ name: vp.tag, ok: true });
    }
    await ctx.close();

    fs.writeFileSync(path.join(OUT_DIR, 'report.json'), JSON.stringify(results, null, 2), 'utf-8');
    console.log('ALL_WAVE2_PLAYWRIGHT_PASSED', JSON.stringify(results));
  } finally {
    await browser.close();
    server.kill();
  }
}

run().catch(err => {
  console.error('WAVE2_E2E_FAILED:', err);
  process.exit(1);
});
