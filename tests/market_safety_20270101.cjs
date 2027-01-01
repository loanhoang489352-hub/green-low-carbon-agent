// Synthetic sessions, local assets and intercepted API calls only. No product server required.
'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { chromium } = require('playwright');
const root = path.resolve(__dirname, '..');
const origin = 'https://green.test';
const viewports = [[1280, 800], [360, 740], [1440, 900], [390, 844]];
const shotDir = process.env.MARKET_TEST_CAPTURES || path.join(root, '.dev-run', 'skill-ui-verify-20270101');
fs.mkdirSync(shotDir, { recursive: true });

function loadFourTabs(packName) {
  const dir = path.join(root, 'packs', packName);
  const workflow = JSON.parse(fs.readFileSync(path.join(dir, 'workflow.json'), 'utf8'));
  const platformMd = fs.readFileSync(path.join(dir, 'global_requirements', 'platform.md'), 'utf8');
  const businessMd = fs.readFileSync(path.join(dir, 'global_requirements', 'business.md'), 'utf8');
  const stageRoot = path.join(dir, 'stage_specs');
  const stages = fs.readdirSync(stageRoot).sort().map(stageId => {
    const sdir = path.join(stageRoot, stageId);
    const files = fs.readdirSync(sdir).sort().map(fname => ({
      path: `stage_specs/${stageId}/${fname}`,
      name: fname,
      size: fs.statSync(path.join(sdir, fname)).size
    }));
    return { stage_id: stageId, title: stageId, files };
  });
  const packMeta = JSON.parse(fs.readFileSync(path.join(dir, 'pack.json'), 'utf8'));
  const mounted = (packMeta.skills || []).map(s => ({
    id: s.id, name: s.id, name_cn: s.name_cn || s.id, version: s.version || '2.0.0',
    description: s.description || '原子技能能力', scope: 'builtin', role: s.role || 'critical'
  }));
  return {
    pack_id: packName,
    updated_at: '2027-01-01',
    workflow,
    global_requirements: {
      injection_mode: 'full_context',
      injection_label: '全量注入上下文 · 每个会话可见',
      platform: { title: '平台要求（官方维护）', content: platformMd },
      business: { title: '业务要求（跨阶段约定）', content: businessMd }
    },
    stage_specs: {
      injection_mode: 'directory_only',
      injection_label: '仅目录注入上下文 · 使用时按需加载',
      stages
    },
    mounted_skills: mounted
  };
}

function pack(name) {
  const source = JSON.parse(fs.readFileSync(path.join(root, 'packs', name, 'pack.json'), 'utf8'));
  return {
    ...source, name, scope: 'pack', kind: 'domain_pack', healthy: true,
    entry_id: 'pack-' + name, enabled: true, status: 'active', installed: true,
    skill_count: source.skills.length, gate_count: source.orchestration_dag.gates.length,
    four_tabs: loadFourTabs(name)
  };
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
      entry_id: 'skill-222222222222222222222223',
      scope: 'local',
      name: 'low-carbon-travel-local',
      name_cn: '低碳出行扩展（可安装）',
      version: '1.5.2',
      description: '通过人工审核的仓库扩展包，点击安装可直接部署生效。',
      category: 'travel',
      tools: ['travel_planning'],
      permissions: [],
      source: 'local:skills/low-carbon-travel',
      gate: 'approved',
      execution_mode: 'executable',
      installed: false,
      enabled: false,
      effective_active: false,
      context_eligible: false,
      tool_callable: false,
      admission_status: 'approved',
      error_reason: [],
      action_target: { type: 'extension', scope: 'local', name: 'low-carbon-travel', mutable: true },
      installable: true,
      status: 'available'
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

const SAMPLE_SKILL_MD = `---
name: low-carbon-travel
version: 2.0.0
allowed-tools: travel_planning
---

# 低碳出行规划指南

按真实路径与碳排因子生成可执行方案，禁止虚构数据。

| 方式 | 碳排系数 | 适用场景 |
| --- | --- | --- |
| 地铁/公交 | 低 | 城市通勤 |
| 骑行/步行 | 零排放 | 5km 以内 |

\`\`\`json
{"tool": "travel_planning", "mode": "transit"}
\`\`\`

使用 \`travel_planning\` 工具核验每一段路线。
`;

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
    else if (p === '/api/skills/files') {
      const eid = url.searchParams.get('entry_id') || '';
      const isExt = eid === 'skill-222222222222222222222222';
      json = {
        available: true,
        origin_id: isExt ? 'ext-152' : 'builtin-200',
        version: isExt ? '1.5.2' : '2.0.0',
        origins: [],
        files: [
          { path: 'SKILL.md', size: SAMPLE_SKILL_MD.length, sha256: 'abc123def456', previewable: true },
          { path: 'references/carbon-factors.md', size: 128, sha256: 'ref123', previewable: true },
          { path: isExt ? 'scripts/helper.py' : 'impl/builtin.py', size: 96, sha256: 'py123', previewable: true }
        ]
      };
    } else if (p === '/api/skills/file') {
      const fpath = url.searchParams.get('path') || 'SKILL.md';
      const content = fpath === 'SKILL.md' ? SAMPLE_SKILL_MD : (`# ${fpath}\n\n\`\`\`python\ndef verify():\n    return True\n\`\`\`\n`);
      json = { path: fpath, size: content.length, sha256: 'abc123def456', content };
    } else if (p === '/api/packs/detail') {
      const pid = url.searchParams.get('pack_id') || 'low-carbon-travel-pack';
      const found = catalog.packs.find(x => x.pack_id === pid) || catalog.packs[0];
      json = { pack: found, four_tabs: found.four_tabs };
    } else if (p === '/api/packs/file') {
      const pid = url.searchParams.get('pack_id') || 'low-carbon-travel-pack';
      const rel = url.searchParams.get('path') || '';
      const full = path.join(root, 'packs', pid, rel);
      const content = fs.existsSync(full) ? fs.readFileSync(full, 'utf8') : '# 阶段规范\n\n未找到文件。';
      json = { pack_id: pid, path: rel, content, read_only: true };
    } else if (p === '/api/skills/toggle') {
      json = {
        name: 'low-carbon-travel',
        enabled: false,
        effective_active: false,
        admission_status: 'admission_rejected',
        error_reason: ['checksum_mismatch'],
        applied: { status: 'admission_rejected', reason: 'checksum_mismatch', errors: ['checksum_mismatch'] }
      };
    } else if (p === '/api/skills/install') {
      const body = JSON.parse(request.postData() || '{}');
      if (body.source === 'local:skills/low-carbon-travel') {
        json = {
          skill: {
            name: 'low-carbon-travel',
            version: '1.5.2',
            enabled: true,
            effective_active: true,
            admission_status: 'approved',
            applied: { status: 'ok' }
          }
        };
      } else {
        json = {};
      }
    } else if (p === '/api/skills/rollback') {
      json = { name: 'low-carbon-travel', status: 'rolled_back', enabled: false, effective_active: false, admission_status: 'rolled_back', error_reason: [] };
    } else if (p === '/api/health') json = { status: 'healthy' };
    else if (p === '/api/models' || p === '/api/models/available') json = { models: [] };
    else if (p === '/api/runs') { status = 403; json = { error: { message: '离线拦截' } }; }
    return route.fulfill({ status, json });
  });
  const page = await context.newPage();
  page.setDefaultTimeout(6000);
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

async function assertNoNativeGrayButtons(page, scopeSelector) {
  const bad = await page.evaluate((sel) => {
    const rootEl = document.querySelector(sel);
    if (!rootEl) return [];
    return Array.from(rootEl.querySelectorAll('button'))
      .filter(el => el.offsetParent !== null)
      .map(el => {
        const cs = getComputedStyle(el);
        return {
          text: el.textContent.trim().slice(0, 20),
          bg: cs.backgroundColor,
          borderStyle: cs.borderTopStyle,
          radius: cs.borderTopLeftRadius
        };
      })
      .filter(b => b.bg === 'rgb(239, 239, 239)' || b.borderStyle === 'outset');
  }, scopeSelector);
  assert.deepEqual(bad, [], `Found native browser gray/outset buttons in ${scopeSelector}: ${JSON.stringify(bad)}`);
}

async function previewTest(browser, width, height) {
  const { context, page, requests, errors } = await fixture(browser, width, height);
  try {
    const input = page.locator('#message-input');
    await input.evaluate(el => { el.value = '合成草稿要保留'; });
    const trigger = page.locator('[data-name="household-energy-pack"] [data-action="try-pack"]');
    const activate = button => width <= 390 ? button.tap() : button.click();

    if (width === 1280) await page.screenshot({ path: path.join(shotDir, 'market-list-1280.png') });
    if (width === 360) await page.screenshot({ path: path.join(shotDir, 'market-mobile-360.png') });

    // 1. Visual anti-regression baseline: NO native gray buttons, cards styled, zero horizontal overflow
    await assertNoNativeGrayButtons(page, '#skills-tab');
    const layout = await page.evaluate(() => {
      const docOverflow = document.documentElement.scrollWidth - document.documentElement.clientWidth;
      const tab = document.getElementById('skills-tab');
      const tabOverflow = tab.scrollWidth - tab.clientWidth;
      const primaryBtn = document.querySelector('#skill-grid .pack-try-btn');
      const primaryBg = primaryBtn ? getComputedStyle(primaryBtn).backgroundColor : '';
      const card = document.querySelector('#skill-grid .skill-card');
      const cardRadius = card ? parseFloat(getComputedStyle(card).borderTopLeftRadius) : 0;
      const btns = Array.from(document.querySelectorAll('#skill-views button, #skill-grid .skill-actions button'))
        .filter(el => el.offsetParent !== null)
        .map(el => ({ text: el.textContent.trim(), h: el.getBoundingClientRect().height }));
      return { docOverflow, tabOverflow, primaryBg, cardRadius, btns };
    });
    assert(layout.docOverflow <= 1 && layout.tabOverflow <= 1, `Horizontal overflow at ${width}x${height}: ${JSON.stringify(layout)}`);
    assert.equal(layout.primaryBg, 'rgb(15, 105, 80)', 'Primary CTA button must use brand solid fill');
    assert(layout.cardRadius >= 10, 'Cards must have rounded corners');
    if (width <= 390) {
      const tooSmall = layout.btns.filter(b => b.h < 43.5);
      assert.deepEqual(tooSmall, [], `Mobile touch targets < 44px at ${width}x${height}: ${JSON.stringify(tooSmall)}`);
    }

    // 2. P0 Install Flow: clicking Install on approved low-carbon-travel v1.5.2 succeeds cleanly
    await page.evaluate(() => { window.__marketToasts = []; });
    const installableCard = page.locator('.skill-card[data-name="low-carbon-travel-local"]');
    await activate(installableCard.locator('button[data-action="install"]'));
    await page.waitForFunction(() => window.__marketToasts.some(t => t.kind === 'success' && t.msg.includes('已安装')));

    // 3. Skill Detail IDE Directory Tree, Markdown Preview, Copy Button & Version/Source Switcher
    const builtinCard = page.locator('.skill-card[data-scope="builtin"][data-name="low_carbon_travel"]');
    await activate(builtinCard.locator('button[data-action="detail"]'));
    await page.waitForSelector('#skill-detail-overlay .sm-detail-tabs');
    await assertNoNativeGrayButtons(page, '#skill-detail-overlay');

    // Switch to Files tab
    await activate(page.locator('#skill-detail-overlay [data-detail-tab="files"]'));
    await page.waitForSelector('#skill-detail-overlay .ide-tree-file[data-file-path="SKILL.md"]');
    await page.waitForSelector('#skill-detail-overlay .md-rendered pre > code');
    if (width === 1280) await page.screenshot({ path: path.join(shotDir, 'skill-detail-tree-1280.png') });

    // Folder arrow toggles aria-expanded & subtree visibility
    const refFolder = page.locator('#skill-detail-overlay .ide-tree-folder-btn[data-folder-path="references"]');
    assert.equal(await refFolder.getAttribute('aria-expanded'), 'true');
    await activate(refFolder);
    assert.equal(await refFolder.getAttribute('aria-expanded'), 'false');
    await activate(refFolder);
    assert.equal(await refFolder.getAttribute('aria-expanded'), 'true');

    // Markdown pre > code monospace & dark background + Copy button feedback
    const codeStyle = await page.evaluate(() => {
      const pre = document.querySelector('#skill-detail-overlay .md-rendered pre');
      const code = pre ? pre.querySelector('code') : null;
      return {
        font: code ? getComputedStyle(code).fontFamily : '',
        bg: pre ? getComputedStyle(pre).backgroundColor : ''
      };
    });
    assert(/mono|consolas|menlo/i.test(codeStyle.font), `Expected monospace code font, got: ${codeStyle.font}`);
    assert.notEqual(codeStyle.bg, 'rgba(0, 0, 0, 0)');
    const copyBtn = page.locator('#skill-detail-overlay [data-action="copy-file"]');
    await activate(copyBtn);
    await page.waitForFunction(() => document.querySelector('#skill-detail-overlay [data-action="copy-file"]')?.textContent.includes('已复制'));

    // Version / Source switcher refreshes badges & files synchronously (内置 v2.0.0 -> 扩展 v1.5.2)
    const verSwitcher = page.locator('#skill-detail-overlay [data-role="version-switcher"]');
    assert.equal(await verSwitcher.count(), 1, 'Same-name skill must show version/source switcher');
    const extVerBtn = verSwitcher.locator('button', { hasText: '扩展 v1.5.2' }).first();
    await activate(extVerBtn);
    await page.waitForFunction(() => document.querySelector('#skill-detail-overlay [data-role="detail-version-badge"]')?.textContent.includes('v1.5.2'));
    assert((await page.locator('#skill-detail-overlay [data-role="detail-scope-badge"]').innerText()).includes('扩展'));
    await page.keyboard.press('Escape');

    // 4. Pack 4-Tab Detail (Workflow JSON, Global Requirements, Stage Specs, Mounted Skills)
    await activate(page.locator('[data-name="low-carbon-travel-pack"] [data-action="detail"]'));
    await page.waitForSelector('#skill-detail-overlay [data-pack-tab="workflow"]');
    await assertNoNativeGrayButtons(page, '#skill-detail-overlay');

    // Tab 1: Workflow JSON (desktop expanded, 360px mobile collapsed by default)
    const jsonPre = page.locator('#skill-detail-overlay .pack-json-pre');
    if (width <= 560) {
      assert.equal(await jsonPre.isHidden(), true, 'JSON must be collapsed by default on mobile');
      await activate(page.locator('#skill-detail-overlay [data-action="toggle-json"]'));
      assert.equal(await jsonPre.isHidden(), false, 'JSON expands on mobile toggle');
      if (width === 360) await page.screenshot({ path: path.join(shotDir, 'pack-mobile-360.png') });
    } else {
      assert.equal(await jsonPre.isHidden(), false, 'JSON must be expanded by default on desktop');
      await activate(page.locator('#skill-detail-overlay .pack-step-card[data-step-num="2"]'));
      assert.equal(await page.locator('#skill-detail-overlay .pack-step-card[data-step-num="2"].is-selected').count(), 1);
      if (width === 1280) await page.screenshot({ path: path.join(shotDir, 'pack-workflow-1280.png') });
    }

    // Tab 2: Global Requirements
    await activate(page.locator('#skill-detail-overlay [data-pack-tab="global"]'));
    await page.waitForSelector('#skill-detail-overlay [data-role="global-inject-chip"]');
    assert((await page.locator('#skill-detail-overlay [data-role="global-inject-chip"]').innerText()).includes('全量注入上下文'));
    if (width === 1280) await page.screenshot({ path: path.join(shotDir, 'pack-global-1280.png') });
    const platToggle = page.locator('#skill-detail-overlay [data-action="toggle-platform-req"]');
    assert.equal(await platToggle.getAttribute('aria-expanded'), 'true');
    await activate(platToggle);
    assert.equal(await platToggle.getAttribute('aria-expanded'), 'false');

    // Tab 3: Stage Specs
    await activate(page.locator('#skill-detail-overlay [data-pack-tab="stages"]'));
    await page.waitForSelector('#skill-detail-overlay [data-role="stage-inject-chip"]');
    assert((await page.locator('#skill-detail-overlay [data-role="stage-inject-chip"]').innerText()).includes('仅目录注入上下文'));
    await page.waitForSelector('#skill-detail-overlay [data-role="stage-preview"] .md-rendered');
    if (width === 1280) await page.screenshot({ path: path.join(shotDir, 'pack-stage-specs-1280.png') });

    // Tab 4: Mounted Skills (3-col grid on desktop, zero overflow on mobile)
    await activate(page.locator('#skill-detail-overlay [data-pack-tab="skills"]'));
    await page.waitForSelector('#skill-detail-overlay .pack-mounted-card');
    if (width === 1280) {
      await page.screenshot({ path: path.join(shotDir, 'pack-skills-1280.png') });
      const cols = await page.evaluate(() => {
        const g = document.querySelector('#skill-detail-overlay .pack-skills-grid');
        return getComputedStyle(g).gridTemplateColumns.split(' ').length;
      });
      assert.equal(cols, 3, 'Pack mounted skills grid must be 3 columns on 1280px desktop');
    }
    const packOverflow = await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth + 1);
    assert.equal(packOverflow, false, `No horizontal overflow inside Pack detail at ${width}x${height}`);
    await page.keyboard.press('Escape');

    // 5. Trial sandbox isolation & draft preservation
    const since = requests.length;
    await activate(trigger);
    await page.waitForTimeout(260);
    const writes = () => requests.slice(since).filter(([verb, p]) =>
      verb !== 'GET' && /^\/api\/(runs|chat|profile|memory|conversation|user|feedback)/.test(p));
    assert.deepEqual(writes(), [], '试用不能创建会话、提交示例、写入画像或记忆');
    const sample = page.locator('#skill-detail-overlay [data-role="sample"]');
    assert((await sample.textContent()).includes('空调'));
    assert.equal(await input.inputValue(), '合成草稿要保留');
    await page.keyboard.press('Escape');

    // 6. Same-name coexistence + Views + HTTP 200 admission_rejected + Readonly vs Executable permissions
    const extCard = page.locator('.skill-card[data-scope="installed"][data-name="low-carbon-travel"]');
    assert.equal(await builtinCard.count(), 1);
    assert.equal(await extCard.count(), 1);
    await activate(page.locator('#skill-views button[data-view="packs"]'));
    assert.equal(await page.locator('#skill-grid .domain-pack-card').count(), 2);
    await activate(page.locator('#skill-views button[data-view="mine"]'));
    assert.equal(await page.locator('#skill-grid .domain-pack-card').count(), 0);

    await page.evaluate(() => { window.__marketToasts = []; });
    await activate(extCard.locator('button[data-action="toggle"]'));
    await page.waitForSelector('.skill-card-faulty .skill-error-banner');
    const toggleToasts = await page.evaluate(() => window.__marketToasts);
    assert(!toggleToasts.some(t => t.kind === 'success'));
    assert(toggleToasts.some(t => t.kind === 'error' && t.msg.includes('checksum_mismatch')));
    await activate(page.locator('.skill-card-faulty[data-name="low-carbon-travel"] button[data-action="rollback"]'));
    await page.waitForFunction(() => !document.querySelector('.skill-card-faulty[data-name="low-carbon-travel"]'));

    await activate(page.locator('#skill-views button[data-view="discover"]'));
    await activate(page.locator('.skill-card[data-name="doc_guide_skill"] button[data-action="detail"]'));
    await page.waitForSelector('#skill-detail-overlay [data-role="readonly-notice"]');
    assert.equal(await page.locator('#skill-detail-overlay [data-role="perm-checklist"]').count(), 0);
    await page.keyboard.press('Escape');

    const permCard = page.locator('.skill-card[data-name="perm_exec_skill"]');
    await activate(permCard.locator('button[data-action="detail"]'));
    await page.waitForSelector('#skill-detail-overlay [data-role="perm-checklist"]');
    await page.locator('#skill-detail-overlay input[data-perm="network:outbound"]').uncheck();
    await page.waitForSelector('#skill-detail-overlay [data-role="restricted-notice"]:not([hidden])');
    await page.evaluate(() => { window.__marketToasts = []; });
    await activate(page.locator('#skill-detail-overlay button[data-role="install"]'));
    await page.waitForFunction(() => window.__marketToasts.some(t => t.kind === 'error'));
    assert((await permCard.innerText()).includes('受限态'));

    assert.deepEqual(errors, []);
    console.log('PASS market v2 + IDE tree + Pack 4-Tab', width, height);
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
