const {chromium}=require('playwright'), assert=require('node:assert/strict'),fs=require('fs');
(async()=>{
 const b=await chromium.launch({channel:'msedge',headless:true});
 try{
 const index=fs.readFileSync('web/index.html','utf8');
 const p=await b.newPage();
 await p.setContent('<textarea id="message-input"></textarea>');
 await p.addScriptTag({content:'let _isSending=false;function sendMessage(){}function mountInlineTravelForm(x){document.body.append(x)}function closeTravelForm(){document.querySelector("form").parentElement.remove()}'+index.slice(index.indexOf('function openTravelForm('),index.indexOf('function needsTravelForm('))});
 for(const tour of [false,true]){
   await p.evaluate(()=>openTravelForm());
   await p.fill('[name=origin]','北京');
   await p.fill('[name=destination]','上海');
   if(tour) await p.selectOption('[name=purpose]','tour');
   await p.click('button[type=submit]');
   assert.equal(await p.inputValue('textarea'),tour?'从北京到上海旅游，请规划低碳行程。':'从北京到上海怎么走？请规划低碳出行。');
 }
 console.log('PASS default and opted-in tour');
 } finally {await b.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
