// Actual local web assets; all API payloads below are synthetic, with no server,
// account, model, map or production access. Screenshots are illustrative only.
const fs=require('node:fs'),path=require('node:path'),crypto=require('node:crypto');
const {chromium}=require('C:/Users/25034/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright');
const root='D:/green-agent',out=path.join(__dirname,'showcase');fs.mkdirSync(out,{recursive:true});
const hash=p=>crypto.createHash('sha256').update(fs.readFileSync(p)).digest('hex');
const facts={family_size:{label:'家庭人数',value:3,status:'confirmed',source:'chat_explicit',observed_at:'2026-10-29T09:00:00+08:00'},monthly_electricity_kwh:{label:'月用电量',value:180,status:'estimated',source:'chat_explicit',observed_at:'2026-10-29T09:00:00+08:00',unit:'kWh'},appliances:{label:'正在使用的电器',value:['空调','冰箱','电热水器'],status:'confirmed',source:'chat_explicit'},priority:{label:'行动优先目标',value:'方便、少折腾',status:'confirmed',source:'user_edit'}};
const pages=[{page_id:'index',title:'我的画像总览',kind:'confirmed_projection'},{page_id:'domain.home_energy',title:'家庭能源',kind:'confirmed_projection'},{page_id:'domain.travel',title:'日常出行',kind:'confirmed_projection'},{page_id:'manual.notes',title:'我的补充',kind:'user_note'}];
(async()=>{let browser;try{
 browser=await chromium.launch({channel:'msedge',headless:true});const context=await browser.newContext({viewport:{width:1280,height:960},deviceScaleFactor:1.5});const page=await context.newPage();
 await context.addInitScript(()=>{localStorage.setItem('green_agent_session_id','paper-synthetic-token');localStorage.setItem('green_agent_account_id','paper-synthetic-account');localStorage.setItem('green_agent_user_id','paper-synthetic-user');});
 const api=[];await page.route('**/*',async route=>{const req=route.request(),u=new URL(req.url()),p=u.pathname;if(u.origin!=='https://thesis-demo.test')return route.abort();
 if(!p.startsWith('/api/')){const f=path.join(root,'web',p==='/'?'index.html':path.basename(p));return fs.existsSync(f)?route.fulfill({path:f}):route.fulfill({status:404,body:''});}
 api.push(p);let data={};
 if(p==='/api/auth/check')data={valid:true,username:'论文演示 · 合成账户',user_id:'paper-synthetic-user'};
 else if(p.startsWith('/api/profile/wiki/')){
  const body=req.method()==='POST'?req.postDataJSON():{};
  if(p.endsWith('/status'))data={ok:true,status:{enabled:true,page_count:4,last_success_at:'2026-10-29T09:00:00+08:00'},editable_fields:[],synthesis:[]};
  else if(p.endsWith('/pages'))data={ok:true,pages};
  else if(p.endsWith('/page'))data={ok:true,page:{...pages.find(x=>x.page_id===body.page_id),content:'# 家庭能源\n\n家庭人数为3人，月用电量约180千瓦时。优先选择方便、少折腾的措施。\n\n[[domain.travel|日常出行]]',links:body.page_id==='index'?['domain.home_energy','domain.travel']:[]}};
  else if(p.endsWith('/graph'))data={ok:true,graph:{nodes:[{node_id:'u',node_type:'user'},{node_id:'family',node_type:'household_fact',properties:{title:'家庭人数：3人',field:'family_size',value:3,status:'confirmed',source:'chat_explicit'}},{node_id:'electricity',node_type:'household_fact',properties:{title:'月用电量：约180kWh',field:'monthly_electricity_kwh',value:180,status:'estimated',source:'chat_explicit'}},{node_id:'interest_energy_saving',node_type:'interest',properties:{title:'家庭节能'}},{node_id:'goal',node_type:'goal',properties:{title:'优先方便、少折腾',status:'confirmed',source:'user_edit'}}],edges:[{source:'u',target:'family',relation_type:'has_fact'},{source:'u',target:'electricity',relation_type:'has_fact'},{source:'u',target:'interest_energy_saving',relation_type:'has_interest'},{source:'u',target:'goal',relation_type:'has_goal'}]}};
 }else if(p.startsWith('/api/profile/'))data={profile:{},domain_summary:{domains:{basic:{label:'基础与家庭',fields:{family_size:facts.family_size}},travel:{label:'日常出行',fields:{travel_mode:{label:'常用方式',value:'公交与步行',status:'confirmed',source:'chat_explicit'}}},home_energy:{label:'家庭能源',fields:facts}}}};
 else if(p.startsWith('/api/personalization/'))data={context:{profile_revision:'synthetic-demo',household_summary:{summary:'3人家庭，月用电约180kWh，优先方便的节能措施'}}};
 else if(p==='/api/chat/capabilities')data={transport:'sse'};
 else if(p==='/api/chat/stream-trace')return route.fulfill({contentType:'text/event-stream',body:'event: done\ndata: '+JSON.stringify({message:'可以先从不增加额外负担的使用习惯做起。\n\n### 建议先尝试\n1. **空调按需使用**：离开房间时关闭，避免无人运行。\n2. **减少不必要的待机**：先检查不常用设备，保留必须持续供电的电器。\n3. **每周记录一次用电**：把使用时长和舒适感一起记下来，再决定是否调整。\n\n你提供的月用电量为约数，下面的方案按估计条件理解；目前没有设备功率与使用时长，先不计算节省金额。\n\n> 本页为论文合成场景演示，回复由固定示例提供。',conversation_id:'paper-demo-conv',personalization:{profile_commit:{status:'saved',updated_fields:['family_size','monthly_electricity_kwh']}}})+'\n\n'});
 else if(p==='/api/conversations')data={conversations:[]};else if(p==='/api/health')data={status:'healthy'};else if(p==='/api/rag/stats')data={enabled:false};else if(p==='/api/map/config')data={interactive:false,code:'MAP_JS_DISABLED'};
 return route.fulfill({contentType:'application/json',body:JSON.stringify(data)});
 });
 await page.goto('https://thesis-demo.test/');await page.locator('#header-user-area .auth-username').waitFor();await page.screenshot({path:path.join(out,'showcase-welcome.png')});
 await page.locator('#message-input').fill('我们家3个人，月用电约180度，希望先做方便、少折腾的节能行动。');await page.locator('.send-btn').click();await page.getByText('建议先尝试',{exact:true}).waitFor();await page.waitForFunction(()=>!document.querySelector('.send-btn').disabled);await page.waitForTimeout(650);await page.screenshot({path:path.join(out,'showcase-chat.png')});
 await page.locator('.tab[data-tab=profile]').click();await page.evaluate(()=>loadProfile());await page.getByRole('tab',{name:'家庭能源',exact:true}).click();await page.screenshot({path:path.join(out,'showcase-profile.png')});
 await page.evaluate(()=>openProfileWiki());const panel=page.locator('.wiki-panel');await panel.locator('.profile-graph-view').waitFor();await panel.getByRole('button',{name:'画像图谱',exact:true}).click();await panel.locator('.graph-node-list button').filter({hasText:'月用电量'}).click();await page.waitForTimeout(350);await panel.locator('.wiki-content').evaluate(e=>e.scrollTop=0);await page.screenshot({path:path.join(out,'showcase-graph.png')});
 const sources=fs.readdirSync(path.join(root,'web')).filter(n=>/\.(js|css|html)$/.test(n)).map(n=>({path:'web/'+n,sha256:hash(path.join(root,'web',n))}));
 const images=fs.readdirSync(out).filter(n=>n.endsWith('.png')).map(n=>({file:n,sha256:hash(path.join(out,n))}));
 fs.writeFileSync(path.join(out,'showcase-provenance.json'),JSON.stringify({date:'2026-10-29',actual_frontend:true,synthetic_api:true,llm_calls:0,external_network_calls:0,script_sha256:hash(__filename),viewport:[1280,960],device_scale:1.5,api_paths:[...new Set(api)],images,frontend_sources:sources},null,2));console.log(JSON.stringify({screenshots:images.length,synthetic_only:true}));
 }finally{if(browser)await browser.close();}})().catch(e=>{console.error(e.stack);process.exit(1)});
