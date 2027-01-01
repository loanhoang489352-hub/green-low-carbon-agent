const assert = require('node:assert/strict');
const http = require('node:http');
const fs = require('node:fs');
const path = require('node:path');
const { chromium } = require('playwright');

const root = path.resolve(__dirname, '..');
const server = http.createServer((req, res) => {
  const url = new URL(req.url, 'http://localhost');
  if (url.pathname === '/api/auth/check') return json({valid:true,user_id:'synthetic-user',username:'合成用户'});
  if (url.pathname === '/api/chat/capabilities') return json({transport:'sse',runs:false});
  if (url.pathname === '/api/models' || url.pathname === '/api/models/available') return json({models:[]});
  if (url.pathname.startsWith('/api/')) {
    if (url.pathname === '/api/chat/stream-trace') {
      res.writeHead(200, {'Content-Type':'text/event-stream','Cache-Control':'no-cache'});
      res.write('event: trace\ndata: '+JSON.stringify({id:1,step:'graph',label:'查询低碳知识图谱',status:'running',
        detail:{public_args:{terms:['公交'],limit:3}}})+'\n\n');
      setTimeout(() => res.write('event: delta\ndata: '+JSON.stringify({text:'第一段真实增量'})+'\n\n'), 250);
      setTimeout(() => res.end('event: done\ndata: '+JSON.stringify({message:'第一段真实增量',conversation_id:'synthetic-conversation',
        trace:[{id:1,step:'graph',label:'查询低碳知识图谱',status:'done',detail:{public_args:{terms:['公交'],limit:3}}}]})+'\n\n'), 2500);
      return;
    }
    return json({});
  }
  const name = url.pathname === '/' ? 'index.html' : path.basename(url.pathname);
  const file = name === 'travel-report.js' ? path.join(root,'skills','low-carbon-travel','assets','report.js')
    : path.join(root,'web',name);
  if (!fs.existsSync(file)) {res.writeHead(404);res.end();return;}
  res.writeHead(200, {'Content-Type':name.endsWith('.js')?'text/javascript':name.endsWith('.css')?'text/css':'text/html'});
  fs.createReadStream(file).pipe(res);
  function json(value) {res.writeHead(200,{'Content-Type':'application/json'});res.end(JSON.stringify(value));}
});

(async () => {
  await new Promise(resolve => server.listen(0,'127.0.0.1',resolve));
  const browser = await chromium.launch({channel:'msedge',headless:true});
  try {
    for (const width of [1280,390]) {
      const context = await browser.newContext({viewport:{width,height:820}});
      await context.addInitScript(() => {
        localStorage.setItem('green_agent_session_id','synthetic-token');
        localStorage.setItem('green_agent_account_id','synthetic-user');
        localStorage.setItem('green_agent_user_id','synthetic-user');
      });
      const page = await context.newPage();
      const errors=[];page.on('pageerror',e=>errors.push(e.message));
      await page.goto('http://127.0.0.1:'+server.address().port+'/');
      await page.locator('#message-input').fill('公交出行');
      await page.locator('.send-btn').click();
      await page.locator('.message.assistant.streaming').waitFor();
      assert.equal(await page.locator('#chat-container > .trace-panel.live').count(),0);
      await page.locator('.message.assistant.streaming .trace-panel.live').waitFor();
      await page.waitForFunction(() => document.querySelector('.message.assistant.streaming .stream-text')?.textContent.includes('第一段真实增量'));
      assert.equal(await page.locator('#chat-container .message.assistant.streaming').count(),1);
      const evidenceDir=path.join(root,'.dev-run','stream-one-bubble-20261212');
      fs.mkdirSync(evidenceDir,{recursive:true});
      await page.screenshot({path:path.join(evidenceDir,`live-${width}.png`)});
      await page.waitForFunction(() => !_isSending);
      assert.equal(await page.locator('#chat-container .message.assistant').count(),1);
      assert.equal(await page.locator('.message.assistant .trace-panel').count(),1);
      assert.equal(await page.locator('.message.assistant .trace-args').count(),1);
      assert.equal(await page.locator('.message.assistant .trace-panel > .trace-live-body .trace-st.done').count(),1);
      assert.equal(await page.locator('.message.assistant .trace-panel').getAttribute('open'), null);
      await page.locator('.message.assistant .trace-panel > summary').click();
      assert.notEqual(await page.locator('.message.assistant .trace-panel').getAttribute('open'), null);
      assert.equal(await page.locator('.message.assistant .trace-step').count(),1);
      await page.locator('.message.assistant .trace-step > summary').click();
      assert.notEqual(await page.locator('.message.assistant .trace-step').getAttribute('open'), null);
      assert.equal(await page.locator('.message.assistant .trace-step-body').textContent().then(x=>x.includes('公交')),true);
      assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), true);
      await page.screenshot({path:path.join(evidenceDir,`trace-open-${width}.png`)});
      assert.deepEqual(errors,[]);
      await context.close();
    }
    console.log('PASS: one assistant bubble holds status, live trace and delta at 1280/390px');
  } finally {await browser.close();await new Promise(resolve=>server.close(resolve));}
})().catch(error => {console.error(error);process.exitCode=1;server.close();});
