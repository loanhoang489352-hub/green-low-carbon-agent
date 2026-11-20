const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { chromium } = require('playwright');
const root = path.resolve(__dirname, '..');
function deferred() {
  let resolve;
  const promise = new Promise(done => { resolve = done; });
  return {promise, resolve};
}
(async () => {
  const browser = await chromium.launch({channel:'msedge', headless:true});
  const context = await browser.newContext({viewport:{width:1200,height:900}});
  const page = await context.newPage();
  const errors = [], saved = [], otherSaved = [], plans = [];
  page.on('pageerror', error => errors.push(error.message));
  await context.addInitScript(() => {
    localStorage.setItem('green_agent_session_id', 'notes-test-token');
    localStorage.setItem('green_agent_account_id', 'notes-test-account');
    localStorage.setItem('green_agent_user_id', 'notes-test-user');
  });
  await page.route('**/*', async route => {
    const request = route.request(), url = new URL(request.url());
    if (url.origin !== 'https://notes.test') return route.abort();
    if (!url.pathname.startsWith('/api/')) {
      const file = path.join(root, 'web', url.pathname === '/' ? 'index.html' : path.basename(url.pathname));
      return fs.existsSync(file) ? route.fulfill({path:file}) : route.fulfill({status:404,body:''});
    }
    let result = {};
    if (url.pathname === '/api/auth/check') result={valid:true,username:'笔记测试',user_id:'notes-test-user'};
    if (url.pathname === '/api/notes' || url.pathname === '/api/notes/delete') {
      const token = request.headers().authorization;
      assert(['Bearer notes-test-token', 'Bearer notes-other-token'].includes(token));
      const records = token === 'Bearer notes-test-token' ? saved : otherSaved;
      if (request.method() === 'POST') {
        const data = request.postDataJSON(), kind = url.pathname.endsWith('/delete') ? 'delete' : 'save';
        const planIndex = plans.findIndex(item => item.kind === kind);
        const plan = planIndex < 0 ? null : plans.splice(planIndex, 1)[0];
        if (plan) {
          plan.started.resolve();
          await plan.release.promise;
          if (plan.failure) return route.fulfill({status:409,contentType:'application/json',body:JSON.stringify({ok:false,error:{code:'CONFLICT',message:'笔记已达上限，请先删除不需要的笔记',status:409}})});
        }
        if (kind === 'delete') {
          const index = records.findIndex(note => note.id === data.id);
          if (index >= 0) records.splice(index, 1);
          result = {ok:true,deleted:index >= 0};
        } else {
          const note = {...data,id:'a'.repeat(30)+String(records.length).padStart(2,'0'),created_at:new Date().toISOString()};
          records.push(note); result={ok:true,created:true,note};
        }
      } else result={ok:true,notes:records,total:records.length};
    }
    return route.fulfill({contentType:'application/json',body:JSON.stringify(result)});
  });
  function hold(failure=false, kind='save') {
    const plan={started:deferred(),release:deferred(),failure,kind}; plans.push(plan); return plan;
  }
  try {
    await page.goto('https://notes.test/');
    await page.getByText('笔记测试',{exact:true}).waitFor();
    await page.locator('#notes-open-btn').click();
    await page.getByRole('button',{name:'＋ 新建笔记'}).click();
    await page.locator('#note-content').fill('第一条摘录');
    const first=hold();
    await page.locator('.notes-save').click(); await first.started.promise;
    assert(await page.locator('.notes-save').isDisabled());
    await page.getByRole('button',{name:'＋ 新建笔记'}).click();
    await page.locator('#note-content').fill('第二条尚未保存的草稿');
    assert(await page.locator('.notes-save').isEnabled(), 'new draft can be saved while old save is in flight');
    first.release.resolve();
    await page.getByText('第一条摘录',{exact:true}).first().waitFor();
    assert.equal(await page.locator('#note-content').inputValue(),'第二条尚未保存的草稿');
    assert(await page.locator('#notes-editor').isVisible());
    console.log('PASS: older save completion preserves a newer draft');

    const failure=hold(true);
    await page.locator('.notes-save').click(); await failure.started.promise;
    failure.release.resolve();
    await page.locator('#notes-status').getByText('笔记已达上限，请先删除不需要的笔记',{exact:true}).waitFor();
    assert.equal(await page.locator('#note-content').inputValue(),'第二条尚未保存的草稿');
    assert(await page.locator('.notes-save').isEnabled());
    console.log('PASS: nested API error is readable and failed draft stays editable');

    const edited=hold();
    await page.locator('.notes-save').click(); await edited.started.promise;
    await page.locator('#note-content').fill('保存期间补充的新内容');
    edited.release.resolve();
    await page.locator('.note-item').nth(1).waitFor();
    assert.equal(await page.locator('#note-content').inputValue(),'保存期间补充的新内容');
    assert(await page.locator('#notes-editor').isVisible());
    await page.waitForFunction(()=>!document.querySelector('.notes-save').disabled);
    await page.locator('.notes-save').click();
    await page.locator('.note-item').nth(2).waitFor();
    assert.equal(saved[1].content,'第二条尚未保存的草稿');
    assert.equal(saved[2].content,'保存期间补充的新内容');
    assert(await page.locator('#notes-editor').isHidden());
    console.log('PASS: edits made during save are retained and can be saved next');

    await page.getByRole('button',{name:'＋ 新建笔记'}).click();
    await page.locator('#note-content').fill('关闭前的保存内容');
    const closed=hold();
    await page.locator('.notes-save').click(); await closed.started.promise;
    await page.getByRole('button',{name:'关闭笔记'}).click();
    await page.evaluate(()=>openChatNotes({content:'重新打开的另一段摘录',source_type:'selection'}));
    closed.release.resolve();
    await page.getByText('关闭前的保存内容',{exact:true}).first().waitFor();
    assert.equal(await page.locator('#note-content').inputValue(),'重新打开的另一段摘录');
    assert(await page.locator('#notes-editor').isVisible());
    console.log('PASS: save finishing after close/reopen does not erase a new excerpt');

    // An old account's response must not affect another account's draft,
    // list, status, or success toast, even when the old server write succeeds.
    await page.evaluate(()=>{ window.noteToasts=[]; window.showFeedbackToast=(text)=>window.noteToasts.push(text); });
    const switched=hold();
    await page.locator('.notes-save').click(); await switched.started.promise;
    await page.evaluate(()=>{ clearChatNotes(); sessionId='notes-other-token'; openChatNotes({content:'另一个账号的新草稿',source_type:'manual'}); });
    await page.locator('#notes-status').getByText('还没有笔记，试试选中文字后保存。',{exact:true}).waitFor();
    const oldReply=page.waitForResponse(response=>response.url().endsWith('/api/notes') && response.request().method()==='POST' && response.request().headers().authorization==='Bearer notes-test-token');
    switched.release.resolve(); await (await oldReply).finished();
    await page.waitForTimeout(100);
    assert.equal(await page.locator('#note-content').inputValue(),'另一个账号的新草稿');
    assert.equal(await page.locator('.note-item').count(),0);
    assert.equal(await page.locator('#notes-status').textContent(),'还没有笔记，试试选中文字后保存。');
    assert.deepEqual(await page.evaluate(()=>window.noteToasts),[]);
    await page.locator('.notes-save').click();
    await page.getByText('另一个账号的新草稿',{exact:true}).first().waitFor();
    assert.equal(otherSaved[0].content,'另一个账号的新草稿');
    console.log('PASS: late save response stays isolated after account switch');

    await page.evaluate(()=>{ clearChatNotes(); sessionId='notes-test-token'; openChatNotes(); });
    await page.locator('.note-item').nth(saved.length-1).waitFor();
    const removed=hold(true,'delete');
    const remove=page.locator('.note-item').first().getByRole('button',{name:'删除',exact:true});
    await remove.click();
    await page.locator('.note-item').first().getByRole('button',{name:'确认删除',exact:true}).click();
    await removed.started.promise;
    await page.evaluate(()=>{ clearChatNotes(); sessionId='notes-other-token'; openChatNotes({content:'删除请求迟到时也要保留',source_type:'manual'}); });
    await page.locator('#notes-status').getByText('共 1 条笔记',{exact:true}).waitFor();
    const deleteReply=page.waitForResponse(response=>response.url().endsWith('/api/notes/delete'));
    removed.release.resolve(); await (await deleteReply).finished();
    await page.waitForTimeout(100);
    assert.equal(await page.locator('#notes-status').textContent(),'共 1 条笔记');
    assert.equal(await page.locator('#note-content').inputValue(),'删除请求迟到时也要保留');
    assert.equal(await page.locator('.note-item').count(),1);
    assert.equal(await page.locator('.note-item pre').textContent(),'另一个账号的新草稿');
    console.log('PASS: late delete failure cannot overwrite another account notes status');
    assert.deepEqual(errors,[]);
  } finally { plans.forEach(plan=>plan.release.resolve()); await context.close(); await browser.close(); }
})().catch(error => { console.error(error); process.exitCode=1; });
