const fs=require('fs'), vm=require('vm'), assert=require('node:assert/strict');
const html=fs.readFileSync('web/index.html','utf8');
const scope={window:{},travelCarbonLabel:()=>''};
vm.runInNewContext(fs.readFileSync('web/travel-map.js','utf8'),scope);
const code=html.slice(html.indexOf('const metric = window.formatTravelMetric'),html.indexOf('const isFocus = i === focusIdx;',html.indexOf('const metric = window.formatTravelMetric')));
const labels=vm.runInNewContext('(r)=>{'+code+'return [dist,dur,cost].join("|")}',scope);
const sample=v=>labels({distance_km:v,duration_min:v,cost_yuan:v});
for(const v of [undefined,null,-1,'',' ','-2',true,false,[],{},NaN,Infinity,'bad','0x3']){
    assert.equal(sample(v),'未知|未知|未知');
    assert.equal(scope.window.formatTravelMetric(v,' 元',1),'未知');
}
assert.equal(sample(0),'0.0km|0min|¥0.0');
assert.equal(sample(' 2.5 '),'2.5km|3min|¥2.5');
console.log('16 metric cases passed');
