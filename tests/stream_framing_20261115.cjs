const assert=require('node:assert/strict'),fs=require('fs'),vm=require('vm'),path=require('path');
const root=process.env.STREAM_SOURCE_ROOT||path.resolve(__dirname,'..');const box={console,TextDecoder,AbortController,DOMException,setTimeout,clearTimeout};box.window=box;vm.runInNewContext(fs.readFileSync(path.join(root,'web/stream-client.js'),'utf8'),box);
const api=box.StreamClient||box.GreenStream||box.GreenAgentStream;assert(api,'export');const parse=api.parseSSE;let passed=0;
function check(name,fn){fn();passed++;console.log('PASS '+name);}
for(const eol of ['\n','\r\n','\r'])check('frames '+JSON.stringify(eol),()=>{const r=parse('id: 1'+eol+'event: delta'+eol+'data: {"text":"中"}'+eol+eol,true);assert.equal(r.events.length,1);assert.equal(r.events[0].event,'delta');assert.equal(JSON.parse(r.events[0].data).text,'中');assert.equal(r.rest,'');});
check('CRLF single lines not event separators',()=>assert.equal(parse('event: delta\r\ndata: {"text":"x"}\r\n').events.length,0));
check('every network character split',()=>{const text='id: 2\r\nevent: delta\r\ndata: {"text":"中文"}\r\n\r\nid: 3\revent: result\rdata: {}\r\r';let rest='',events=[];for(const c of text){const r=parse(rest+c);events.push(...r.events);rest=r.rest;}events.push(...parse(rest,true).events);assert.equal(events.length,2);assert.equal(events[1].event,'result');});
check('comments and multiline data',()=>{const r=parse(': beat\r\n\r\nevent: delta\rdata: one\rdata: two\r\r',true);assert.equal(r.events.length,1);assert.equal(r.events[0].data,'one\ntwo');});
check('unfinished last event not invented',()=>assert.equal(parse('event: result\ndata: {}',true).events.length,0));
check('BOM and empty data',()=>{const r=parse('\ufeffevent: delta\ndata:\n\n');assert.equal(r.events[0].event,'delta');assert.equal(r.events[0].data,'');});
check('LF existing multiple and rest',()=>{const r=parse('data: 1\n\ndata: 2\n\ndata: 3');assert.equal(r.events.length,2);assert.equal(r.rest,'data: 3');});
(async()=>{
 const run=api.createRun({onDelta:text=>received.push(text)}),received=[];
 const bytes=new TextEncoder().encode('id: 1\r\nevent: delta\r\ndata: {"text":"中文"}\r\n\r\nid: 1\nevent: delta\ndata: {"text":"中文"}\n\nid: 2\revent: result\rdata: {"message":"中文"}\r\r');let cursor=0;
 await run._readSSE({body:{getReader:()=>({read:async()=>cursor<bytes.length?{done:false,value:bytes.slice(cursor,cursor+++1)}:{done:true}})}});
 assert.equal(received.join(''),'中文');assert.equal(run.status,'done');assert.equal(run.result.message,'中文');passed++;console.log('PASS UTF8 byte split, EOF CR framing and duplicate replay');
 console.log(JSON.stringify({passed}));
})().catch(e=>{console.error(e);process.exitCode=1;});
