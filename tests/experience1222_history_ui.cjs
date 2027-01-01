// Whole application with a synthetic owner. Network is intercepted before navigation.
const {chromium}=require('playwright');
const fs=require('node:fs');
const path=require('node:path');
const assert=require('node:assert/strict');
const root=path.resolve(__dirname,'..');
const out=path.resolve(process.env.EXPERIENCE22_UI_OUTPUT || path.join(root,'.dev-run','experience1222','screens'));
const url='/api/reports/by-user/synthetic/2026/12/travel_plan_20261222_123000_abcdef01234567.html';
fs.mkdirSync(out,{recursive:true});
function savedMessages() {
  const points=['西湖','雷峰塔','断桥','灵隐寺','河坊街','杭州博物馆'].map((name,i)=>({
    id:'point-'+i,name,place_index:i%3+1,city:'杭州',status:'verified',selection_status:'user_confirmed',
    provenance:'user_confirmation',source:'合成地点',coordinate_system:'gcj02',lat:30.24+(i%3)*.014,lng:120.11+(i%2)*.035
  }));
  const leg=i=>({origin:points[i].id,destination:points[i+1].id,status:'verified',routes:[
    {type:'步行',duration_min:20,distance_km:1.5,polyline:[points[i],points[i+1]].map(p=>p.lng+','+p.lat).join(';')}
  ]});
  const days=[0,3].map(i=>({day:i/3+1,city:'杭州',requested_places:points.slice(i,i+3).map(p=>p.name),
    places:points.slice(i,i+3),legs:[leg(i),leg(i+1)],unresolved_places:[]}));
  const itinerary={schema_version:1,task_id:'synthetic-itinerary',task_version:9,history_scope:'public_days',days,
    choice_progress:{confirmed:6,remaining:0,total:6},coverage:{places_verified:6,legs_verified:4,partial:false,status:'verified'}};
  const draft={schema_version:1,task_id:itinerary.task_id,task_version:4,choice_stage:'stop',days:[
    {day:1,city:'杭州',places:[points[0]],legs:[],requested_places:['西湖','雷峰塔'],
     unresolved_places:[{place_index:2,status:'ambiguous',candidate_scope:'address_check',
       candidate_alternatives:[{id:'sample',name:'雷峰塔',address:'合成地址',lat:30.25,lng:120.13}]}]}
  ],choice_progress:{confirmed:1,remaining:1,total:2},coverage:{partial:true}};
  function row(it, stage, content) {
    return {role:'assistant',content,metadata:{
      personalization:{travel_stage:stage,...(stage==='confirmed'?{html_report_url:url}:{})},
      presentation:{schema_version:1,tool_result:{request_kind:'itinerary',travel_stage:stage,itinerary:it}}
    }};
  }
  return [{role:'user',content:'帮我规划杭州两天游'},row(draft,'choosing','请选择第1天第2站。'),
    {role:'user',content:'确认最后一个景点'},row(itinerary,'confirmed','**你确认的行程**\n\n已选 6 个景点，已核验 4 段公共路线。')];
}

(async()=>{
  const browser=await chromium.launch({headless:true});
  try {
    for(const width of [360,390,768,1280]){
      const ctx=await browser.newContext({viewport:{width,height:890},serviceWorkers:'block'});
      await ctx.addInitScript(()=>{for(const key of ['session_id','user_id','account_id']) localStorage.setItem('green_agent_'+key,'synthetic');});
      const page=await ctx.newPage(), errors=[],remote=[],blocked=[];
      let history=savedMessages(), reads=0;
      page.setDefaultTimeout(7000);
      page.on('pageerror',e=>errors.push(e.message));
      await ctx.route('**/*',async route=>{
        const req=route.request(), u=new URL(req.url());
        if(u.origin!=='https://history.test'){remote.push(u.hostname);return route.abort();}
        if(!u.pathname.startsWith('/api/')){
          const p=path.join(root,'web',u.pathname==='/'?'index.html':path.basename(u.pathname));
          return fs.existsSync(p)&&fs.statSync(p).isFile()?route.fulfill({path:p}):route.fulfill({status:404,body:''});
        }
        let data={};
        if(u.pathname==='/api/auth/check') data={valid:true,username:'合成测试',user_id:'synthetic'};
        if(u.pathname==='/api/chat/capabilities') data={transport:'polling',runs:true};
        if(u.pathname==='/api/health') data={status:'ok',rag_loaded:true};
        if(u.pathname==='/api/ready') data={ready:true,status:'ready'};
        if(u.pathname==='/api/conversation/history'){
          ++reads;
          assert.equal(req.postDataJSON().conversation_id,'owned');
          data={history};
        }
        if(/\/(?:maps?|navigation|geocode|directions?|reports\/by-user|chat\/stream|chat\/runs)(?:\/|$)/.test(u.pathname))blocked.push(u.pathname);
        return route.fulfill({json:data});
      });
      await page.goto('https://history.test/');
      await page.waitForFunction(()=>typeof openConversation==='function' && window.TheoryShowcase && window.CodexStream && typeof mountItineraryCard==='function');
      const open=async()=>assert.equal(await page.evaluate(()=>openConversation('owned',true,true)),true);
      const cards=page.locator('#chat-container .itinerary-card'), link=page.locator('#chat-container .thx-report-link');
      for(let i=0;i<2;i++){
        await open();
        assert.equal(await cards.count(),2);
        assert.equal(await cards.first().locator('button:enabled').count(),0);
        assert.equal(await cards.first().locator('.itinerary-candidates:visible').count(),0);
        assert.equal(await page.locator('#chat-container .history-map-notice').count(),0);
        assert.equal(await link.count(),1);
        assert.equal(await link.getAttribute('href'),url);
        assert(await link.isVisible());
        assert.equal(await cards.last().locator('.itinerary-tabs button').count(),2);
        assert.equal(await cards.last().locator('.itinerary-leg').count(),2);
        assert.match(await cards.last().innerText(),/历史分日地图/);
        assert.match(await cards.last().innerText(),/未联网更新/);
        await cards.last().locator('.itinerary-tabs button').last().click();
        assert.match(await cards.last().locator('.itinerary-places').innerText(),/杭州博物馆/);
        assert.equal(await cards.last().locator('.itinerary-candidate').count(),0);
        assert.equal(await cards.last().locator('img').count(),0);
        const overflow=await page.evaluate(()=>[document.documentElement,...document.querySelectorAll('#chat-container, .itinerary-card, .thx-card')].filter(n=>n.clientWidth&&n.scrollWidth>n.clientWidth+3).map(n=>[n.className,n.scrollWidth-n.clientWidth]));
        assert.deepEqual(overflow,[]);
      }
      await page.evaluate(()=>document.activeElement?.blur());
      await cards.last().evaluate(el=>el.scrollIntoView({block:'start',behavior:'instant'}));
      await page.screenshot({path:path.join(out,'archive-'+width+'.png'),animations:'disabled'});
      history=[{role:'user',content:'打开这份行程报告'},{role:'assistant',content:'这是已保存的行程报告。',
        metadata:{personalization:{travel_stage:'confirmed',html_report_url:url}}}];
      await open();
      assert.equal(await link.count(),1);
      assert.equal(await link.getAttribute('href'),url);
      assert.equal(await cards.count(),0);
      history=[{role:'assistant',content:'行程已保存。',metadata:{presentation:{schema_version:1,
        presentation_status:'omitted_size_limit',tool_result:{request_kind:'itinerary'}}}}];
      await open();
      assert.equal(await page.locator('#chat-container .history-map-notice').count(),1);
      assert.equal(await link.count(),0);
      assert.equal(await cards.count(),0);
      assert.equal(reads,4);
      assert.deepEqual(errors,[]);assert.deepEqual(blocked,[]);
      assert(!remote.some(d=>/amap|autonavi|mapbox|ditu/.test(d)), 'unexpected remote map host');
      await ctx.close();
      console.log('PASS',width,'openConversation, archived buttons, one report link, day switch, privacy, offline fallback');
    }
  }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
