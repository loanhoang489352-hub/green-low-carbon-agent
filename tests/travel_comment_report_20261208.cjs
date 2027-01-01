const assert=require('node:assert/strict');
const {build}=require('../skills/low-carbon-travel/assets/report.js');
const data={request_kind:'itinerary',destination_city:'合成城',reading:{status:'found',search_url:'https://www.bing.com/search?q=test',results:[
  {title:'合成城绿色游记',url:'https://example.org/trip',source:'example.org'},
  {title:'<script>alert(1)</script>',url:'javascript:alert(1)',source:'bad'}]},
  itinerary:{days:[{day:1,city:'合成城',places:[{id:'one',name:'甲地',place_index:1,status:'verified'},
    {id:'two',name:'乙地',place_index:2,status:'verified'}],legs:[{origin:'one',destination:'two',status:'not_loaded',routes:[]}],
    unresolved_places:[{name:'第三站',place_index:3,status:'unmatched'}]}],
    hotels:[{name:'合成酒店',address:'合成地址',status:'verified',search_scope:'confirmed_stop_nearby',straight_line_km:0.4}]}};
const report=build(data).html;
for(const phrase of ['住宿候选','合成酒店','绿色行动','一次性','相关阅读','合成城绿色游记','地点顺序示意','道路未核验'])
  assert.ok(report.includes(phrase),phrase);
assert.ok(report.includes('stroke-dasharray'));
assert.ok(!report.includes('href="javascript:'));
assert.ok(!report.includes('<script>alert(1)</script>'));
assert.ok(report.includes('https://example.org/trip'));
const empty=build({request_kind:'itinerary',destination_city:'合成城',itinerary:{days:[data.itinerary.days[0]]}}).html;
assert.ok(empty.includes('本轮未取得可核验的住宿候选'));
assert.ok(empty.includes('本轮没有可核验的相关帖子'));
console.log(JSON.stringify({passed:2}));
