// Production-code E2E: real isolated account, auth, model, map, choices and report.
// Run with NODE_PATH set to the installed Playwright package. No network mocks.
const assert = require('node:assert/strict');
const crypto = require('node:crypto');
const fs = require('node:fs');
const path = require('node:path');
const {spawnSync} = require('node:child_process');
const {request, chromium} = require('playwright');

const root = path.resolve(__dirname, '..');
const baseURL = process.env.TRAVEL_E2E_URL || 'http://127.0.0.1:8001';
const runId = crypto.randomBytes(4).toString('hex');
const username = 'e2e_travel_' + runId;
const password = crypto.randomBytes(24).toString('base64url');
const summary = {test:'real_account_travel_e2e', origin_reasked:false, rounds:[],
  auth:false, model_key:false, graph_hits:0, itinerary:false, arrival:false,
  hotel_selected:false, stops_confirmed:0, corrections:0, report:false, status:'running'};
let identity = null, api = null, browser = null;

function envValue(name) {
  const source = fs.readFileSync(path.join(root,'.env'),'utf8');
  const line = source.split(/\r?\n/).find(x => x.startsWith(name+'='));
  return line ? line.slice(name.length+1).trim().replace(/^["']|["']$/g,'') : '';
}
function futureDate() {
  const date = new Date(Date.now()+14*86400000);
  const parts=Object.fromEntries(new Intl.DateTimeFormat('en-US',
    {timeZone:'Asia/Shanghai',year:'numeric',month:'2-digit',day:'2-digit'})
    .formatToParts(date).map(p=>[p.type,p.value]));
  return `${parts.year}-${parts.month}-${parts.day}`;
}
async function post(endpoint, payload, token) {
  const response = await api.post(endpoint,{data:payload,timeout:120000,
    headers:token?{Authorization:'Bearer '+token}:{}});
  let body={}; try {body=await response.json();} catch (_) {}
  if (!response.ok()) {
    const code=body?.error?.code || body?.code || 'HTTP_'+response.status();
    throw new Error(endpoint+' '+response.status()+' '+code);
  }
  return body;
}
function pendingPlace(journey) {
  for (const day of journey.days || []) {
    const records = new Map((day.places||[]).map(p=>[p.place_index,p]));
    const names=day.requested_places||[];
    for (let i=1;i<=names.length;i++) {
      const point=records.get(i)||{};
      if (point.selection_status==='user_confirmed'||point.provenance==='user_constraint') continue;
      const unresolved=(day.unresolved_places||[]).find(p=>p.place_index===i)||{};
      const choices=[point,...(point.candidate_alternatives||[]),...(unresolved.candidate_alternatives||[])];
      const chosen=choices.find(p=>p.id && p.status==='verified');
      return {day:day.day,place_index:i,poi_id:chosen?.id||null};
    }
  }
  return null;
}
function record(response, phase) {
  const trace=Array.isArray(response.trace)?response.trace:[];
  const graph=trace.filter(x=>x.step==='graph');
  summary.graph_hits+=graph.reduce((n,x)=>n+Number(x.detail?.hits||0),0);
  const journey=response.tool_result?.itinerary;
  const intake=response.personalization?.travel_intake_queue||[];
  summary.rounds.push({phase,intake:[...intake],has_itinerary:!!journey,
    requested:journey?.coverage?.places_requested||0,
    places:journey?.coverage?.places_verified||0,
    legs:journey?.coverage?.legs_verified||0,
    arrival:journey?.arrival_plan?.status||null,
    missing_fields:(journey?.missing_fields||[]).length,
    trace_steps:trace.length});
  if (intake.includes('origin')) summary.origin_reasked=true;
  if (journey) {
    const decision=trace.find(x=>x.step==='react' && x.label==='决定本轮如何交付' && x.detail?.public_args?.decision);
    assert(decision, 'Missing domain loop decision');
    assert([1,2].includes(decision.detail.public_args.attempts));
    summary.rounds.at(-1).decision=decision.detail.public_args.decision;
    summary.itinerary=true;
    summary.arrival ||= journey.arrival_plan?.status==='verified';
  }
  return {intake,journey,actions:response.tool_result?.personalized_actions,answer:response.message};
}

function checkKnowledgeOrder(runtime) {
  const {steps,loop}=runtime;
  const names=steps.map(step=>step.action);
  const first=names.indexOf('knowledge.search'), decide=names.indexOf('loop.decide');
  const compose=names.indexOf('answer.compose');
  assert(first>=0 && first<decide && decide<compose,'expected search before evidence decision and answer');
  assert.equal(names.lastIndexOf('knowledge.search'),first);
  assert.equal(names.lastIndexOf('loop.decide'),decide);
  const {status,hits,verified_current}=loop.first_search;
  assert(status==='done' && status===loop.evidence['knowledge.search'] && hits>0,'missing initial evidence');
  assert.equal(hits,steps[first].count);
  assert(Number.isInteger(verified_current) && verified_current>=0 && verified_current<=hits);
  const branches=loop.branches.map(({action,decision})=>{
    assert(['knowledge.refine','graph.read','wiki.read','memory.recall'].includes(action));
    assert(['skip','execute'].includes(decision));
    const taken=names.indexOf(action);
    assert(decision==='execute' ? taken>decide && taken<compose : taken===-1,'branch and execution differ');
    return {action,decision};
  });
  if(names.includes('knowledge.refine')) {
    assert.equal(verified_current,0);
    assert.equal(names.indexOf('knowledge.refine'),names.lastIndexOf('knowledge.refine'));
    assert(branches.some(b=>b.action==='knowledge.refine' && b.decision==='execute'));
  }
  const reviews=loop.reviews;
  assert(Array.isArray(reviews) && reviews.length===names.filter(x=>x==='loop.review').length);
  if (loop.proposal_status==='accepted') {
    const optional=names.slice(decide+1,compose).filter(a=>
      ['knowledge.refine','graph.read','wiki.read','memory.recall'].includes(a));
    assert(optional.length<=2 && new Set(optional).size===optional.length);
  }
  const replans=loop.replans;
  assert(Array.isArray(replans) && replans.length===names.filter(n=>n==='loop.replan').length && replans.length<=1);
  for(const r of replans){
    assert(names.indexOf(r.previous)>decide && names.indexOf(r.previous)<names.indexOf('loop.replan'));
    assert(names.indexOf('loop.replan')<compose);
    if(!['fallback','stop'].includes(r.decision)) assert(names.indexOf(r.decision)>names.indexOf('loop.replan'));
  }
  return {first_search:{status,hits,verified_current},branches,reviews,
    replans:replans.map(({previous,outcome,decision})=>({previous,outcome,decision}))};
}

async function checkTripEvidence(frame,view,pair) {
  const {journey,answer,actions}=view;
  const {without_graph:before,with_graph:after,signals,matched_actions:matches}=pair;
  const count=actions.length;
  assert(count>=2 && count<=4 && before.length===count && after.length===count);
  const changed=after.filter((id,i)=>id!==before[i]).length;
  assert.equal(pair.positions_changed,changed);
  assert.equal(pair.changed,changed>0);
  assert.equal(pair.selection_changed,after.some(id=>!before.includes(id)));
  assert(Array.isArray(signals) && matches.every(m=>signals.includes(m.topic)));
  const list=frame.getByRole('heading',{name:'结合你的选择',exact:true}).locator('..').locator('li');
  assert.equal(await list.count(),count);
  let promoted=0;
  for(const [i,{action,basis}] of actions.entries()){
    const text=await list.nth(i).innerText();
    assert(text.includes(action) && text.includes(basis),'missing personalized action or basis in report');
    assert(answer.includes(action) && answer.includes(basis),'missing personalized action or basis in chat');
    const up=!before.includes(after[i]) || before.indexOf(after[i])>i;
    if(up) {
      assert(matches.some(m=>m.index===after[i]),'promoted reminder has no matched graph signal');
      promoted++;
    }
    assert.equal(basis.includes('图谱主题仅用于排序'),up);
  }
  summary.graph_pair={changed:pair.changed,selection_changed:pair.selection_changed,
    positions_changed:changed,signals:signals.length,matched_actions:matches.length,promoted,displayed:count};

  const rows=frame.getByRole('heading',{name:'按已选站点比较交通组合',exact:true})
    .locator('xpath=following-sibling::details');
  const expected=1+journey.days.reduce((n,d)=>n+Math.max(0,d.places.length-1),0);
  summary.carbon=[];
  assert.equal(journey.trip_footprints?.length,journey.strategies.length);
  summary.full_trip=[];
  for(const [i,trip] of journey.trip_footprints.entries()){
    assert.equal(trip.lodging.status,'scenario');
    assert.equal(trip.lodging.factor_version,'desnz-2025-hotel-v1');
    assert.equal(trip.carbon.required_legs,expected+2+2*(journey.days.length-1));
    assert(answer.includes(trip.description));
    const panel=frame.locator('.trip-footprints details').nth(i);
    assert((await panel.locator('summary').innerText()).includes(trip.description));
    await panel.locator('summary').click();
    assert((await panel.innerText()).includes(trip.steps[0]));
    if(trip.status==='scenario'){
      assert.equal(trip.carbon.covered_legs,trip.carbon.required_legs);
      assert(Math.abs(trip.low-trip.carbon.low-trip.lodging.per_person_kg)<0.0001);
    }else assert(trip.missing_fields.length && trip.total_kg==null);
    summary.full_trip.push({status:trip.status,covered:trip.carbon.covered_legs,required:trip.carbon.required_legs,
      hotel:trip.lodging.status,return_status:trip.carbon.legs.at(-1).status,gaps:trip.missing_fields.length});
  }
  summary.rail_coverage={scenarios:0,taxi_legs:0};
  for(const r of journey.arrival_plan.routes||[]){
    if(!r.includes_railway || r.carbon_status!=='estimated_scenario') continue;
    assert.equal(r.carbon_factor_version,'ccg2022-f1-r2');
    const calc=r.carbon_calculation;
    assert(calc?.method==='segment_sum' && calc.terms.length>0);
    const sum=calc.terms.reduce((n,x)=>n+x.distance_km*x.factor/x.divisor,0);
    assert(Math.abs(r.carbon_kg-sum)<0.000051);
    assert(Math.abs(calc.distance_residual_km)<=1);
    summary.rail_coverage.scenarios++;
    for(const t of calc.terms.filter(t=>t.mode==='taxi')){
      assert(t.distance_km>0 && t.factor===0.045 && t.divisor===1);
      assert(r.carbon_assumptions.some(a=>a.includes('柴油出租车')));
      summary.rail_coverage.taxi_legs++;
    }
  }
  for(const [i,plan] of journey.strategies.entries()){
    const {status,required_legs,covered_legs,legs,total_kg,reason}=plan.carbon;
    assert(['point','range','partial','incompatible','unavailable'].includes(status));
    assert.equal(required_legs,expected);
    assert.equal(legs.length,expected);
    assert.equal(plan.steps.length,expected);
    assert(Number.isInteger(covered_legs) && covered_legs>=0 && covered_legs<=expected);
    if(status==='point' || status==='range') assert.equal(covered_legs,expected);
    if(status==='partial') assert(covered_legs>0 && covered_legs<expected);
    if(status==='point') assert(Number.isFinite(total_kg) && total_kg>=0);
    else assert.equal(total_kg,null);
    assert(reason && plan.description.includes(reason) && answer.includes(plan.description),'missing carbon summary in chat');
    const row=rows.nth(i), title=row.locator('summary');
    assert((await title.innerText()).includes(plan.description),'missing carbon summary in report');
    if(await row.getAttribute('open')===null) await title.click();
    const lines=row.locator('.route-detail-content p');
    assert.equal(await lines.count(),expected);
    for(const [j,leg] of legs.entries()){
      const line=lines.nth(j);
      assert(await line.isVisible() && (await line.textContent())===plan.steps[j],'incomplete expanded segment');
      assert(plan.steps[j].includes(leg.name) && (leg.unit ? plan.steps[j].includes(leg.unit)
        : /碳量待核实|暂无合适交通/.test(plan.steps[j])),'missing segment carbon label');
    }
    const units=[...new Set(legs.map(l=>l.unit).filter(Boolean))];
    assert(units.every(unit=>['CO₂','CO₂e','直接运行'].includes(unit)));
    if (legs.some(leg=>leg.status==='partial')) assert(reason.includes('已知部分') && reason.includes('全程无法合计'));
    summary.carbon.push({status,required_legs,covered_legs,units,expanded:true});
  }
}
async function conversation() {
  const invite=envValue('INVITE_CODE');
  const registered=await post('/api/auth/register',{username,password,...(invite?{invite_code:invite}:{})});
  assert.equal(registered.status,'success');
  identity={account_id:registered.account_id,password};
  const loginStarted=Date.now();
  const logged=await post('/api/auth/login',{username,password});
  assert.equal(logged.status,'success');
  identity={...identity,user_id:logged.user_id,session_id:logged.session_id};
  summary.auth=true;
  summary.login_ms=Date.now()-loginStarted;
  if(process.env.COLD_LOGIN_ONLY==='1') {
    summary.test='cold_login';
    assert((await post('/api/auth/check',{session_id:identity.session_id})).user_id===identity.user_id,'login identity mismatch');
    return;
  }
  const key=envValue('DEEPSEEK_API_KEY');
  assert(key && !key.startsWith('__SET'), 'A usable local DeepSeek key is required for this real-model test');
  const saved=await post('/api/settings/api-key',{provider:'deepseek',api_key:key,model:'deepseek-chat'},identity.session_id);
  assert.equal(saved.status,'saved');
  summary.model_key=true;
  const market=await api.get('/api/skills?scope=local',{headers:{Authorization:'Bearer '+identity.session_id}});
  summary.market=(await market.json()).skills?.some(x=>x.name==='low-carbon-travel' && x.installable);
  if (process.env.TRAVEL_PUBLIC_UI==='1') return publicTrip();
  const chat=async (message, conversation_id, plan_action)=>{
    const started=await post('/api/chat/jobs',
      {message, ...(conversation_id?{conversation_id}:{}), ...(plan_action?{plan_action}:{})}, identity.session_id);
    assert(started.job_id && started.status==='running');
    let cursor=0;
    const deadline=Date.now()+180000;
    while(Date.now()<deadline) {
      const polled=await api.get('/api/chat/jobs/'+encodeURIComponent(started.job_id)+'?after='+cursor,
        {headers:{Authorization:'Bearer '+identity.session_id},timeout:15000});
      if(!polled.ok()) throw new Error('job_poll_'+polled.status());
      const state=await polled.json();
      cursor=Number(state.cursor||cursor);
      if(state.status==='done' && state.result) return state.result;
      if(state.status==='error'||state.status==='cancelled') throw new Error('job_'+state.status+'_'+(state.error?.code||'unknown'));
      await new Promise(resolve=>setTimeout(resolve,900));
    }
    try {await post('/api/chat/jobs/'+encodeURIComponent(started.job_id)+'/cancel',{},identity.session_id);} catch(_) {}
    throw new Error('job_timeout');
  };
  let response=await chat('从北京南站到杭州旅游2天，想要绿色低碳出行方案，尽量减少无谓换乘。我想去西湖、断桥、灵隐寺和杭州动物园。');
  let view=record(response,'initial');
  assert(!summary.origin_reasked,'The origin already supplied in the first turn was asked again');
  let conversationId=response.conversation_id;
  assert(conversationId);
  const answers={days:'2天',trip_date:futureDate(),origin:'北京南站',lodging:'帮我推荐几个住宿候选',trip_style:'我选低碳高效城市游，每晚预算380元'};
  for (let i=0;i<5 && view.intake.length;i++) {
    const slot=view.intake[0];
    if (slot==='origin') throw new Error('origin_reasked');
    response=await chat(answers[slot],conversationId);
    view=record(response,'intake_'+slot);
  }
  if (view.intake.length) throw new Error('intake_not_finished');
  if (!view.journey) throw new Error('no_itinerary_after_intake');
  if (!(view.journey.coverage?.places_requested>0)) {
    response=await chat('第1天去西湖',conversationId);
    view=record(response,'explicit_day_1');
    response=await chat('第2天去灵隐寺',conversationId);
    view=record(response,'explicit_day_2');
  }
  for (let i=0;i<10;i++) {
    const journey=view.journey;
    const pending=pendingPlace(journey);
    if (pending) {
      if (!pending.poi_id) {
        if (summary.corrections>=2) throw new Error('pending_place_without_verified_candidate');
        const replacement=summary.corrections===0?'杭州植物园':'杭州动物园';
        response=await chat(`第${pending.day}天第${pending.place_index}站改为：${replacement}`,conversationId);
        view=record(response,'correct_unmatched_place');
        summary.corrections++;
        continue;
      }
      const action={type:'travel_place',task_id:journey.task_id,task_version:journey.task_version,...pending};
      response=await chat('确认这个地点',conversationId,action);
      view=record(response,'confirm_place');
      summary.stops_confirmed++;
      continue;
    }
    if (journey.hotel_choice_required && !journey.selected_hotel?.id) {
      const hotel=(journey.hotels||[]).find(h=>h.status==='verified'&&h.id);
      if (!hotel) throw new Error('hotel_choice_required_without_candidate');
      const action={type:'travel_hotel',task_id:journey.task_id,
        task_version:journey.task_version,hotel_id:hotel.id};
      response=await chat('确认这个住宿候选',conversationId,action);
      view=record(response,'confirm_hotel');
      summary.hotel_selected=true;
      continue;
    }
    break;
  }
  if (pendingPlace(view.journey)) throw new Error('stops_still_pending');
  if (view.journey?.hotel_choice_required && !view.journey.selected_hotel?.id) throw new Error('hotel_still_pending');
  if (view.journey?.coverage?.partial !== false) throw new Error('coverage_partial_after_confirmation');
  assert(summary.graph_hits>0,'Graph retrieval did not enter the real itinerary candidate turn');
  assert(summary.arrival,'Validated intercity arrival route is missing');
  assert(summary.stops_confirmed>0,'No proposed public stop was explicitly confirmed');
  assert(summary.hotel_selected,'No hotel candidate was explicitly selected');
  return response;
}
async function verifyBrowser(response) {
  browser=await chromium.launch({channel:'msedge',headless:true});
  const context=await browser.newContext({viewport:{width:390,height:844}});
  await context.addInitScript({content:
    `if(window===window.top){`+
    `localStorage.setItem('green_agent_session_id',${JSON.stringify(identity.session_id)});`+
    `localStorage.setItem('green_agent_user_id',${JSON.stringify(identity.user_id)});`+
    `localStorage.setItem('green_agent_account_id',${JSON.stringify(identity.account_id)});}`});
  const page=await context.newPage();
  const errors=[]; page.on('pageerror',e=>errors.push(e.message));
  await page.goto(baseURL+'/',{waitUntil:'domcontentloaded',timeout:30000});
  await page.waitForFunction(()=>typeof addMessage==='function'&&!!window.TravelReport);
  await page.evaluate(data=>addMessage('assistant',data.message,data.suggestions||[],data.knowledge_refs||[],
    data.recommendations||[],data.tool_result,null,data.trace||[]),response);
  const report=page.locator('#chat-container .travel-report').last();
  await report.waitFor({timeout:15000});
  const frame=report.frameLocator('iframe');
  await frame.getByRole('heading',{name:'逐日安排'}).waitFor({timeout:15000});
  const body=await frame.locator('body').innerText();
  assert(body.includes('跨城到达与方案比较'));
  assert(body.includes('住宿候选'));
  assert(body.includes('这趟行程的绿色行动'));
  const trace=page.locator('#chat-container .trace-panel').last();
  await trace.locator('summary').first().click();
  assert((await trace.locator('.trace-step').count())>0);
  await trace.locator('.trace-step > summary').first().click();
  summary.report=true;
  summary.browser_errors=errors.length;
  assert.equal(errors.length,0);
  await context.close();
}
async function otherDomains(page, origin) {
  const ask = async message => {
    await page.locator('#new-chat-btn').click();
    await page.locator('#message-input').fill(message);
    const [response]=await Promise.all([
      page.waitForResponse(async r => {
        if(![origin+'/api/chat/jobs/',origin+'/api/runs/'].some(prefix=>r.url().startsWith(prefix))
           || r.request().method()!=='GET' || !r.ok()) return false;
        const payload=await r.json().catch(()=>null);
        return !!payload?.result || ['failed','cancelled','interrupted'].includes(payload?.status);
      },{timeout:180000}),
      page.getByRole('button',{name:'发送消息',exact:true}).click()
    ]);
    const data=(await response.json()).result;
    assert(data?.message?.length>10,'missing answer');
    const rt=data.personalization?.runtime;
    assert(rt?.version===1,'missing central runtime');
    assert(!/已回退到离线测试回复|服务暂不可用|本轮未生成有效回答/.test(data.message));
    return data;
  };
  const knowledge=await ask('请解释碳足迹和碳中和有什么区别，举个日常例子。');
  const k=knowledge.personalization.runtime;
  summary.knowledge={domain:k.domain,decision:k.decision,steps:k.steps.map(s=>s.action),
    evidence:k.loop?.evidence,decider:k.loop?.decider,chars:knowledge.message.length,
    ...checkKnowledgeOrder(k)};
  assert(k.domain==='general' && k.decision==='deliver');
  assert(summary.knowledge.steps.includes('answer.compose'));
  assert(knowledge.message.includes('碳足迹') && knowledge.message.includes('碳中和'));
  assert(!knowledge.tool_result?.itinerary);
  await page.getByRole('button',{name:'发送消息',exact:true}).waitFor();
  const energy=await ask('我家3人，在北京，住房面积90平方米，有空调、冰箱和洗衣机，每月电费250元，不用燃气。保持舒适优先，请给我家庭节能方案，资料已确认，生成完整家庭节能报告。');
  const info=energy.personalization, e=info.runtime;
  const actions=info.energy_plan?.actions||[];
  summary.energy={domain:e.domain,decision:e.decision,steps:e.steps.map(s=>s.action),
    validation:info.domain_execution?.validation?.status,actions:actions.length,
    referenced:actions.filter(a=>a.source_ref).length,model:!!info.llm_reasoner?.llm_real,
    order_applied:!!info.llm_reasoner?.selection_applied,full_report:!!info.html_report_url};
  assert(knowledge.conversation_id && energy.conversation_id && knowledge.conversation_id!==energy.conversation_id,
    'domain conversations not isolated');
  assert(e.domain==='energy' && summary.energy.steps.includes('domain.validate'));
  assert(energy.tool_result?.request_kind==='energy' && actions.length && actions.every(a=>a.source_ref));
  const frame=page.frameLocator('#chat-container .energy-report iframe').last();
  await frame.locator('h2').first().waitFor();
  assert((await frame.locator('body').innerText()).includes('节能'));
  summary.energy.preview=true;
  assert(summary.energy.full_report,'missing requested energy report');
  assert.match(info.html_report_url, /^\/api\/reports\/by-user\//);
  const html=await page.request.get(origin+info.html_report_url,
    {headers:{Authorization:'Bearer '+identity.session_id}, maxRedirects:0});
  summary.energy.report_status=html.status();
  assert.equal(html.status(),200);
  assert((await html.text()).includes('节能'));
}

async function publicTrip() {
  assert.equal(baseURL,'http://127.0.0.1:8001');
  browser=await chromium.launch({channel:'msedge',headless:true});
  const page=await browser.newPage({viewport:{width:390,height:844}});
  const origin='https://greenagent.top';
  let errors=0;
  page.on('pageerror',()=>errors++);
  page.setDefaultTimeout(20000);
  const home=await page.goto(origin+'/',{waitUntil:'domcontentloaded',timeout:45000});
  assert.equal(home.status(),200);
  assert.equal(new URL(page.url()).origin,origin);
  await page.locator('#header-user-area .auth-btn-outline').click();
  await page.locator('#login-username').fill(username);
  await page.locator('#login-password').fill(password);
  await page.locator('#login-submit').click();
  await page.locator('#login-form').waitFor({state:'hidden'});
  summary.public_login=true;
  const skip=page.getByText('跳过设置，直接开始使用');
  if(await skip.isVisible()) await skip.click();
  if(process.env.DOMAINS_PUBLIC_UI==='1') {
    summary.test='real_account_domains';
    await otherDomains(page,origin);
    assert.equal(errors,0);
    await page.close();
    return;
  }
  const input=page.locator('#message-input');
  const cards=page.locator('#chat-container .itinerary-card');
  let view, graphPair, count=0;
  for(let n=0;n<12;n++){
    const pending=view?.journey && pendingPlace(view.journey);
    const slot=view?.intake[0];
    let action;
    if (!view) {
      action=async()=>{
        if(await skip.isVisible()) await skip.click();
        await input.fill('从北京南站到杭州旅游2天，想要绿色低碳出行方案，尽量减少无谓换乘。我想去西湖、断桥、灵隐寺和杭州动物园。');
        await page.getByRole('button',{name:'发送消息',exact:true}).click();
      };
    } else if(slot) {
      assert(['trip_date','lodging','trip_style'].includes(slot),'unexpected slot');
      action=async()=>{
        const form=page.locator('#travel-form-overlay');
        if (slot==='trip_style') {
          assert.equal(await form.locator('input[name=theme]').count(),3);
          await form.getByText('低碳高效城市游',{exact:true}).click();
          await form.locator('input[type=number]').fill('380');
          await form.locator('[type=submit]').click();
          summary.style=true;
          return;
        }
        await form.locator('input[name=answer]').fill(slot==='trip_date'?futureDate():'帮我推荐几个住宿候选');
        await form.locator('[type=submit]').click();
      };
    } else if(pending) {
      action=async()=>{
        assert.equal(await cards.last().locator('.itinerary-hotel-form').count(),0);
        await cards.last().locator('.itinerary-candidate').first().click();
        summary.stops_confirmed++;
      };
    } else if(view.journey?.hotel_choice_required && !view.journey.selected_hotel?.id) {
      action=async()=>{
        const form=cards.last().locator('.itinerary-hotel-form');
        await form.locator('.night-rate input').first().fill('360');
        await form.locator('input[type=checkbox]').check();
        assert.equal(await form.locator('.itinerary-hotel-choice:visible').count(),1);
        await form.locator('input[type=radio]').first().check();
        await form.locator('button[type=submit]').click();
      };
    } else break;
    assert.equal(await page.locator('.travel-report iframe').count(),0,'early report');
    const [response]=await Promise.all([page.waitForResponse(async r=>{
      if(![origin+'/api/chat/jobs/',origin+'/api/runs/'].some(prefix=>r.url().startsWith(prefix)) || r.request().method()!=='GET' || !r.ok()) return false;
      const data=await r.json().catch(()=>null);
      summary.transport=r.url().includes('/runs/')?'durable':'jobs';
      return !!data?.result || ['failed','cancelled','interrupted'].includes(data?.status);
    } ,{timeout:180000}), page.waitForRequest(r=>r.method()==='POST' &&
      [origin+'/api/chat/jobs',origin+'/api/runs'].includes(r.url()),{timeout:30000}), action()]);
    const data=(await response.json()).result;
    assert(data,'no successful turn result');
    view=record(data,slot || (pending?'confirm_place':n?'confirm_hotel':'initial'));
    const runtime = data.personalization?.runtime;
    assert(runtime?.version === 1 && runtime.loop, 'central runtime missing');
    const steps = runtime.steps.map(s => s.action);
    summary.rounds.at(-1).actions = steps;
    assert(steps.includes('travel.form'), 'missing intake decision');
    if (!view.journey) {
      assert.equal(runtime.decision, 'ask_user');
      assert(!steps.some(s => ['wiki.read','graph.read','travel.plan','travel.map','report.check'].includes(s)));
    } else {
      const ordered = ['travel.plan','domain.prepare','domain.execute','travel.map','domain.validate','domain.finalize','report.check'];
      let last = -1;
      for (const name of ordered) {
        last = steps.indexOf(name,last+1);
        assert(last >= 0, 'missing or out of order: '+name);
      }
      assert.equal(runtime.decision, summary.rounds.at(-1).decision);
      assert.equal(data.tool_result.report_allowed, runtime.decision === 'deliver');
      assert(runtime.steps.filter(s=>s.action==='travel.map').every(s=>steps[s.parent-1]==='domain.execute'));
      if (runtime.decision === 'ask_user') {
        assert(!steps.includes('travel.arrival') && !steps.includes('travel.compare'));
        assert.equal(await page.locator('#chat-container .travel-report iframe').count(),0);
      } else {
        for (const name of ['travel.arrival','travel.return','travel.transfer','travel.compare']) assert(steps.includes(name),name);
        assert(steps.indexOf('travel.return')<steps.indexOf('travel.transfer'));
        const replan=data.trace.find(x=>x.step==='react' && x.label==='根据已核验走法重新选择比较目标');
        if(replan){
          const {decision,allowed}=replan.detail.public_args;
          assert(allowed.includes(decision) && ['fare','walk','alternative'].includes(decision));
          assert(steps.includes('compare.replan') && steps.indexOf('compare.replan')<steps.indexOf('compare.'+decision));
          summary.model_comparison=decision;
        }
      }
    }
    console.log('public turn',n+1,summary.rounds.at(-1).phase,summary.rounds.at(-1).decision||'intake');
    if (view.journey) {
      const pair=data.trace.find(x=>x.step==='graph' && x.detail?.public_args?.without_graph);
      graphPair=pair?.detail.public_args;
      if (runtime.decision==='deliver') {
        const lookup=data.trace.find(x=>x.step==='graph' && x.detail?.public_args?.stage==='ranking');
        summary.final_graph_hits=lookup?.detail?.hits;
        const paths=lookup?.detail?.public_args?.paths;
        assert(Array.isArray(paths) && paths.length>0 && paths.length<=6);
        assert(paths.every(p=>p.from!==p.to && p.document>=1 && p.document<=summary.final_graph_hits));
        summary.final_graph_paths=paths.length;
        summary.final_graph_relations=lookup.detail.public_args.relations?.length;
        assert(summary.final_graph_relations>0);
        assert(summary.final_graph_hits>0 && lookup.detail.answer_use==='reminder_candidates',
          'No hash-checked graph evidence at the confirmed itinerary stage');
      }
      const planning=data.trace.find(x=>x.step==='react' && x.detail?.public_args?.checks);
      if(planning) summary.comparison=planning.detail.public_args;
      await cards.nth(count++).waitFor();
      summary.subtasks=(summary.subtasks||0)+(data.tool_result?.evidence_subagents?.count||0);
      const evidence=data.tool_result?.evidence_subagents;
      if(evidence) summary.hotel_evidence=evidence.results?.hotel?.status;
      const next=pendingPlace(view.journey);
      if(pending) assert(!next || next.day>pending.day ||
        (next.day===pending.day && next.place_index>pending.place_index),'stop did not advance');
      const waiting=next||view.journey.hotel_choice_required&&!view.journey.selected_hotel?.id;
      if(waiting) {
        assert.equal(summary.rounds.at(-1).decision,'ask_user');
        assert.equal(view.journey.choice_stage,next?'stop':'hotel');
        assert.equal(await cards.last().locator('.itinerary-map,.itinerary-tabs,.itinerary-legs').count(),0);
        assert.equal(view.journey.coverage.legs_verified,0);
        assert(!view.journey.arrival_plan);
        if(next) assert.equal(view.journey.hotels?.length||0,0);
        assert(!data.message.includes('**地图与低碳交通**'));
        assert(data.message.length<350);
      }
    }
  }
  summary.hotel_selected=!!view?.journey?.selected_hotel?.id;
  assert(summary.hotel_selected && summary.stops_confirmed===4 && summary.arrival && summary.graph_hits>0);
  assert.equal(view.journey.coverage.partial,false);
  assert(summary.style);
  assert.equal(view.journey.style_name,'低碳高效城市游');
  assert.equal(view.journey.nightly_limit,380);
  summary.strategies=view.journey.strategies.length;
  summary.transfers=view.journey.transfers.filter(x=>x.status==='verified').length;
  summary.transfer_attempts=view.journey.transfers.length;
  summary.rail_transfer=view.journey.transfers.some(x=>x.title.startsWith('铁路到站')&&x.status==='verified');
  summary.distinct_objectives=view.journey.strategies.map(x=>x.title);
  assert(summary.strategies>0);
  assert(summary.transfers>0,'no overnight or station transfer validated');
  assert(view.journey.transfers.length>=2);
  const frame=page.locator('#chat-container .travel-report').last().frameLocator('iframe');
  await frame.getByRole('heading',{name:'逐日安排'}).waitFor();
  const body=await frame.locator('body').innerText();
  for(const heading of ['跨城到达与方案比较','住宿候选','这趟行程的绿色行动','住宿接驳','按已选站点比较交通组合','低碳高效城市游','380 元']) assert(body.includes(heading));
  summary.report=true;
  assert.equal(summary.rounds.at(-1).decision,'deliver');
  assert.equal(summary.origin_reasked,false);
  assert.equal(summary.market,true);
  assert.equal(summary.hotel_evidence,'found','hotel specialist did not return verified evidence');
  assert(graphPair && typeof graphPair.changed==='boolean');
  await checkTripEvidence(frame,view,graphPair);
  assert(summary.full_trip.some(item=>item.status==='scenario' && item.covered===item.required),
    'no fully quantified itinerary');
  assert.equal(summary.comparison?.distinct,summary.strategies);
  assert(summary.rounds.at(-1).actions.includes('compare.carbon'));
  assert(summary.rounds.some(r=>r.actions.includes('travel.evidence')));
  const trace=page.locator('#chat-container .trace-panel').last();
  if (await trace.getAttribute('open') === null) await trace.locator('summary').first().click();
  const ledger=trace.locator('.trace-step').filter({hasText:'本轮行动记录'}).last();
  await ledger.locator('summary').first().click();
  await ledger.getByText('查看计划与行动详情',{exact:true}).click();
  assert((await ledger.locator('.trace-args code').innerText()).includes('检查报告交付条件'));
  summary.runtime_detail = true;
  assert.equal(errors,0);
  await page.close();
}

async function cleanup() {
  if (!identity?.account_id) return;
  if (identity.session_id) try { await post('/api/auth/logout',{session_id:identity.session_id},identity.session_id); } catch (_) {}
  const python=path.join(root,'.venv','Scripts','python.exe');
  const child=spawnSync(python,[path.join(root,'scripts','cleanup_real_account_e2e.py')],
    {cwd:root,input:JSON.stringify(identity),encoding:'utf8',timeout:30000});
  summary.cleanup=child.status===0;
  if (child.status!==0) throw new Error('test_account_cleanup_failed');
}
(async()=>{
  assert.equal(baseURL,'http://127.0.0.1:8001');
  api=await request.newContext({baseURL,ignoreHTTPSErrors:false});
  try {
    const response=await conversation();
    if (response) await verifyBrowser(response);
    summary.status='passed';
  } catch (error) {
    summary.status='failed'; summary.failure=String(error.message).slice(0,120);
    process.exitCode=1;
  } finally {
    try {await cleanup();} catch (error) {summary.status='failed';summary.failure=String(error.message);process.exitCode=1;}
    if(browser) await browser.close();
    if(api) await api.dispose();
    const output=path.join(root,'.dev-run','real-account-e2e');
    fs.mkdirSync(output,{recursive:true});
    fs.writeFileSync(path.join(output,process.env.COLD_LOGIN_ONLY==='1'?'cold-login.json':process.env.DOMAINS_PUBLIC_UI==='1'?'domains.json':'result.json'),JSON.stringify(summary,null,2));
    console.log(JSON.stringify(summary));
  }
})().catch(e=>{console.error('test_harness_failure',e.name);process.exitCode=1;});
