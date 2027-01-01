// Synthetic sessions, local assets and intercepted API calls only. No product server required.
'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { chromium } = require('playwright');
const root = path.resolve(__dirname, '..');
const origin = 'https://green.test';
const viewports = [[1280, 800], [360, 740], [1440, 900], [390, 844]];

function pack(name) {
  const source = JSON.parse(fs.readFileSync(path.join(root, 'packs', name, 'pack.json'), 'utf8'));
  return { ...source, name, scope: 'pack', kind: 'domain_pack', healthy: true,
    entry_id: 'pack-' + name, enabled: true, status: 'active', installed: true,
    skill_count: source.skills.length, gate_count: source.orchestration_dag.gates.length };
}

function syntheticSkills() {
  return [
    {
      entry_id: 'skill-111111111111111111111111',
      scope: 'builtin',
      name: 'low_carbon_travel',
      name_cn: '低碳出行规划（内置）',
      version: '2.0.0',
      description: '宿主内置低碳出行能力，提供路线与碳排核算。',
      category: 'travel',
      tools: ['travel_planning'],
      permissions: [],
      source: 'builtin',
      gate: 'approved',
      execution_mode: 'executable',
      installed: true,
      enabled: true,
      effective_active: true,
      context_eligible: true,
      tool_callable: true,
      admission_status: 'approved',
      error_reason: [],
      action_target: { type: 'builtin', scope: 'builtin', name: 'low_carbon_travel', mutable: false },
      installable: false,
      status: 'active'
    },
    {
      entry_id: 'skill-222222222222222222222222',
      scope: 'installed',
      name: 'low-carbon-travel',
      name_cn: '低碳出行扩展包',
      version: '1.5.2',
      description: '独立安装的低碳出行扩展，可单独启停与回退。',
      category: 'travel',
      tools: ['travel_planning'],
      permissions: ['network:outbound'],
      source: 'local:skills/low-carbon-travel',
      gate: 'approved',
      execution_mode: 'executable',
      installed: true,
      enabled: false,
      effective_active: false,
      context_eligible: false,
      tool_callable: false,
      admission_status: 'disabled',
      error_reason: [],
      action_target: { type: 'extension', scope: 'installed', name: 'low-carbon-travel', mutable: true },
      installable: false,
      status: 'installed'
    },
    {
      entry_id: 'skill-333333333333333333333333',
      scope: 'system',
      name: 'doc_guide_skill',
      name_cn: '低碳写作指导（只读）',
      version: '1.0.0',
      description: '纯文档规范参考，无脚本与工具调用。',
      category: 'general',
      tools: [],
      permissions: [],
      source: 'system:skills/.system/doc_guide_skill',
      gate: 'approved',
      execution_mode: 'readonly_guidance',
      installed: true,
      enabled: true,
      effective_active: true,
      context_eligible: true,
      tool_callable: false,
      admission_status: 'approved',
      error_reason: [],
      action_target: { type: 'system', scope: 'system', name: 'doc_guide_skill', mutable: false },
      installable: false,
      status: 'guidance'
    },
    {
      entry_id: 'skill-444444444444444444444444',
      scope: 'local',
      name: 'perm_exec_skill',
      name_cn: '碳排同步插件',
      version: '1.1.0',
      description: '需要逐项确认网络与文件权限的可执行技能。',
      category: 'carbon',
      tools: ['carbon_sync'],
      permissions: ['network:outbound', 'fs:read'],
      source: 'local:skills/perm_exec_skill',
      gate: 'approved',
      execution_mode: 'executable',
      installed: false,
      enabled: false,
      effective_active: false,
      context_eligible: false,
      tool_callable: false,
      admission_status: 'approved',
      error_reason: [],
      action_target: { type: 'extension', scope: 'local', name: 'perm_exec_skill', mutable: true },
      installable: true,
      status: 'available'
    }
  ];
}

async function fixture(browser, width, height) {
  const context = await browser.newContext({
    viewport: { width, height }, hasTouch: width <= 390, isMobile: width <= 390,
    offline: true, serviceWorkers: 'block'
  });
  const requests = [], errors = [];
  const catalog = { skills: syntheticSkills(), packs: [pack('household-energy-pack'), pack('low-carbon-travel-pack')] };
  await context.addInitScript(() => {
    localStorage.setItem('green_agent_session_id', 'mock-session');
    localStorage.setItem('green_agent_account_id', 'mock-account');
    localStorage.setItem('green_agent_user_id', 'mock-user');
  });
  await context.route('**/*', async route => {
    const request = route.request(), url = new URL(request.url()), p = url.pathname;
    if (url.origin !== origin) return route.abort();
    if (!p.startsWith('/api/')) {
      const file = path.join(root, 'web', p === '/' ? 'index.html' : path.basename(p));
      return fs.existsSync(file) && fs.statSync(file).isFile()
        ? route.fulfill({ path: file }) : route.fulfill({ status: 404, body: '' });
    }
    requests.push([request.method(), p, request.postData()]);
    let status = 200, json = {};
    if (p === '/api/auth/check') json = { valid: true, username: '合成用户', user_id: 'mock-user' };
    else if (p === '/api/chat/capabilities') json = { transport: 'polling', commands_version: 1, runs: true };
    else if (p === '/api/skills') json = catalog;
    else if (p === '/api/skills/files') json = { available: false, reason: '合成测试快照', origins: [], files: [] };
    else if (p === '/api/skills/toggle') {
      // Simulate HTTP 200 with admission_rejected payload
      json = {
        name: 'low-carbon-travel',
        enabled: false,
        effective_active: false,
        admission_status: 'admission_rejected',
        error_reason: ['checksum_mismatch'],
        applied: { status: 'admission_rejected', reason: 'checksum_mismatch', errors: ['checksum_mismatch'] }
      };
    } else if (p === '/api/skills/install') {
      // Simulate HTTP 200 with rejected empty body
      json = {};
    } else if (p === '/api/skills/rollback') {
      json = { name: 'low-carbon-travel', status: 'rolled_back', enabled: false, effective_active: false, admission_status: 'rolled_back', error_reason: [] };
    } else if (p === '/api/health') json = { status: 'healthy' };
    else if (p === '/api/models' || p === '/api/models/available') json = { models: [] };
    else if (p === '/api/runs') { status = 403; json = { error: { message: '离线拦截' } }; }
    return route.fulfill({ status, json });
  });
  const page = await context.newPage();
  page.setDefaultTimeout(5000);
  page.on('pageerror', error => errors.push(error.message));
  await page.goto(origin);
  await page.waitForFunction(() => document.querySelector('#header-user-area').textContent.includes('合成用户'));
  await page.evaluate(() => {
    window.__marketToasts = [];
    const orig = window.showFeedbackToast;
    window.showFeedbackToast = function (msg, kind) {
      window.__marketToasts.push({ msg: String(msg), kind: kind || 'info' });
      if (typeof orig === 'function') return orig.apply(this, arguments);
    };
  });
  await page.locator('.tab[data-tab="skills"]').evaluate(el => el.click());
  await page.waitForSelector('#skill-grid .skill-card');
  return { context, page, catalog, requests, errors };
}

async function previewTest(browser, width, height) {
  const { context, page, requests, errors } = await fixture(browser, width, height);
  try {
    const input = page.locator('#message-input');
    await input.evaluate(el => { el.value = '合成草稿要保留'; });
    const trigger = page.locator('[data-name="household-energy-pack"] [data-action="try-pack"]');
    const activate = button => width <= 390 ? button.tap() : button.click();
    const shots = process.env.MARKET_TEST_CAPTURES;
    if (shots) await page.screenshot({path: path.join(shots, 'market-' + width + '.png')});

    // 1. Responsive overflow & >=44px mobile touch targets
    const layout = await page.evaluate(() => {
      const docOverflow = document.documentElement.scrollWidth - document.documentElement.clientWidth;
      const tab = document.getElementById('skills-tab');
      const tabOverflow = tab.scrollWidth - tab.clientWidth;
      const btns = Array.from(document.querySelectorAll('#skill-views button, #skill-grid .skill-actions button'))
        .filter(el => el.offsetParent !== null)
        .map(el => ({ text: el.textContent.trim(), h: el.getBoundingClientRect().height, w: el.getBoundingClientRect().width }));
      return { docOverflow, tabOverflow, btns };
    });
    assert(layout.docOverflow <= 1 && layout.tabOverflow <= 1, `Horizontal overflow at ${width}x${height}: ${JSON.stringify(layout)}`);
    if (width <= 390) {
      const tooSmall = layout.btns.filter(b => b.h < 43.5);
      assert.deepEqual(tooSmall, [], `Mobile touch targets < 44px at ${width}x${height}: ${JSON.stringify(tooSmall)}`);
    }

    // 2. Trial sandbox isolation & draft preservation
    const since = requests.length;
    await activate(trigger);
    await page.waitForTimeout(320);
    const writes = () => requests.slice(since).filter(([verb, p]) =>
      verb !== 'GET' && /^\/api\/(runs|chat|profile|memory|conversation|user|feedback)/.test(p));
    assert.deepEqual(writes(), [], '试用不能创建会话、提交示例、写入画像或记忆');
    const sample = page.locator('#skill-detail-overlay [data-role="sample"]');
    assert((await sample.textContent()).includes('空调'));
    assert.equal(await input.inputValue(), '合成草稿要保留');
    await page.keyboard.press('Escape');
    if (width > 390) assert(await trigger.evaluate(el => document.activeElement === el));
    await activate(page.locator('[data-name="household-energy-pack"] [data-action="detail"]'));
    await activate(page.locator('#skill-detail-overlay [data-role="try-pack"]'));
    await sample.waitFor();
    await activate(page.locator('#skill-detail-overlay [data-role="ask"]'));
    assert(await input.isVisible());
    assert.equal(await input.inputValue(), '合成草稿要保留');
    assert.deepEqual(writes(), []);

    // Switch back to skills tab for Track 2C assertions
    await page.locator('.tab[data-tab="skills"]').evaluate(el => el.click());
    await page.waitForSelector('#skill-grid .skill-card');

    // 3. Same-name coexistence: builtin v2.0.0 ("内置 · 只读") & extension v1.5.2 ("扩展 · 可执行")
    const builtinCard = page.locator('.skill-card[data-scope="builtin"][data-name="low_carbon_travel"]');
    const extCard = page.locator('.skill-card[data-scope="installed"][data-name="low-carbon-travel"]');
    assert.equal(await builtinCard.count(), 1, 'Builtin card must render independently');
    assert.equal(await extCard.count(), 1, 'Extension card must render independently');
    assert.notEqual(await builtinCard.getAttribute('data-entry-id'), await extCard.getAttribute('data-entry-id'));
    assert((await builtinCard.innerText()).includes('内置 · 只读'));
    assert((await builtinCard.innerText()).includes('v2.0.0'));
    assert((await extCard.innerText()).includes('扩展 · 可执行'));
    assert((await extCard.innerText()).includes('v1.5.2'));

    // 4. Three user-task views: discover / packs / mine
    await activate(page.locator('#skill-views button[data-view="packs"]'));
    assert.equal(await page.locator('#skill-grid .domain-pack-card').count(), 2, '场景方案 view shows packs');
    assert.equal(await page.locator('#skill-grid .skill-card:not(.domain-pack-card)').count(), 0);

    await activate(page.locator('#skill-views button[data-view="mine"]'));
    assert.equal(await page.locator('#skill-grid .domain-pack-card').count(), 0, '我的技能 view hides packs');
    assert.equal(await builtinCard.count(), 1);
    assert.equal(await extCard.count(), 1);

    // 5. HTTP 200 admission_rejected must NEVER toast success; shows error + disables trial + shows 重试/回退/移除
    await page.evaluate(() => { window.__marketToasts = []; });
    await activate(extCard.locator('button[data-action="toggle"]'));
    await page.waitForSelector('.skill-card-faulty .skill-error-banner');
    const toggleToasts = await page.evaluate(() => window.__marketToasts);
    assert(!toggleToasts.some(t => t.kind === 'success'), 'admission_rejected must never toast success');
    assert(toggleToasts.some(t => t.kind === 'error' && t.msg.includes('checksum_mismatch')), 'must toast error reason');
    const faultyCard = page.locator('.skill-card-faulty[data-name="low-carbon-travel"]');
    assert((await faultyCard.locator('.skill-error-banner').innerText()).includes('checksum_mismatch'));
    assert.equal(await faultyCard.locator('button[data-action="try-skill"]').isDisabled(), true, 'trial disabled on faulty package');
    assert.equal(await faultyCard.locator('button[data-action="retry"]').count(), 1);
    assert.equal(await faultyCard.locator('button[data-action="rollback"]').count(), 1);
    assert.equal(await faultyCard.locator('button[data-action="uninstall"]').count(), 1);
    // Rollback clears faulty state
    await activate(faultyCard.locator('button[data-action="rollback"]'));
    await page.waitForFunction(() => !document.querySelector('.skill-card-faulty[data-name="low-carbon-travel"]'));

    // 6. Read-only guidance vs Executable per-permission checklist + restricted state
    await activate(page.locator('#skill-views button[data-view="discover"]'));
    const docCard = page.locator('.skill-card[data-name="doc_guide_skill"]');
    assert((await docCard.innerText()).includes('只读指导'));
    await activate(docCard.locator('button[data-action="detail"]'));
    await page.waitForSelector('#skill-detail-overlay [data-role="readonly-notice"]');
    assert.equal(await page.locator('#skill-detail-overlay [data-role="perm-checklist"]').count(), 0, 'Read-only guidance must not show permission checklist');
    await page.keyboard.press('Escape');

    const permCard = page.locator('.skill-card[data-name="perm_exec_skill"]');
    assert((await permCard.innerText()).includes('已通过人工审核'), 'Approved extension shows manual review badge');
    await activate(permCard.locator('button[data-action="detail"]'));
    await page.waitForSelector('#skill-detail-overlay [data-role="perm-checklist"]');
    // Deny one permission -> explicit 受限态 badge & notice
    await page.locator('#skill-detail-overlay input[data-perm="network:outbound"]').uncheck();
    await page.waitForSelector('#skill-detail-overlay [data-role="restricted-notice"]:not([hidden])');
    assert((await page.locator('#skill-detail-overlay [data-role="restricted-notice"]').innerText()).includes('受限态'));
    // Test empty HTTP 200 body on install -> never toasts success
    await page.evaluate(() => { window.__marketToasts = []; });
    await activate(page.locator('#skill-detail-overlay button[data-role="install"]'));
    await page.waitForFunction(() => window.__marketToasts.some(t => t.kind === 'error'));
    const installToasts = await page.evaluate(() => window.__marketToasts);
    assert(!installToasts.some(t => t.kind === 'success'), 'Empty 200 body must never toast success');
    assert((await permCard.innerText()).includes('受限态'), 'Card reflects restricted state');

    // 7. Multi-skill switcher (no re-auth for granted), replan degraded banner & zero writes
    const writesBeforeOrch = requests.length;
    await page.evaluate(() => {
      let host = document.getElementById('orch-test-host');
      if (!host) {
        host = document.createElement('div');
        host.id = 'orch-test-host';
        document.getElementById('skills-tab').prepend(host);
      }
      window.SkillMarket.renderOrchestrationBanner(host, {
        candidates: [
          { key: 'travel@builtin:2.0.0', name: 'low_carbon_travel', label: '低碳出行', source_label: '内置 v2.0.0', requires_auth: false },
          { key: 'travel@installed:1.5.2', name: 'low-carbon-travel', label: '低碳出行', source_label: '扩展 v1.5.2', requires_auth: true }
        ],
        granted_keys: ['travel@installed:1.5.2'],
        replan: {
          status: 'degraded_clarify',
          preserved_summary: '前序 2 站已核验',
          failure_reason: '第 3 站未匹配候选'
        }
      });
    });
    const switcher = page.locator('#orch-test-host .skill-switcher');
    assert.equal(await switcher.locator('.skill-active-label').getAttribute('data-active-source'), '内置 v2.0.0');
    const switchExtBtn = switcher.locator('button[data-cand-index="1"]');
    await switchExtBtn.focus();
    await page.keyboard.press('Enter');
    assert.equal(await switcher.locator('.skill-active-label').getAttribute('data-active-source'), '扩展 v1.5.2');
    assert((await switcher.locator('[data-role="auth-hint"]').innerText()).includes('无需重复授权'));
    const replanBanner = page.locator('#orch-test-host [data-role="replan-banner"]');
    assert((await replanBanner.innerText()).includes('已保留上一可用方案'));
    assert((await replanBanner.innerText()).includes('第 3 站未匹配候选'));
    assert.equal(await replanBanner.locator('button[data-action="replan-retry"]').count(), 1);
    assert.equal(await replanBanner.locator('button[data-action="replan-switch"]').count(), 1);
    const orchWrites = requests.slice(writesBeforeOrch).filter(([verb, p]) =>
      verb !== 'GET' && /^\/api\/(runs|chat|profile|memory)/.test(p));
    assert.deepEqual(orchWrites, [], 'Switcher & replan banner must not auto-send or write profile/memory');
    const overflowAfter = await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth + 1);
    assert.equal(overflowAfter, false, 'No horizontal overflow after orchestration banner');

    assert.deepEqual(errors, []);
    console.log('PASS market safety & Track 2C', width, height);
  } finally {
    await context.close();
  }
}

(async () => {
  const browser = await chromium.launch({ channel: process.env.MARKET_TEST_BROWSER || 'chrome', headless: true });
  try {
    for (const size of viewports) await previewTest(browser, ...size);
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
