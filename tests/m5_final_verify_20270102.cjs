// 4-viewport Playwright E2E verification for Final Wave 4 (M5: 8/8 ALL LIVE Packs, Anti-Greenwashing & Non-Medical Disclaimer)
const fs = require('fs');
const path = require('path');
const { spawn } = require('child_process');
const { chromium } = require('playwright');

const OUT_DIR = path.resolve('D:/green-agent/.dev-run/m5-final-verify-20270102');
fs.mkdirSync(OUT_DIR, { recursive: true });

const PORT = 18953;
const BASE_URL = `http://127.0.0.1:${PORT}`;
const TMP_DATA = path.resolve('D:/green-agent/.dev-run/m5-final-verify-20270102/data_iso');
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
  const username = 'e2em5_' + String(Date.now()).slice(-6);
  const password = 'Wave4M5!2027';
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
    await ensureAuth(page);
    await page.goto(BASE_URL, { waitUntil: 'domcontentloaded' });

    await page.click('.tab[data-tab="skills"]');
    await page.waitForSelector('.domain-pack-card', { timeout: 12000 });
    await page.click('#skill-views button[data-view="packs"]');
    await page.waitForTimeout(300);

    // Strictly 8/8 ALL LIVE packs!
    const packSummary = await page.evaluate(() => {
      return Array.from(document.querySelectorAll('.domain-pack-card')).map(c => ({
        name: c.dataset.name,
        status: c.dataset.releaseStatus,
        buttons: c.querySelectorAll('button').length
      }));
    });
    const live = packSummary.filter(p => p.status === 'active');
    const planned = packSummary.filter(p => p.status === 'planned');
    if (packSummary.length !== 8 || live.length !== 8 || planned.length !== 0) {
      throw new Error('Expected 8/8 ALL LIVE packs, got: ' + JSON.stringify(packSummary));
    }
    await page.screenshot({ path: path.join(OUT_DIR, '01-all-eight-packs-live-1280x800.png') });
    results.assertions.push('all_eight_packs_8_of_8_live_ok');

    // Pack #7: green-consumption-pack 4-Tab + anti-greenwashing strip
    await page.locator('.domain-pack-card[data-name="green-consumption-pack"] button[data-action="detail"]').click();
    await page.waitForSelector('[data-role="m5-consumption-strip"]', { timeout: 6000 });
    const gcText = await page.locator('[data-role="m5-consumption-strip"]').textContent();
    if (!gcText.includes('按品类均值估算，非品牌官方核算') || !gcText.includes('反漂绿护栏已启用')) {
      throw new Error('Green consumption strip missing required text: ' + gcText);
    }
    if (gcText.includes('绝对零碳') || gcText.includes('100%环保')) {
      throw new Error('Greenwashing phrase leaked into UI: ' + gcText);
    }
    await page.screenshot({ path: path.join(OUT_DIR, '02-green-consumption-pack-1280x800.png') });
    results.assertions.push('green_consumption_pack_4tab_anti_greenwashing_ok');
    await page.click('#skill-detail-overlay .pack-modal-x');

    // Pack #8: low-carbon-diet-pack 4-Tab + non-medical disclaimer strip
    await page.locator('.domain-pack-card[data-name="low-carbon-diet-pack"] button[data-action="detail"]').click();
    await page.waitForSelector('[data-role="m5-diet-strip"]', { timeout: 6000 });
    const dietText = await page.locator('[data-role="m5-diet-strip"]').textContent();
    if (!dietText.includes('不构成医学诊断、临床营养处方或药物替代建议') || !dietText.includes('每周 1–2 餐温和替换')) {
      throw new Error('Low-carbon diet strip missing medical disclaimer or gentle swap: ' + dietText);
    }
    if (dietText.includes('偷懒') || dietText.includes('强制全素') || dietText.includes('可治愈')) {
      throw new Error('Forbidden diet phrase leaked into UI: ' + dietText);
    }
    await page.screenshot({ path: path.join(OUT_DIR, '03-low-carbon-diet-pack-1280x800.png') });
    results.assertions.push('low_carbon_diet_pack_4tab_medical_disclaimer_ok');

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
    console.log('ALL_M5_FINAL_PLAYWRIGHT_PASSED', JSON.stringify(results));
  } finally {
    await browser.close();
    server.kill();
  }
}

run().catch(err => {
  console.error('M5_E2E_FAILED:', err);
  process.exit(1);
});
