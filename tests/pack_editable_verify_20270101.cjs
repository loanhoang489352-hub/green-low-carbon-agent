// 4-viewport Playwright E2E verification for 13 real 3-tier atomic skills & 4-Tab CoW Pack Editing
const fs = require('fs');
const path = require('path');
const { spawn } = require('child_process');
const { chromium } = require('playwright');

const OUT_DIR = path.resolve('D:/green-agent/.dev-run/pack-editable-verify-20270101');
fs.mkdirSync(OUT_DIR, { recursive: true });

const PORT = 18941;
const BASE_URL = `http://127.0.0.1:${PORT}`;
const TMP_DATA = path.resolve('D:/green-agent/.dev-run/pack-editable-verify-20270101/data_iso');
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
import os, sys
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
  const username = 'e2epack' + String(Date.now()).slice(-6);
  const password = 'PackEdit!2027';
  const regRes = await page.request.post(`${BASE_URL}/api/auth/register`, {
    data: { username, password }
  });
  const regBody = await regRes.json();
  if (!regRes.ok()) {
    throw new Error('Register failed: ' + JSON.stringify(regBody));
  }
  const loginRes = await page.request.post(`${BASE_URL}/api/auth/login`, {
    data: { username, password }
  });
  const body = await loginRes.json();
  const token = body.session_id || body.token || (body.data && body.data.session_id);
  if (!token) throw new Error('Failed to get session_id: ' + JSON.stringify(body));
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
    // 1. Desktop 1280x800 full interactive 4-Tab CoW editing + atomic skill tree E2E
    const ctx = await browser.newContext({ viewport: { width: 1280, height: 800 } });
    const page = await ctx.newPage();
    page.on('pageerror', e => console.error('PAGE_ERR', e.message));
    const sharedToken = await ensureAuth(page);
    await page.goto(BASE_URL, { waitUntil: 'domcontentloaded' });

    // Open Skill Market tab
    await page.click('.tab[data-tab="skills"]');
    await page.waitForSelector('.skill-card', { timeout: 10000 });

    // Verify atomic skill card exists with real description & IDE directory tree
    const atomicCard = page.locator('.skill-card[data-name="travel-intent-intake"]');
    await atomicCard.waitFor({ state: 'visible', timeout: 8000 });
    const atomicDesc = await atomicCard.locator('p').first().textContent();
    if (!atomicDesc || atomicDesc.includes('该技能包挂载的原子能力')) {
      throw new Error('Atomic skill has invalid description: ' + atomicDesc);
    }
    results.assertions.push('atomic_skill_card_real_desc_ok');

    // Open atomic skill detail -> Files tab -> verify SKILL.md + references/ tree
    await atomicCard.locator('button[data-action="detail"]').click();
    await page.waitForSelector('#skill-detail-overlay .sm-detail-modal', { timeout: 6000 });
    await page.click('#skill-detail-overlay [data-detail-tab="files"]');
    await page.waitForSelector('#skill-detail-overlay .ide-tree-file[data-file-path="SKILL.md"]', { timeout: 6000 });
    await page.waitForSelector('#skill-detail-overlay .ide-tree-folder-btn[data-folder-path="references"]', { timeout: 6000 });
    await page.screenshot({ path: path.join(OUT_DIR, '01-atomic-skill-tree-1280x800.png') });
    results.assertions.push('atomic_skill_ide_tree_ok');
    await page.click('#skill-detail-overlay .pack-modal-x, #skill-detail-overlay [data-role="close"]');

    // Test per-user uninstall & re-add on travel-intent-intake
    await atomicCard.locator('button[data-action="user-uninstall"]').click();
    await page.waitForSelector('.skill-card[data-name="travel-intent-intake"] button[data-action="user-readd"]', { timeout: 6000 });
    await page.locator('.skill-card[data-name="travel-intent-intake"] button[data-action="user-readd"]').click();
    await page.waitForSelector('.skill-card[data-name="travel-intent-intake"] button[data-action="user-uninstall"]', { timeout: 6000 });
    results.assertions.push('atomic_skill_user_uninstall_readd_ok');

    // Open low-carbon-travel-pack 4-Tab modal
    const packCard = page.locator('.domain-pack-card[data-name="low-carbon-travel-pack"]');
    await packCard.waitFor({ state: 'visible', timeout: 8000 });
    await packCard.locator('button[data-action="detail"]').click();
    await page.waitForSelector('#skill-detail-overlay .pack-detail-modal', { timeout: 6000 });
    await page.waitForTimeout(400);

    // Anti-regression button check: primary edit button is NOT default gray
    const editBtnBg = await page.locator('[data-action="edit-workflow"]').evaluate(el => getComputedStyle(el).backgroundColor);
    if (editBtnBg === 'rgb(239, 239, 239)' || editBtnBg === 'rgba(0, 0, 0, 0)') {
      throw new Error('Primary edit button regressed to native gray: ' + editBtnBg);
    }

    // Tab 1: Edit workflow JSON -> Add Step -> Save
    const stepsBefore = await page.locator('.pack-step-card').count();
    await page.click('[data-action="edit-workflow"]');
    await page.waitForSelector('[data-role="workflow-editor"]');
    await page.click('[data-action="add-workflow-step"]');
    await page.screenshot({ path: path.join(OUT_DIR, '02-pack-tab1-workflow-edit-1280x800.png') });
    await page.click('[data-action="save-workflow"]');
    await page.waitForSelector('[data-role="pack-override-badge"]', { timeout: 10000 });
    const stepsAfter = await page.locator('.pack-step-card').count();
    if (stepsAfter !== stepsBefore + 1) {
      throw new Error(`Workflow step count did not increase: before=${stepsBefore}, after=${stepsAfter}`);
    }
    results.assertions.push('pack_tab1_workflow_edit_ok');

    // Tab 2: Edit global business requirements -> Save
    await page.click('[data-pack-tab="global"]');
    await page.click('[data-action="edit-business"]');
    await page.fill('[data-role="business-editor"]', '# 业务要求（E2E定制）\n\n- 优先轨道交通，暴雨天自动禁用骑行。');
    await page.click('[data-action="save-business"]');
    await page.waitForSelector('[data-panel="global"] .pack-req-body:has-text("E2E定制")', { timeout: 6000 });
    await page.screenshot({ path: path.join(OUT_DIR, '03-pack-tab2-global-edited-1280x800.png') });
    results.assertions.push('pack_tab2_global_edit_ok');

    // Tab 3: Create new stage spec dir/file & edit it
    await page.click('[data-pack-tab="stages"]');
    await page.click('[data-action="new-stage-dir"]');
    await page.fill('[data-role="new-stage-dir"]', '05-E2E复盘阶段');
    await page.fill('[data-role="new-stage-file"]', 'check.md');
    await page.fill('[data-role="new-stage-content"]', '# E2E复盘规范\n\n- 核对真实碳排与用户反馈。');
    await page.click('[data-action="confirm-create-stage"]');
    await page.waitForSelector('.ide-tree-file[data-file-path="05-E2E复盘阶段/check.md"]', { timeout: 6000 });
    await page.click('[data-action="edit-stage-file"]');
    await page.fill('[data-role="stage-editor"]', '# E2E复盘规范（已更新）\n\n- 核对真实碳排与用户反馈。');
    await page.click('[data-action="save-stage-file"]');
    await page.waitForSelector('[data-role="stage-preview"]:has-text("已更新")', { timeout: 6000 });
    await page.screenshot({ path: path.join(OUT_DIR, '04-pack-tab3-stage-edited-1280x800.png') });
    results.assertions.push('pack_tab3_stage_create_edit_ok');

    // Tab 4: Verify zero placeholder descriptions, remove a skill, re-add via picker
    await page.click('[data-pack-tab="skills"]');
    await page.waitForSelector('.pack-mounted-card', { timeout: 6000 });
    const allDescs = await page.locator('.pack-mounted-desc').allTextContents();
    if (allDescs.some(d => d.includes('该技能包挂载的原子能力'))) {
      throw new Error('Found placeholder description in Tab 4: ' + JSON.stringify(allDescs));
    }
    const mountedBefore = await page.locator('.pack-mounted-card').count();
    await page.locator('.pack-mounted-card [data-action="remove-mounted-skill"]').last().click();
    await page.waitForTimeout(400);
    const mountedAfterRemove = await page.locator('.pack-mounted-card').count();
    if (mountedAfterRemove !== mountedBefore - 1) {
      throw new Error(`Remove mounted skill failed: before=${mountedBefore}, after=${mountedAfterRemove}`);
    }
    await page.click('[data-action="open-skill-picker"]');
    await page.waitForSelector('[data-role="skill-picker"]');
    await page.screenshot({ path: path.join(OUT_DIR, '05-pack-tab4-skills-picker-1280x800.png') });
    await page.locator('[data-action="pick-mount-skill"]:not([disabled])').first().click();
    await page.waitForTimeout(400);
    results.assertions.push('pack_tab4_skills_remove_add_ok');

    // Fullscreen toggle check
    await page.click('[data-role="toggle-fullscreen"]');
    const fsBox = await page.locator('#skill-detail-overlay .sm-detail-modal').boundingBox();
    if (!fsBox || fsBox.width < 1260 || fsBox.height < 780) {
      throw new Error('Fullscreen modal did not fill 100vw x 100vh: ' + JSON.stringify(fsBox));
    }
    await page.click('[data-role="toggle-fullscreen"]');
    results.assertions.push('fullscreen_toggle_ok');

    // Reset to official default
    await page.click('[data-action="reset-pack"]');
    await page.waitForFunction(() => !document.querySelector('[data-role="pack-override-badge"]'), { timeout: 6000 });
    await page.click('[data-pack-tab="workflow"]');
    const stepsReset = await page.locator('.pack-step-card').count();
    if (stepsReset !== stepsBefore) {
      throw new Error(`Reset pack failed to restore step count: expected=${stepsBefore}, got=${stepsReset}`);
    }
    results.assertions.push('pack_reset_default_ok');
    results.viewports.push({ name: '1280x800', ok: true });

    // 2. Remaining 3 viewports layout & overflow checks (360x740, 1440x900, 390x844)
    for (const vp of [
      { width: 360, height: 740, tag: '360x740' },
      { width: 1440, height: 900, tag: '1440x900' },
      { width: 390, height: 844, tag: '390x844' },
    ]) {
      await page.setViewportSize({ width: vp.width, height: vp.height });
      await page.waitForTimeout(300);
      const overflow = await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth + 2);
      if (overflow) throw new Error(`Horizontal overflow at ${vp.tag}`);
      await page.screenshot({ path: path.join(OUT_DIR, `06-pack-modal-${vp.tag}.png`) });
      results.viewports.push({ name: vp.tag, ok: true });
    }
    await ctx.close();

    fs.writeFileSync(path.join(OUT_DIR, 'report.json'), JSON.stringify(results, null, 2), 'utf-8');
    console.log('ALL_PLAYWRIGHT_CHECKS_PASSED', JSON.stringify(results));
  } finally {
    await browser.close();
    server.kill();
  }
}

run().catch(err => {
  console.error('E2E_FAILED:', err);
  process.exit(1);
});
