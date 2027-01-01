const assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path'),crypto=require('node:crypto');
const {chromium}=require('playwright');

(async()=>{
  const root=path.resolve(__dirname,'..');
  const release=JSON.parse(fs.readFileSync(path.join(root,'.public-run/release.json'),'utf8')).release;
  const manifest=JSON.parse(fs.readFileSync(path.join(release,'manifest.json'),'utf8')).files;
  const browser=await chromium.launch({channel:'msedge',headless:true});
  const context=await browser.newContext({viewport:{width:390,height:844}});
  const page=await context.newPage(),errors=[];
  page.on('pageerror',e=>errors.push(e.message));
  try{
    const base='https://greenagent.top';
    const asset=await context.request.get(base+'/travel-map.js?v=20261212.5',{timeout:30000});
    assert.equal(asset.status(),200);
    const raw=fs.readFileSync(path.join(release,'web/travel-map.js'));
    assert.equal(crypto.createHash('sha256').update(raw).digest('hex'),manifest['web/travel-map.js']);
    // The current static route reads text on Windows and normalizes CRLF to LF.
    const served=raw.toString('utf8').replace(/\r\n/g,'\n');
    assert.equal(crypto.createHash('sha256').update(await asset.body()).digest('hex'),
      crypto.createHash('sha256').update(served).digest('hex'));
    for(const [url,file] of [['/trip-choice.css?v=20261212.2','web/trip-choice.css'],['/travel-report.js?v=20261213.2','skills/low-carbon-travel/assets/report.js']]){
      const data=await context.request.get(base+url,{timeout:30000});
      assert.equal(data.status(),200);
      const expected=fs.readFileSync(path.join(release,file));
      assert.equal(crypto.createHash('sha256').update(expected).digest('hex'),manifest[file]);
      assert.equal(crypto.createHash('sha256').update(await data.body()).digest('hex'),
        manifest[file]);
    }
    assert.equal((await context.request.get(base+'/api/ready',{timeout:30000})).status(),200);
    await page.route('**/api/**',route=>route.fulfill({json:{}}));
    await page.goto(base+'/?itinerary-check=20261208',{waitUntil:'domcontentloaded',timeout:30000});
    await page.waitForFunction(()=>typeof addMessage==='function'&&typeof mountItineraryCard==='function');
    await page.evaluate(()=>{
      const point=(id,name,index,lng)=>({id,name,place_index:index,lng,lat:30.25,status:'verified',coordinate_system:'gcj02',source:'合成',selection_status:index===1?'user_confirmed':'assistant_proposal'});
      const data={request_kind:'itinerary',itinerary:{schema_version:1,task_id:'synthetic',task_version:1,
        days:[{day:1,city:'合成城市',requested_places:['合成公园','未匹配站','合成广场'],
          places:[point('a','合成公园',1,120.15),point('b','合成广场',3,120.16)],
          unresolved_places:[{name:'未匹配站',place_index:2,status:'unmatched',candidate_alternatives:[]}],
          legs:[{origin:'a',destination:'b',status:'verified',routes:[{type:'公交',distance_km:2,duration_min:12,polyline:'120.15,30.25;120.16,30.25'}]}]}]}};
      addMessage('assistant','公开合成行程',[],[],[],data);
    });
    const card=page.locator('.itinerary-card').last();
    await card.getByRole('button',{name:'补充该站名称'}).waitFor();
    assert.equal(await card.locator('.itinerary-map').count(),0);
    await card.getByRole('button',{name:'补充该站名称'}).click();
    assert.equal(await page.locator('#message-input').inputValue(),'第1天第2站改为：');
    await page.evaluate(()=>{
      const places=['a','b'].map((id,i)=>({id,place_index:i+1,name:'地点'+id,status:'verified',selection_status:'user_confirmed',lng:120.15+i*.01,lat:30.25,coordinate_system:'gcj02'}));
      addMessage('assistant','已选行程',[],[],[],{request_kind:'itinerary',itinerary:{schema_version:1,task_id:'synthetic',task_version:2,
        days:[{day:1,city:'合成城市',requested_places:['地点a','地点b'],places,legs:[{origin:'a',destination:'b',status:'verified',
          routes:[{type:'公交',distance_km:2,duration_min:12,polyline:'120.15,30.25;120.16,30.25'}]}]}]}});
    });
    await card.getByRole('button',{name:'查看这条路线'}).waitFor();
    await card.getByRole('button',{name:'查看这条路线'}).click();
    assert.match(await card.locator('.itinerary-map-focus-status').innerText(),/已在上方地图显示/);
    assert.equal(await card.locator('.itinerary-map').evaluate(el=>el===document.activeElement),true);
    assert((await page.evaluate(()=>document.documentElement.scrollWidth-innerWidth))<=1);
    assert.deepEqual(errors,[]);
    console.log(JSON.stringify({status:'passed',asset_sha:true,ready:true,mobile_route_focus:true,unmatched_entry:true,page_errors:0}));
  }finally{await context.close();await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
