/**
 * Headless Edge browser E2E & visual verification for Wave 1 (2026-12-19):
 *   1. M2=A Cold-open clean session + lightweight #cold-resume-banner (1-click resume last conversation)
 *   2. Sticky #task-stack-bar showing active + suspended tasks, 1-click [继续] (task_resume) & [×] (task_dismiss)
 *   3. .ga-mem-pill & .ga-mem-drawer in .msg-slot-meta: shows memory count, ontology v2 hits, +1 新记住,
 *      inline [📌 置顶] & [🗑 遗忘] calling /api/memory/pin & /api/memory/forget
 *   4. Same-tab reload continuity via sessionStorage (restores conversationId automatically, zero session severing)
 *   5. Desktop (1280x860) & Mobile (390x844): 0 console/page errors, 0 horizontal overflow, real screenshots
 */
const http = require('http');
const fs = require('fs');
const path = require('path');
const { chromium } = require('playwright');

const ROOT = path.resolve(__dirname, '..');
const WEB_DIR = path.join(ROOT, 'web');
const OUT_DIR = path.join(ROOT, '.dev-run', 'memory-continuity-20261219');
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
  const memoryApiCalls = [];
  const planActionsSent = [];

  try {
    const ctx = await browser.newContext({ viewport: { width: 1280, height: 860 } });
    const page = await ctx.newPage();
    page.on('pageerror', (e) => errors.push('PAGEERROR: ' + e.message));
    page.on('console', (msg) => { if (msg.type() === 'error') errors.push('CONSOLE: ' + msg.text()); });

    await page.addInitScript(() => {
      try {
        localStorage.setItem('green_agent_account_id','test_account');
        localStorage.setItem('green_agent_session_id', 'sess_wave1_test');
        localStorage.setItem('green_agent_user_id', 'u_wave1_test');
      } catch (_) {}
    });

    const samplePersonalization = {
      task_stack: {
        active: {
          frame_id: 'f_travel',
          domain: 'travel',
          domain_label: '低碳出行',
          kind: 'route',
          status: 'active',
          goal_summary: '从北京南站到故宫低碳路线',
          resume_prompt: '继续低碳出行',
        },
        suspended: [
          {
            frame_id: 'f_energy',
            domain: 'energy',
            domain_label: '家庭节能',
            kind: 'energy_plan',
            status: 'suspended',
            goal_summary: '定制三口之家夏季节电方案',
            suspended_reason: 'domain_switch',
            resume_prompt: '继续家庭节能',
          },
        ],
        total_live: 2,
      },
      memory_recall: {
        tier0_active: true,
        tier0_version: 4,
        recalled_count: 2,
        items: [
          { memory_id: 'ep_abc12345', partition: 'episodic', content: '家里老人怕冷，空调不低于26度' },
          { memory_id: 'ep_def67890', partition: 'episodic', content: '通勤偏好地铁和骑行，预算5000元以内' },
        ],
        newly_captured: [
          { memory_id: 'ep_new99999', content: '已记住：每周三固定骑共享单车上班', kind: 'explicit' },
        ],
      },
      knowledge_telemetry: {
        rag_hits: 3,
        graph_hits: 2,
        graph_backend: 'neo4j_live',
        wiki_pages: 2,
      },
    };

    await page.route('**/*', async (route) => {
      const reqUrl = route.request().url();
      const u = new URL(reqUrl);
      const p = u.pathname;
      if (u.origin !== url) return route.fulfill({status:200,body:''});
      if (p === '/api/knowledge/stats' || p === '/api/stats') return route.fulfill({json:{rag_enabled:true,knowledge_base_files:2,total_documents:4,rag_stats:{vector_store_count:4,bm25_doc_count:4}}});
      if (p === '/api/chat/capabilities') return route.fulfill({json:{runs:true,transport:'polling'}});
      if (p === '/api/memory/overview') return route.fulfill({json:{ok:true,episodes:samplePersonalization.memory_recall.items.map(e=>({...e,domain:'travel'})),wiki_files:[{name:'MEMORY.md',preview:'测试笔记'}]}});
      if (p === '/api/memory/export-obsidian') return route.fulfill({json:{ok:true,zip_base64:'UEsFBgAAAAAAAAAAAAAAAAAAAAAAAA==' }});
      if (p === '/api/auth/check') {
        return route.fulfill({
          status: 200, contentType: 'application/json',
          body: JSON.stringify({ valid:true, user_id: 'u_wave1_test', username: 'wave1_user' }),
        });
      }
      if (p === '/api/conversations') {
        return route.fulfill({
          status: 200, contentType: 'application/json',
          body: JSON.stringify({
            ok: true,
            conversations: [{
              conversation_id: 'conv_prev_24h',
              preview: '帮我制定三口之家夏季节电方案',
              last_activity: new Date().toISOString(),
              message_count: 4,
            }],
          }),
        });
      }
      if (p === '/api/conversation/history') {
        return route.fulfill({
          status: 200, contentType: 'application/json',
          body: JSON.stringify({
            ok: true,
            conversation_id: 'conv_prev_24h',
            history: [
              { role: 'user', content: '请记住每周三固定骑共享单车上班，顺便帮我看下从北京南站到故宫怎么走' },
              {
                role: 'assistant',
                content: '已记住你每周三骑共享单车的习惯。为你暂存了刚才的家庭节能草案，以下是北京南站到故宫的低碳路线对比。',
                metadata: { intent: 'travel_planning', personalization: {...samplePersonalization, memory_recall:{recalled_count:2, tier0_active:true,tier0_version:4}} },
              },
            ],
          }),
        });
      }
      if (p === '/api/memory/pin' || p === '/api/memory/forget' || p === '/api/memory/correct') {
        const body = route.request().postDataJSON() || {};
        memoryApiCalls.push({ path: p, body });
        return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ ok: true, ...body }) });
      }
      if (p === '/api/runs' && route.request().method() === 'POST') {
        const body = route.request().postDataJSON() || {};
        if (body.plan_action) {assert(body.conversation_id==='conv_prev_24h' && !body.start_new,'must continue same chat');planActionsSent.push(body.plan_action);}
        return route.fulfill({
          status: 202, contentType: 'application/json',
          body: JSON.stringify({ stream_id: 'str_resume_1', status: 'queued', cursor: 0 }),
        });
      }
      if (p === '/api/runs/str_resume_1/events') {
        return route.fulfill({
          status: 200, contentType: 'application/json',
          body: JSON.stringify({
            status: 'done', cursor: 1,
            events: [{
              seq: 1, type: 'result',
              data: {
                conversation_id: 'conv_prev_24h',
                message: '已回到刚才暂存的【家庭节能】方案。',
                personalization: {
                  task_stack: { active: samplePersonalization.task_stack.suspended[0], suspended: [], total_live: 1 },
                  memory_recall: samplePersonalization.memory_recall,
                  knowledge_telemetry: samplePersonalization.knowledge_telemetry,
                },
              },
            }],
          }),
        });
      }
      if (p.startsWith('/api/')) {
        return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ ok: true }) });
      }
      return route.continue();
    });

    // 1. Cold open -> #cold-resume-banner appears cleanly
    page.setDefaultTimeout(6000);
    await page.goto(url, { waitUntil: 'networkidle' });
    await page.waitForSelector('#cold-resume-banner', { timeout: 6000 });
    await page.screenshot({ path: path.join(OUT_DIR, '01-cold-open-banner-desktop.png') });

    // Click "继续上次对话" -> restores conv_prev_24h with personalization, #task-stack-bar & .ga-mem-pill!
    await page.click('#cold-resume-banner .ga-ts-resume');
    await page.waitForSelector('#task-stack-bar:not([hidden])', { timeout: 6000 });
    await page.waitForSelector('.ga-mem-pill', { timeout: 6000 });

    const barText = await page.textContent('#task-stack-bar');
    assert(barText.includes('低碳出行') && barText.includes('家庭节能'), 'TaskStack bar missing active/suspended items: ' + barText);

    const pillText = await page.textContent('.ga-mem-pill');
    assert(pillText.includes('读取记忆 3') && pillText.includes('图谱关系'), 'Memory pill text wrong: ' + pillText);

    // 2. Open Memory Recall Provenance Drawer & test inline Pin + Forget
    await page.click('.ga-mem-pill');
    await page.waitForSelector('.ga-mem-drawer:not([hidden])', { timeout: 3000 });
    await page.screenshot({ path: path.join(OUT_DIR, '02-task-stack-and-memory-drawer-desktop.png') });

    await page.click('.ga-mem-drawer .ga-mem-hub-trigger');
    await page.waitForSelector('.ga-mem-hub .ga-mem-row');
    for(const width of [1440,1280,390,360]){
      await page.setViewportSize({width,height:844});
      await page.screenshot({path:path.join(OUT_DIR,'hub-'+width+'.png')});
      assert(await page.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth+1 && document.querySelector('.ga-mem-hub').scrollWidth<=document.querySelector('.ga-mem-hub').clientWidth+1),'Overflow '+width);
    }
    await page.setViewportSize({width:1280,height:860});
    const pinBtns = await page.locator('.ga-mem-hub .ga-mem-act:has-text("置顶")');
    assert((await pinBtns.count()) >= 1, 'Expected inline pin button');
    await pinBtns.first().click();
    await page.waitForTimeout(200);
    assert(memoryApiCalls.some((c) => c.path === '/api/memory/pin'), 'Pin API not called');

    const delBtns = await page.locator('.ga-mem-hub .ga-mem-del');
    await delBtns.last().click();
    await page.waitForTimeout(200);
    assert(memoryApiCalls.some((c) => c.path === '/api/memory/forget'), 'Forget API not called');

    page.once('dialog', dlg=>dlg.accept('新偏好'));
    await page.locator('.ga-mem-hub .ga-mem-act:has-text("纠正")').first().click();
    await page.waitForTimeout(200);
    assert(memoryApiCalls.some(c=>c.path==='/api/memory/correct' && c.body.content==='新偏好'), 'correct API');
    await page.getByRole('button',{name:'笔记',exact:true}).last().click();
    const saved = page.waitForEvent('download',{timeout:4000});
    await page.getByText('导出 Obsidian 笔记包').click();
    assert((await saved).suggestedFilename()==='GreenAgent-Memory.zip','vault download');
    await page.keyboard.press('Escape');
    // 3. Test 1-click Task Resume from #task-stack-bar
    await page.click('#task-stack-bar .ga-ts-resume');
    await page.waitForTimeout(500);
    assert(planActionsSent.some((a) => a.type === 'task_resume' && a.domain === 'energy'), 'task_resume action not sent');

    // 4. Test same-tab reload continuity via sessionStorage!
    const storedTabCid = await page.evaluate(() => sessionStorage.getItem('green_agent_tab_conversation_id'));
    assert(storedTabCid === 'conv_prev_24h', 'sessionStorage tab cid not persisted: ' + storedTabCid);
    await page.reload({ waitUntil: 'networkidle' });
    await page.waitForSelector('#task-stack-bar:not([hidden])', { timeout: 6000 });
    assert((await page.locator('#cold-resume-banner').count()) === 0, 'Cold banner should not appear when same-tab session auto-restores');

    // 5. Mobile 390px visual & zero horizontal overflow check
    await page.setViewportSize({ width: 390, height: 844 });
    await page.waitForTimeout(200);
    await page.click('.ga-mem-pill');
    await page.waitForSelector('.ga-mem-drawer:not([hidden])', { timeout: 3000 });
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    assert(overflow <= 2, 'Mobile horizontal overflow detected: ' + overflow + 'px');
    await page.screenshot({ path: path.join(OUT_DIR, '03-memory-continuity-mobile-390.png') });

    assert(errors.length === 0, 'Browser errors detected:\n' + errors.join('\n'));
    console.log('ALL WAVE 1 BROWSER ASSERTIONS PASSED (desktop + 390px mobile, 0 errors, 0 overflow)');
  } finally {
    await browser.close();
    server.close();
  }
})().catch((err) => {
  console.error(err);
  process.exit(1);
});
