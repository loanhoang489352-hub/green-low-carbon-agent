const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {chromium} = require('playwright');
const root = path.resolve(__dirname,'..');

(async()=>{
  const browser = await chromium.launch({channel:'msedge',headless:true});
  const context = await browser.newContext({viewport:{width:1280,height:980}});
  const page = await context.newPage();
  const errors=[], writes=[];
  let noteHash='a'.repeat(64), note='A的人工补充，周末集中做节能任务。', conflict=false, hold=false, release;
  let proposals=[], family=3, revision='b'.repeat(64);
  page.on('pageerror',e=>errors.push(e.message));
  await context.addInitScript(()=>{
    localStorage.setItem('green_agent_session_id','token-A');
    localStorage.setItem('green_agent_user_id','owner-A');
    localStorage.setItem('green_agent_account_id','account-A');
  });
  function schema(){return [
    {field:'home_energy.family_size',label:'家庭人数',type:'number',validation_type:'integer',min:1,max:20,current_value:family},
    {name:'home_energy.priority',label:'行动优先目标',type:'string',validation_type:'enum',options:['easy','money','comfort'],current_value:'easy'},
    {name:'home_energy.uses_gas',label:'使用燃气',type:'boolean',current_value:false},
    {name:'home_energy.appliances',label:'正在使用的电器',type:'array',current_value:['冰箱','空调']}
  ];}
  function pages(owner){return [
    {page_id:'index',title:owner+'的画像总览',kind:'confirmed_projection',profile_revision:revision},
    {page_id:'domain.home_energy',title:'家庭能源',kind:'confirmed_projection',profile_revision:revision},
    {page_id:'domain.travel',title:'日常出行',kind:'confirmed_projection',profile_revision:revision},
    {page_id:'manual.notes',title:'我的补充',kind:'user_note'}
  ];}
  await page.route('**/*',async route=>{
    const req=route.request(),url=new URL(req.url()),p=url.pathname;
    if(url.origin!=='https://green.test')return route.abort();
    if(!p.startsWith('/api/')){const f=path.join(root,'web',p==='/'?'index.html':path.basename(p));return fs.existsSync(f)?route.fulfill({path:f}):route.fulfill({status:404,body:''});}
    const token=req.headers().authorization, owner=token==='Bearer token-B'?'B':'A';
    let data={};
    if(p==='/api/auth/check') data={valid:true,username:'合成测试A',user_id:'owner-A'};
    if(p.startsWith('/api/profile/wiki/')) {
      assert(['Bearer token-A','Bearer token-B'].includes(token),'wiki endpoints always authenticated');
      const body=req.method()==='POST'?req.postDataJSON():{};
      if(p.endsWith('/status')) data={ok:true,status:{enabled:true,page_count:4,last_success_at:'2026-10-15T10:30:00+08:00',profile_revision:revision},
        editable_fields:schema(),synthesis:[{domain:'home_energy',status:'running',profile_revision:revision},{domain:'travel',status:'unavailable',profile_revision:revision},{domain:'preferences',status:'invalid_output',profile_revision:revision}]};
      else if(p.endsWith('/pages'))data={ok:true,pages:pages(owner)};
      else if(p.endsWith('/page')) {
        if(hold&&body.page_id==='domain.travel') {await new Promise(resolve=>release=resolve);try{return await route.fulfill({contentType:'application/json',body:JSON.stringify({ok:true,page:{title:'A的迟到私密数据',content:'A-only-private-late-data',kind:'confirmed_projection',page_id:body.page_id}})});}catch(_){return;}}
        data={ok:true,page:{...pages(owner).find(x=>x.page_id===body.page_id),content:body.page_id==='manual.notes'?(owner==='A'?note:'B的补充'):`# ${owner}的资料\n\n家庭人数 ${family}。\n<img src=x onerror=alert(1)>`,content_hash:noteHash,links:body.page_id==='index'?['domain.home_energy']:[]}};
      } else if(p.endsWith('/search'))data={ok:true,results:[{page_id:'domain.home_energy',title:owner+'的家庭能源',excerpt:'只检索当前账号：'+body.query}]};
      else if(p.endsWith('/note')) {
        writes.push({owner,kind:'note',...body});
        if(conflict||body.base_hash!==noteHash){conflict=false;return route.fulfill({status:409,contentType:'application/json',body:JSON.stringify({message:'补充说明已被修改，请重新加载后保存'})});}
        note=body.content;noteHash='c'.repeat(64);data={ok:true,page:{content:note,content_hash:noteHash}};
      } else if(p.endsWith('/proposals/apply')) {
        writes.push({owner,kind:'apply',...body});proposals[0].status='applied';family=4;revision='d'.repeat(64);data={ok:true,status:'applied',warnings:[]};
      } else if(p.endsWith('/proposals/reject')) {proposals[0].status='rejected';data={ok:true};}
      else if(p.endsWith('/proposals')) {
        if(req.method()==='POST'){writes.push({owner,kind:'proposal',...body});proposals=[{id:'1'.repeat(32),status:'pending',changes:body.changes,before:{[Object.keys(body.changes)[0]]:family}}];data={ok:true,proposal:proposals[0]};}
        else data={ok:true,proposals:owner==='A'?proposals:[]};
      } else if(p.endsWith('/sync'))data={ok:true,scan:{issues:[]},status:{enabled:true}};
    }
    return route.fulfill({contentType:'application/json',body:JSON.stringify(data)});
  });
  try {
    await page.goto('https://green.test/');
    await page.getByText('合成测试A',{exact:true}).waitFor();
    await page.evaluate(()=>openProfileWiki());
    const panel=page.locator('.wiki-panel');
    await panel.getByRole('heading',{name:'A的画像总览',level:3}).waitFor();
    assert.match(await panel.locator('#wiki-status').innerText(),/2026-10-15 10:30:00/);
    await panel.locator('.wiki-sync-detail summary').click();
    assert.match(await panel.locator('.wiki-synthesis').innerText(),/正在生成/);
    assert.match(await panel.locator('.wiki-synthesis').innerText(),/模型暂不可用/);
    assert.match(await panel.locator('.wiki-synthesis').innerText(),/输出未通过核验/);
    assert.equal(await panel.locator('.wiki-content img').count(),0,'rendered Markdown escapes raw HTML');
    await panel.getByRole('textbox',{name:'搜索本人的画像Wiki'}).fill('花洒');
    await panel.getByRole('button',{name:'搜索',exact:true}).click();
    await panel.getByText('只检索当前账号：花洒').waitFor();
    await panel.getByRole('button',{name:'A的家庭能源',exact:true}).click();
    await panel.getByRole('heading',{name:'家庭能源'}).waitFor();
    console.log('PASS: real UI, nested status preserves outer schema/model states, view/search/escaped Markdown');

    await panel.getByRole('button',{name:'我的补充',exact:true}).first().click();
    const draft=panel.getByRole('textbox',{name:'Wiki补充说明'});
    await draft.fill('A的保存后补充');await panel.getByRole('button',{name:'保存补充',exact:true}).click();
    await panel.getByText('补充说明已保存，下一轮相关问答会召回它。').waitFor();
    assert.equal(writes.find(w=>w.kind==='note').base_hash,'a'.repeat(64));
    conflict=true;await draft.fill('发生冲突仍保留的草稿');await panel.getByRole('button',{name:'保存补充',exact:true}).click();
    await panel.getByRole('button',{name:'重新读取最新版本',exact:true}).waitFor();
    assert.equal(await draft.inputValue(),'发生冲突仍保留的草稿');
    assert.match(await panel.locator('#wiki-status').innerText(),/草稿已保留/);
    await panel.getByRole('button',{name:'重新读取最新版本',exact:true}).click();
    await page.waitForFunction(()=>document.querySelector('.wiki-content textarea')?.value==='A的保存后补充');
    console.log('PASS: note saves actual hash, 409 preserves draft and explicit reload');

    await panel.getByRole('button',{name:'更正画像字段',exact:true}).click();
    const fields=panel.getByRole('combobox',{name:'要更正的画像字段'});
    assert.equal(await fields.locator('option').count(),4,'outer editable_fields retained');
    await fields.selectOption('home_energy.priority');
    assert.equal(await panel.getByRole('combobox',{name:'画像新值'}).getAttribute('aria-label'),'画像新值');
    await panel.getByRole('combobox',{name:'画像新值'}).selectOption('money');
    assert.match(await panel.locator('[data-current]').innerText(),/easy/);
    await fields.selectOption('home_energy.uses_gas');
    assert.equal(await panel.getByRole('combobox',{name:'画像新值'}).inputValue(),'false');
    await fields.selectOption('home_energy.family_size');
    await panel.getByRole('spinbutton',{name:'画像新值'}).fill('4.5');
    await panel.getByRole('button',{name:'提交更正建议',exact:true}).click();
    assert.match(await panel.locator('#wiki-status').innerText(),/需要填写整数/);
    await panel.getByRole('spinbutton',{name:'画像新值'}).fill('4');
    await panel.getByRole('button',{name:'提交更正建议',exact:true}).click();
    await panel.getByRole('button',{name:'确认应用',exact:true}).waitFor();
    assert.match(await panel.locator('.wiki-proposal').innerText(),/家庭人数：3 → 4/);
    assert.equal(family,3,'proposal creation cannot apply actual facts');
    await panel.getByRole('button',{name:'确认应用',exact:true}).click();
    await panel.locator('.wiki-proposal').getByText('已应用',{exact:true}).waitFor();
    assert.equal(family,4);
    assert.equal(writes.find(w=>w.kind==='proposal').changes['home_energy.family_size'],4);
    console.log('PASS: enum/boolean selects, integer validation, old/new preview, explicit confirmation');

    const artifacts=path.join(root,'tests','.artifacts','profile-wiki');fs.mkdirSync(artifacts,{recursive:true});
    await page.screenshot({path:path.join(artifacts,'desktop.png')});
    await page.setViewportSize({width:390,height:844});
    assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));
    assert(await panel.evaluate(el=>el.getBoundingClientRect().width<=innerWidth));
    await panel.getByRole('button',{name:'更正画像字段',exact:true}).click();
    await fields.selectOption('home_energy.appliances');
    assert.equal(await panel.getByRole('textbox',{name:'画像新值'}).inputValue(),'冰箱、空调');
    await page.screenshot({path:path.join(artifacts,'mobile.png')});
    console.log('PASS: mobile form/list layout without page overflow');

    hold=true;
    await panel.locator('nav').getByRole('button',{name:'日常出行',exact:true}).click();
    await page.waitForTimeout(30);
    await page.evaluate(()=>{clearAuthSession();sessionId='token-B';userId='owner-B';});
    assert.equal(await panel.getAttribute('open'),null);
    assert.equal(await panel.locator('.wiki-content').innerText(),'');
    const opened=page.evaluate(()=>openProfileWiki());
    if(release)release();
    await opened;
    await panel.getByRole('heading',{name:'B的画像总览',level:3}).waitFor();
    assert.doesNotMatch(await panel.innerText(),/A-only-private-late-data|A的保存后补充|A的画像总览/);
    await panel.getByRole('button',{name:'待确认更正',exact:true}).click();
    await panel.getByText('目前没有待确认更正。').waitFor();
    await panel.getByRole('button',{name:'关闭',exact:true}).click();
    assert.equal(await panel.locator('.wiki-content').innerText(),'');
    assert.deepEqual(errors,[]);
    console.log('PASS: logout/account switch aborts delayed old responses, clears content/drafts and proposals');
  } finally {await context.close();await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
