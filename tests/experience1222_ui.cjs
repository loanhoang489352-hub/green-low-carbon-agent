// Isolated synthetic history using the production itinerary card, CSS and keyboard handlers.
const {chromium} = require('playwright');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const root = path.resolve(__dirname, '..');
const output = path.resolve(process.env.EXPERIENCE22_UI_OUTPUT || path.join(root,'.dev-run','experience1222','screens'));
const read = name => fs.readFileSync(path.join(root,'web',name),'utf8');
const html = read('index.html');
const styles = Array.from(html.matchAll(/<style(?:\s[^>]*)?>([\s\S]*?)<\/style>/g), m => m[1]).join('\n');
assert.match(html,/\/travel-map\.js\?v=20261223\.1/);
fs.mkdirSync(output,{recursive:true});
(async()=>{
  const browser=await chromium.launch({headless:true});
  try {
    for(const width of [360,390,768,1280]) {
      const page=await browser.newPage({viewport:{width,height:880}});
      const errors=[],requests=[];
      page.on('pageerror',e=>errors.push(e.message));
      await page.route('**/*',r=>{requests.push(r.request().resourceType());return r.abort();});
      await page.setContent('<meta charset="utf-8"><main id="chat-container"></main><textarea id="message-input" aria-label="输入消息"></textarea>');
      for(const css of [read('trip-choice.css'), styles, read('codex-ui.css')]) await page.addStyleTag({content:css});
      await page.addStyleTag({content:'body{display:block!important;overflow:auto!important;height:auto!important;background:white;font:15px "Microsoft YaHei",sans-serif;padding:12px;margin:0;}#chat-container{max-width:700px;margin:auto;overflow:visible;height:auto;padding:0;display:block;}#message-input{position:static;width:80%;margin:10px auto;display:block;}'});
      await page.addScriptTag({path:path.join(root,'web/travel-map.js')});
      await page.evaluate(()=>{
        window.sent=[];
        window.submitPlanAction=(_,action)=>{sent.push(action);return new Promise(done=>window.finish=done);};
        const points=['西湖','雷峰塔','断桥','灵隐寺','河坊街','杭州博物馆'].map((name,i)=>({
          id:'synthetic-'+i, name,place_index:i%3+1, city:'杭州',status:'verified',
          selection_status:'user_confirmed',provenance:'user_confirmation',
          source:'合成地点',coordinate_system:'gcj02',lng:120.15+i*.005,lat:30.25+i*.003
        }));
        const route=(i,mode,minutes)=>({type:mode,duration_min:minutes,distance_km:1.2,
          ...(mode==='骑行'
            ? {geometry_segments:[[points[i],points[i+1]].map(p=>p.lng+','+p.lat).join(';')]}
            : {polyline:[points[i],points[i+1]].map(p=>p.lng+','+p.lat).join(';')})});
        window.addCard=(id,version,state='stop',task='trip')=>{
          const host = document.createElement('section');host.id=id;
          document.querySelector('main').appendChild(host);
          const leg=i=>({origin:points[i].id,destination:points[i+1].id,status:'verified',
            routes:[route(i,'步行',22),route(i,'骑行',9)]});
          const full=[0,3].map(i=>({day:i/3+1,city:'杭州',requested_places:points.slice(i,i+3).map(p=>p.name),
            places:points.slice(i,i+3),legs:[leg(i),leg(i+1)],unresolved_places:[]}));
          const j={schema_version:1,task_id:task,task_version:version,days:full,
            coverage:{places_verified:6,legs_verified:4},choice_progress:{confirmed:6,remaining:0,total:6}};
          if(state==='public_days') j.history_scope=state;
          else {
            j.arrival_plan={origin:'上海虹桥站',destination:'杭州',status:'verified',
              routes:[{type:'公共交通',duration_min:100,line:'合成首程',steps:['合成换乘']} ]};
            if(state==='hotel') Object.assign(j,{choice_stage:'hotel',hotel_choice_required:true,
              hotels:[{id:'h1',status:'verified',name:'合成酒店',address:'合成地址'}]});
            else {
              j.choice_stage='stop';
              j.choice_progress={confirmed:1,remaining:5,total:6};
              j.days[0].places=[points[0]];
              j.days[0].legs=[];
              j.days[1].places=[];j.days[1].legs=[];
              j.days[0].unresolved_places=[{place_index:2,status:state==='empty'?'unmatched':'ambiguous',
                candidate_scope:state==='empty'?'distinct_sites':'address_check',
                candidate_alternatives:state==='empty'?[]:[{name:'雷峰塔',id:'candidate',address:'合成地址 · 请核对入口',lat:30.26,lng:120.16}]}];
            }
          }
          if(!mountItineraryCard(host,{itinerary:j})) throw Error('no card mounted');
        };
        addCard('first',2,'empty');
      });
      const noOverflow=async()=>assert(await page.evaluate(()=>[document.documentElement,...document.querySelectorAll('.itinerary-card,.itinerary-candidates')].every(el=>el.scrollWidth<=el.clientWidth+2)));
      const input=page.locator('#message-input');
      await page.locator('#first .itinerary-edit-stop').press('Enter');
      assert.equal(await input.inputValue(),'第1天第2站改为：');
      await input.fill('保留用户草稿');
      await page.locator('#first .itinerary-edit-stop').click();
      assert.equal(await input.inputValue(),'保留用户草稿');
      await page.evaluate(()=>addCard('second',3));
      assert.equal(await page.locator('#first .itinerary-edit-stop:disabled').count(),1);
      assert.equal(await page.locator('#first .itinerary-candidates:visible').count(),0);
      assert.equal(await page.locator('#second progress').getAttribute('value'),'1');
      assert(await page.locator('#second').evaluate(el=>el.querySelector('.itinerary-candidate').compareDocumentPosition(el.querySelector('.itinerary-arrival')) & Node.DOCUMENT_POSITION_FOLLOWING));
      await page.locator('#second .itinerary-chosen summary').press('Enter');
      assert.match(await page.locator('#second .itinerary-chosen').innerText(),/第1天 · 西湖/);
      await page.locator('#second .itinerary-arrival summary').press('Enter');
      assert.match(await page.locator('#second .itinerary-arrival').innerText(),/合成换乘/);
      await page.locator('#second .itinerary-arrival summary').press('Enter');
      await noOverflow();
      await page.evaluate(()=>document.activeElement.blur());
      await page.locator('#second').screenshot({path:path.join(output,'choice-'+width+'.png')});
      await page.locator('#second .itinerary-candidate').press('Enter');
      await page.evaluate(()=>document.querySelector('#second .itinerary-candidate').click());
      assert.deepEqual(await page.evaluate(()=>sent),[{type:'travel_place',task_id:'trip',task_version:3,day:1,place_index:2,poi_id:'candidate'}]);
      await page.evaluate(()=>finish(false));
      assert(await page.locator('#second .itinerary-candidate').isEnabled());
      await page.evaluate(()=>{addCard('other',1,'stop','unrelated');addCard('hotel',4,'hotel');});
      assert(await page.locator('#other .itinerary-candidate').isEnabled());
      await page.locator('#hotel input[name=hotel]').check();
      await page.locator('#hotel button[type=submit]').press('Enter');
      assert.equal(await page.evaluate(()=>sent.at(-1).hotel_id),'h1');
      await page.evaluate(()=>{addCard('final',5,'public_days');finish(true);addCard('late',2);});
      assert.equal(await page.locator('#hotel button:enabled,#late button:enabled,#first button:enabled,#second button:enabled').count(),0);
      assert.equal(await page.locator('#final .itinerary-tabs button').count(),2);
      assert.equal(await page.locator('#final .itinerary-leg').count(),2);
      assert.match(await page.locator('#final .travel-map-status').innerText(),/未联网更新/);
      assert(await page.locator('#final .svg-routes').evaluate(el=>el.children.length>=2));
      await page.locator('#final .itinerary-tabs button').first().press('ArrowRight');
      assert.match(await page.locator('#final .itinerary-places').innerText(),/杭州博物馆/);
      await page.locator('#final .itinerary-route-switch button').nth(1).press('Enter');
      assert.equal(await page.locator('#final .itinerary-route-switch button').nth(1).getAttribute('aria-pressed'),'true');
      await page.evaluate(()=>document.activeElement.blur());
      await page.locator('#final').screenshot({path:path.join(output,'days-'+width+'.png')});
      await page.locator('#final [aria-label="放大地图预览"]').first().click();
      await noOverflow();
      assert.equal(await page.locator('#final img').count(),0);
      assert.deepEqual(errors,[]); assert.deepEqual(requests,[]);
      await page.close();
      console.log('PASS',width,'keyboard, draft, stale, delayed, report, offline SVG, route switch');
    }
  }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
