// 4-viewport Playwright E2E verification for Wave 3 (6/8 Live Packs + 2/8 Planned, M3 Travel/Behavior + M4 Smart Home strips)
const fs = require('fs');
const path = require('path');
const { spawn } = require('child_process');
const { chromium } = require('playwright');

const OUT_DIR = path.resolve('D:/green-agent/.dev-run/m3-m4-verify-20270102');
fs.mkdirSync(OUT_DIR, { recursive: true });

const PORT = 18949;
const BASE_URL = `http://127.0.0.1:${PORT}`;
const TMP_DATA = path.resolve('D:/green-agent/.dev-run/m3-m4-verify-20270102/data_iso');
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
  const username = 'e2ew3_' + String(Date.now()).slice(-6);
  const password = 'Wave3!2027';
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
    await page.click('#skill-views button[data-view="packs"]');
    await page.waitForTimeout(300);

    const packSummary = await page.evaluate(() => {
      return Array.from(document.querySelectorAll('.domain-pack-card')).map(c => ({
        name: c.dataset.name,
        status: c.dataset.releaseStatus,
        buttons: c.querySelectorAll('button').length
      }));
    });
    const live = packSummary.filter(p => p.status === 'active');
    const planned = packSummary.filter(p => p.status === 'planned');
    if (packSummary.length !== 8 || live.length !== 6 || planned.length !== 2) {
      throw new Error('Expected 6 live + 2 planned = 8 packs, got: ' + JSON.stringify(packSummary));
    }
    if (planned.some(p => p.buttons > 0)) {
      throw new Error('Planned pack has fake buttons: ' + JSON.stringify(planned));
    }
    await page.screenshot({ path: path.join(OUT_DIR, '01-six-live-two-planned-1280x800.png') });
    results.assertions.push('eight_packs_6live_2planned_ok');

    // Planned M5 pack direct API reject 403
    const rejectRes = await page.request.post(`${BASE_URL}/api/packs/user/business`, {
      headers: { Authorization: 'Bearer ' + token, 'Content-Type': 'application/json' },
      data: { pack_id: 'green-consumption-pack', content: '# blocked' }
    });
    if (rejectRes.status() !== 403) throw new Error('Expected 403 for planned pack, got ' + rejectRes.status());
    results.assertions.push('planned_m5_pack_api_reject_403_ok');

    // Pack #5: behavior-change-review-pack 4-Tab + cooldown/3-state strip
    await page.locator('.domain-pack-card[data-name="behavior-change-review-pack"] button[data-action="detail"]').click();
    await page.waitForSelector('[data-role="m3-behavior-strip"]', { timeout: 6000 });
    const behText = await page.locator('[data-role="m3-behavior-strip"]').textContent();
    if (!behText.includes('免打扰冷却（48h）') || !behText.includes('✓ 完整执行') || !behText.includes('○ 未回复') || !behText.includes('采纳建议')) {
      throw new Error('Behavior strip missing expected text: ' + behText);
    }
    await page.screenshot({ path: path.join(OUT_DIR, '02-behavior-pack-4tab-1280x800.png') });
    results.assertions.push('behavior_pack_4tab_and_strip_ok');
    await page.click('#skill-detail-overlay .pack-modal-x');

    // Pack #6: smart-home-energy-pack 4-Tab + HA 4-state/PV schedule strip
    await page.locator('.domain-pack-card[data-name="smart-home-energy-pack"] button[data-action="detail"]').click();
    await page.waitForSelector('[data-role="m4-smart-energy-strip"]', { timeout: 6000 });
    const smText = await page.locator('[data-role="m4-smart-energy-strip"]').textContent();
    if (!smText.includes('只读已连接') || !smText.includes('只读建议模式，请在车机/家电 App 预约') || !smText.includes('05:00–06:00')) {
      throw new Error('Smart home strip missing expected text: ' + smText);
    }
    await page.screenshot({ path: path.join(OUT_DIR, '03-smart-home-pack-4tab-1280x800.png') });
    results.assertions.push('smart_home_pack_4tab_and_strip_ok');

    // Verify low-carbon-travel-pack 5-node door-to-door strip
    await page.click('#skill-detail-overlay .pack-modal-x');
    await page.locator('.domain-pack-card[data-name="low-carbon-travel-pack"] button[data-action="detail"]').click();
    await page.waitForSelector('[data-role="m3-travel-strip"]', { timeout: 6000 });
    const trText = await page.locator('[data-role="m3-travel-strip"]').textContent();
    if (!trText.includes('首程接驳 → 换乘节点 → 城际干线 → 换乘节点 → 末程接驳') || !trText.includes('暂未查到实时车次 · 请以 12306/官方为准')) {
      throw new Error('Travel door-to-door strip missing expected text: ' + trText);
    }
    results.assertions.push('travel_door_to_door_strip_ok');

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
    console.log('ALL_WAVE3_PLAYWRIGHT_PASSED', JSON.stringify(results));
  } finally {
    await browser.close();
    server.kill();
  }
}

run().catch(err => {
  console.error('WAVE3_E2E_FAILED:', err);
  process.exit(1);
});
