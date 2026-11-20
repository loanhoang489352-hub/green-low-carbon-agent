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
      else if(p.endsWith('/graph')) data={ok:true,graph:{nodes:[{node_id:'user-test',node_type:'user'},{node_id:'interest_low_carbon_travel',node_type:'interest'},{node_id:'fact-family',node_type:'household_fact',properties:{field:'family_size',value:3,status:'confirmed',source:'chat_explicit'}}],edges:[{source:'user-test',target:'interest_low_carbon_travel',relation_type:'has_interest'},{source:'user-test',target:'fact-family',relation_type:'has_fact'}]}};
      else if(p.endsWith('/pages'))data={ok:true,pages:pages(owner)};
      else if(p.endsWith('/page')) {
        if(hold&&body.page_id==='domain.travel') {await new Promise(resolve=>release=resolve);try{return await route.fulfill({contentType:'application/json',body:JSON.stringify({ok:true,page:{title:'A的迟到私密数据',content:'A-only-private-late-data',kind:'confirmed_projection',page_id:body.page_id}})});}catch(_){return;}}
        data={ok:true,page:{...pages(owner).find(x=>x.page_id===body.page_id),content:body.page_id==='manual.notes'?(owner==='A'?note:'B的补充'):`# ${owner}的资料\n\n账号内部编号：internal-secret-user\n修订号：${revision}\n\n[[users/internal-secret-user/domains/home_energy|家庭能源]]\n\n<img src=x onerror=alert(1)>`,content_hash:noteHash,links:body.page_id==='index'?['domain.home_energy']:[]}};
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
    if(p.startsWith('/api/personalization/'))data={context:{profile_revision:'synthetic-revision',household_summary:{summary:'合成家庭资料'}}};
    if(p.startsWith('/api/profile/')&&!p.startsWith('/api/profile/wiki/'))data={profile:{},domain_summary:{domains:{
      basic:{label:'基础与家庭',fields:{family:{label:'家庭构成',value:'5+',status:'unconfirmed'}}},
      travel:{label:'日常出行',fields:{}},
      home_energy:{label:'家庭能源',fields:Object.fromEntries(Array.from({length:22},(_,i)=>['field'+i,{label:i?'家电与用能习惯':'家庭人数',value:i?'很长的中文设备名称和日常习惯 '.repeat(4):6,status:'confirmed',source:'chat_explicit',observed_at:'2026-10-29T12:00:00'}]))}
    }}};
    return route.fulfill({contentType:'application/json',body:JSON.stringify(data)});
  });
  try {
    await page.goto('https://green.test/');
    await page.getByText('合成测试A',{exact:true}).waitFor();
    await page.evaluate(()=>openProfileWiki());
    const panel=page.locator('.wiki-panel');
    await panel.locator('.profile-graph-view').waitFor();
    assert.equal(await panel.locator('svg').count(),1);
    assert(!/internal-secret-user|修订号|\[\[/.test(await panel.locator('.wiki-content').innerText()));
    await panel.locator('.graph-node-list button').filter({hasText:'家庭能源'}).click();
    await panel.getByRole('button',{name:'打开这份资料',exact:true}).click();
    await panel.getByRole('heading',{name:'家庭能源',exact:true}).waitFor();
    assert.equal(await panel.locator('.wiki-inline-link').count(),1);
    assert.equal(await panel.locator('.wiki-content img').count(),0);
    assert(!/internal-secret-user|修订号|\[\[/.test(await panel.locator('.wiki-content').innerText()));
    await panel.getByRole('button',{name:'画像图谱',exact:true}).click();
    await panel.locator('.graph-node-list button').filter({hasText:'家庭人数'}).click();
    assert.match(await panel.locator('.graph-detail').innerText(),/已确认/);
    assert.match(await panel.locator('.graph-detail').innerText(),/对话中明确提供/);
    await panel.getByRole('button',{name:'关闭',exact:true}).click();
    await page.locator('.tab[data-tab=profile]').click(); await page.evaluate(()=>loadProfile());
    await page.locator('#profile-domain-overview').waitFor();
    assert.equal(await page.locator('#profile-domain-overview [role=tabpanel]:visible').count(),1);
    await page.getByRole('tab',{name:'基础与家庭',exact:true}).click();
    assert.match(await page.locator('#profile-domain-overview [role=tabpanel]:visible').innerText(),/5\+/);
    await page.getByRole('tab',{name:'家庭能源',exact:true}).click();
    const out=path.join(root,'tests/.artifacts/deep-experience-20261029');fs.mkdirSync(out,{recursive:true});
    for(const [width,height] of [[320,740],[390,844],[768,900],[1280,980],[1440,980]]) {
      await page.setViewportSize({width,height});
      assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),'profile reflows '+width);
      const label=page.locator('#profile-domain-overview [role=tabpanel]:visible .profile-fact-label').first();
      const box=await label.boundingBox();assert(box.width>=90,'labels keep stable width');
      await page.screenshot({path:path.join(out,'profile-'+width+'.png'),fullPage:false});
      await page.evaluate(()=>openProfileWiki());await panel.locator('.profile-graph-view').waitFor();
      assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),'wiki no document overflow '+width);
      const rect=await panel.boundingBox();assert(rect.width<=width,'dialog fits '+width);
      await page.screenshot({path:path.join(out,'wiki-'+width+'.png')});
      await panel.getByRole('button',{name:'关闭',exact:true}).click();
    }
    assert.deepEqual(errors,[]);console.log('PASS: domain tabs, long facts, readable Wiki links, clickable graph/detail, source/status, 5 viewport sizes and screenshots');
  } finally {await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});


