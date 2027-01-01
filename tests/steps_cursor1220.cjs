const assert = require('node:assert/strict'), fs = require('fs'), vm = require('vm');
const ctx = {AbortController,DOMException,TextDecoder,setTimeout,clearTimeout};
ctx.window = ctx;
vm.runInNewContext(fs.readFileSync(require.resolve('../web/stream-client.js'),'utf8'),ctx);
const run = ctx.StreamClient.createRun({resumeStreamId:'run'});
const send = n => run._handle({id:String(n),event:'delta',data:JSON.stringify({text:String(n)})});
send(1);
assert.throws(()=>send(3),e=>e.sequenceGap);
assert.equal(run.lastSeq,1);
send(1);send(2);send(3);
assert.equal(run.partialText,'123');
run._handle({id:'4',event:'result',data:'{"message":"123"}'});
send(5);
assert.equal(run.partialText,'123');
console.log('PASS continuous cursor, replay and terminal fence');
(async()=>{
 const urls=[];
 const r=ctx.StreamClient.createRun({resumeStreamId:'kept', mode:'poll'});
 ctx.fetch=async url=>{
    urls.push(url);
    return {ok:true,headers:{get:()=> 'application/json'},json:async()=>url.endsWith('/kept')
      ? {stream_id:'kept',status:'done',result:{message:'verified'}}
      : {events:[{seq:18,type:'delta',data:{text:'tail'}}],cursor:18,status:'running'}};
 };
 await r._consume();
 assert.equal(r.result.message,'verified');
 assert.equal(r.partialText,'');
 assert.equal(urls.length,2);
 console.log('PASS pruned stream uses authoritative result');
})().catch(e=>{console.error(e);process.exitCode=1});
