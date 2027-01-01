const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {chromium} = require('playwright');
const root = path.resolve(process.env.ITINERARY_UI_ROOT || path.join(__dirname, '..'));
const output = path.resolve(process.env.ITINERARY_UI_OUTPUT || path.join(root, '.dev-run/itinerary-map-ui-20261029'));
const malicious = '<img src=x onerror="window.__xss=1">';
const place = (id, name, lng, lat) => ({id, name, lng, lat, status:'verified', coordinate_system:'gcj02', source:'合成地图提供商', provenance:'assistant_proposal'});
const bus = {type:'公交+地铁', distance_km:3.2, duration_min:21, cost_yuan:2,
  polyline:'120.148,30.250;120.151,30.255;120.155,30.259',
  steps:['步行150米到甲站','乘坐公交7路（甲站→乙站，3站）','步行100米到入口 '+malicious],
  carbon_kg:0.32, carbon_status:'estimated_scenario', carbon_formula:'3.2 km × 0.1 kgCO₂/人·km',
  carbon_boundary:'使用阶段', carbon_factor_version:'fixture-v1', carbon_factor_source:'https://example.test/factor',
  carbon_reference_scope:{reporting_year:2018, geography:'北京', geography_transfer:true}, carbon_assumptions:['历史参考情景，跨地区未校准']};
const unknown = {type:'骑行', distance_km:3.5, duration_min:20, cost_yuan:null, carbon_kg:null, carbon_status:'unknown', steps:[], polyline:''};
const fixture = {request_kind:'itinerary', itinerary:{schema_version:1, days:[
  {day:1, city:'杭州', places:[place('p1','湖滨 '+malicious,120.15,30.25),place('p2','断桥',120.155,30.259),{...place('bad','未核验私人地点',0,0),status:'proposal'}],legs:[{origin:'湖滨',destination:'断桥',routes:[],status:'provider_unavailable'}]},
  {day:2, city:'杭州', places:[place('p3','博物馆',120.148,30.250),place('p4','公园',120.155,30.259)],legs:[{origin:'p3',destination:'p4',routes:[bus,unknown],recommended:bus,status:'verified'}],unresolved_places:[{name:'同名候选',status:'ambiguous'}]}
],coverage:{places_verified:4,legs_verified:1},missing_fields:['origin','hotel']}};
const history = [{role:'user',content:'杭州两日游'},
  {role:'assistant',content:'第1天与第2天的公开合成行程',metadata:{intent:'travel_planning',presentation:{schema_version:1,tool_result:fixture,suggestions:['查看第2天']}}},
  {role:'assistant',content:'第1天旧版文字行程',metadata:{intent:'travel_planning'}},
  {role:'assistant',content:'地图太大的一轮',metadata:{presentation:{schema_version:1,presentation_status:'omitted_size_limit',code:'HISTORY_PRESENTATION_TOO_LARGE'}}},
  {role:'assistant',content:'定位查询的一轮',metadata:{presentation:{schema_version:1,presentation_status:'omitted_private_location',code:'HISTORY_LOCATION_NOT_STORED'}}},
  {role:'assistant',content:'普通历史消息',metadata:{}}];

(async()=>{
  fs.mkdirSync(output,{recursive:true});
  const browser = await chromium.launch({channel:'msedge',headless:true});
  const context = await browser.newContext({viewport:{width:1280,height:980}});
  const page = await context.newPage(); const errors=[], requests=[]; let hold=false, release;
  page.on('pageerror',e=>errors.push(e.message));
  await context.addInitScript(()=>{
    localStorage.setItem('green_agent_session_id','token-A');
    localStorage.setItem('green_agent_user_id','owner-A');
    localStorage.setItem('green_agent_account_id','account-A');
  });
  await page.route('**/*',async route=>{
    const req=route.request(),url=new URL(req.url()),p=url.pathname;
    if(url.origin!=='https://green.test')return route.abort();
    if(!p.startsWith('/api/')){const file=path.join(root,'web',p==='/'?'index.html':path.basename(p));return fs.existsSync(file)?route.fulfill({path:file}):route.fulfill({status:404,body:''});}
    requests.push(p); let data={};
    if(p==='/api/auth/check')data={valid:true,username:'合成地图验收A',user_id:'owner-A'};
    else if(p==='/api/map/config')data={interactive:false,code:'SYNTHETIC_STATIC_ONLY'};
    else if(p==='/api/staticmap')return route.fulfill({contentType:'image/svg+xml',body:'<svg xmlns="http://www.w3.org/2000/svg" width="800" height="500"><rect width="800" height="500" fill="#e8f1ed"/><text x="20" y="30" fill="#547268">合成底图夹具 · 非实地路网</text></svg>'});
    else if(p==='/api/conversation/history'){
      assert.equal(req.headers().authorization,'Bearer token-A');
      if(hold){await new Promise(resolve=>release=resolve);data={history:[{role:'assistant',content:'A的迟到地图',metadata:{presentation:{schema_version:1,tool_result:fixture}}}]};}
      else data={history};
    }
    return route.fulfill({contentType:'application/json',body:JSON.stringify(data)});
  });
  try {
    await page.goto('https://green.test/');
    await page.getByText('合成地图验收A',{exact:true}).waitFor();
    await page.evaluate(data=>addMessage('assistant','公开合成两日游',[],[],[],data),fixture);
    const card=page.locator('.itinerary-card').last();
    await card.locator('.travel-overlay-svg').waitFor();
    assert.equal(await card.getByRole('tab').count(),2);
    assert.equal(await card.locator('.svg-markers circle').count(),2,'only verified places marked without routes');
    assert.equal(await card.locator('.svg-routes path').count(),0,'no straight line masquerades as provider route');
    assert.match(await card.innerText(),/尚未取得真实交通路线/);
    assert.match(await card.innerText(),/出发地点、住宿地点/);
    assert.equal(await card.locator('img[onerror]').count(),0);
    assert.equal(await page.evaluate(()=>window.__xss),undefined);
    await card.getByRole('tab',{name:'第2天 · 杭州'}).click();
    assert.equal(await card.locator('.svg-markers circle').count(),2);
    assert.equal(await card.locator('.svg-routes path').count(),1);
    await card.locator('.itinerary-directions summary').click();
    assert.match(await card.locator('.itinerary-steps').innerText(),/甲站→乙站，3站/);
    assert.match(await card.locator('.itinerary-option').nth(1).innerText(),/碳排情景：未量化|碳排情景：信息不足/);
    assert.match(await card.locator('.itinerary-option').nth(1).innerText(),/费用 未知/);
    await card.locator('.itinerary-option:not([hidden]) details').first().locator('summary').click();
    assert.match(await card.innerText(),/2018年北京/);
    assert.match(await card.innerText(),/跨地区未校准/);
    assert.match(await card.innerText(),/完整行程总碳量尚未确定/);
    await card.getByRole('button',{name:'查看这条路线'}).click();
    assert.equal(await card.locator('.svg-routes path').count(),1);
    await card.getByRole('tab',{name:'第1天 · 杭州'}).click();
    assert.equal(await card.locator('.svg-routes path').count(),0,'day switch removes old routes');
    await card.getByRole('tab',{name:'第1天 · 杭州'}).press('ArrowRight');
    assert.equal(await card.getByRole('tab',{selected:true}).innerText(),'第2天 · 杭州');

    for(const [width,height] of [[390,844],[1280,980]]) {
      await page.setViewportSize({width,height});
      assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),'no document overflow '+width);
      const box=await card.boundingBox(); assert(box.width<=width,'itinerary fits '+width);
      await page.screenshot({path:path.join(output,'itinerary-'+width+'.png'),fullPage:false});
      await card.screenshot({path:path.join(output,'itinerary-card-'+width+'.png')});
      await card.locator('.itinerary-leg h5').scrollIntoViewIfNeeded();
      await page.screenshot({path:path.join(output,'itinerary-transit-'+width+'.png'),fullPage:false});
    }
    await page.evaluate(()=>openConversation('synthetic-history'));
    assert.equal(await page.locator('.itinerary-card').count(),1,'snapshot recovers itinerary');
    assert.equal(await page.locator('.history-map-notice').count(),3,'legacy, oversize and private maps each have an explicit notice');
    assert.match(await page.locator('#chat-container').innerText(),/超出历史保存上限/);
    assert.match(await page.locator('#chat-container').innerText(),/历史未保存精确定位地图/);
    await page.getByRole('button',{name:'重新规划并显示地图'}).click();
    assert.equal(await page.locator('#travel-form-overlay').count(),1);
    assert.equal(await page.locator('#travel-form-overlay [name="origin"]').inputValue(),'');
    await page.locator('#travel-form-overlay [data-close]').click();
    await page.locator('.itinerary-card').getByRole('tab',{name:'第2天 · 杭州'}).click();
    assert.equal(await page.locator('.itinerary-card .svg-routes path').count(),1,'history preserves route geometry');
    assert.match(await page.locator('#chat-container').innerText(),/查看第2天/);
    assert.equal(await page.evaluate(()=>window.__xss),undefined);

    // Legacy direct route result continues to use the original route renderer.
    await page.evaluate(route=>addMessage('assistant','合成单段路线',[],[],[],{origin:'博物馆',destination:'公园',origin_coord:{lng:120.148,lat:30.25},destination_coord:{lng:120.155,lat:30.259},routes:[route],recommended:route}),bus);
    assert.equal(await page.locator('.travel-card').count(),1);
    assert.equal(await page.locator('.travel-card .svg-routes path').count(),1);
    assert.equal(await page.locator('.travel-card[data-tool-result]').count(),0);
    assert.equal(await page.locator('.travel-card').evaluate(el=>el._toolResult?.routes?.length),1);

    const sequence=structuredClone(fixture);
    sequence.itinerary.task_id='synthetic-order';sequence.itinerary.task_version=1;
    sequence.itinerary.days=sequence.itinerary.days.slice(0,1);
    const day=sequence.itinerary.days[0];day.places=day.places.slice(0,2);
    day.requested_places=['第一站','第二站'];day.places.forEach((p,i)=>p.place_index=i+1);
    day.places[1].candidate_alternatives=[day.places[1]];
    await page.evaluate(data=>{window.submitPlanAction=(message,action)=>{window.orderAction=action;};addMessage('assistant','站点确认合成案例',[],[],[],data);},sequence);
    let orderCard=page.locator('.itinerary-card').last();
    assert.equal(await orderCard.locator('.itinerary-candidate').count(),1);
    assert.match(await orderCard.locator('.itinerary-coverage').innerText(),/先确认第1天第1站/);
    await orderCard.locator('.itinerary-candidate').click();
    assert.equal(await page.evaluate(()=>window.orderAction.place_index),1);
    day.places[0].selection_status='user_confirmed';
    await page.evaluate(data=>addMessage('assistant','第一站已确认的合成案例',[],[],[],data),sequence);
    orderCard=page.locator('.itinerary-card').last();
    assert.equal(await orderCard.locator('.itinerary-candidate').count(),1);
    assert.match(await orderCard.locator('.itinerary-coverage').innerText(),/先确认第1天第2站/);
    await orderCard.locator('.itinerary-candidate').click();
    assert.equal(await page.evaluate(()=>window.orderAction.place_index),2);
    hold=true;
    await page.evaluate(()=>{window.__pendingHistory=openConversation('late-history');});
    await page.waitForFunction(()=>true); // Give the routed request its own task boundary.
    while(!release)await new Promise(resolve=>setTimeout(resolve,10));
    await page.evaluate(()=>{sessionId='token-B';userId='owner-B';historyRequestVersion++;startNewConversation();});
    release(); await page.evaluate(()=>window.__pendingHistory);
    assert.doesNotMatch(await page.locator('#chat-container').innerText(),/A的迟到地图/);
    await page.reload();await page.getByText('合成地图验收A',{exact:true}).waitFor();
    assert.equal(await page.locator('.itinerary-card').count(),0,'refresh starts a new conversation');
    assert.equal(await page.evaluate(()=>localStorage.getItem('green_agent_conversation_id')),null);
    assert.deepEqual(errors,[]);
    const result={status:'passed',browser:'real Microsoft Edge headless',viewports:[390,1280],checks:['point-only map','provider geometry only','day switching and keyboard','steps and unknown values','historical carbon scope','XSS escaping','presentation history','legacy history','legacy route compatibility','late owner protection','refresh new conversation'],external_requests:'blocked; all API fixtures synthetic',requests:requests.length};
    fs.writeFileSync(path.join(output,'result.json'),JSON.stringify(result,null,2)); console.log(JSON.stringify(result));
  } finally {await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
