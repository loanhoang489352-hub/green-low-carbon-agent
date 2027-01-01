// Run the actual inline health indicator with synthetic HTTP; no browser/network.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const htmlPath = process.argv[2] || path.join(__dirname, '../web/index.html');
const html = fs.readFileSync(htmlPath, 'utf8').replace(/\r\n/g, '\n');
const begin = html.indexOf('\n        // 检查服务器连接\n');
const end = html.indexOf('        // 当前位置是可选功能', begin);
assert(begin >= 0 && end > begin, 'actual connection block must exist');
const source = html.slice(begin, end);
const healthy = {ok: true, health: {status: 'ok'}};
const response = (status, body = healthy) => ({
    ok: status >= 200 && status < 300, status, json: async () => body,
});
const flush = () => new Promise(resolve => setImmediate(resolve));

function runtime(fetchImpl) {
    const status = {className: '', title: ''}, text = {textContent: ''};
    const timers = new Map(), intervals = [], events = new Map(), calls = [];
    let timerId = 0, now = 100000;
    const document = {visibilityState: 'visible',
        getElementById: id => id === 'connection-status' ? status : text,
        addEventListener: (name, fn) => events.set(name, fn)};
    const sandbox = {document, AbortController, Date: {now: () => now},
        console: {error() {}, warn() {}},
        setTimeout: (fn, ms) => { timers.set(++timerId, {fn, ms}); return timerId; },
        clearTimeout: id => timers.delete(id),
        setInterval: (fn, ms) => {intervals.push({fn, ms});},
        fetch: (...args) => {calls.push(args); return fetchImpl(...args);}};
    vm.createContext(sandbox);
    vm.runInContext(source, sandbox);
    return {sandbox, status, text, timers, intervals, events, calls, document,
        advance: ms => {now += ms;}, check: () => sandbox.checkConnection()};
}

const cases = [];
function test(name, fn) {cases.push({name, fn});}
test('healthy JSON connects and clears timeout', async () => {
    const ui = runtime(async () => response(200)); await flush();
    assert.equal(ui.text.textContent, '服务已连接');
    assert(ui.status.className.includes('status-connected'));
    assert.equal(ui.timers.size, 0);
});
for (const [name, status, body, expected] of [
    ['degraded is visible', 200, {ok:true, health:{status:'degraded'}}, '部分功能暂不可用'],
    ['down JSON stays unavailable', 200, {ok:false, health:{status:'down'}}, '服务暂不可用'],
    ['rate limit is not a broken connection', 429, {}, '请求过于频繁'],
    ['access block is explicit', 403, {}, '访问被拦截'],
    ['server down is explicit', 503, {}, '服务暂不可用'],
    ['other HTTP failures retain code', 502, {}, '服务检查失败（HTTP 502）'],
    ['unknown success body cannot connect', 200, {}, '服务状态无法确认'],
    ['ok flag required', 200, {health:{status:'ok'}}, '服务状态无法确认'],
    ['unknown health status cannot connect', 200, {ok:true,health:{status:'unknown'}}, '服务状态无法确认'],
]) test(name, async () => {
    const ui=runtime(async () => response(status, body)); await flush();
    assert.equal(ui.text.textContent, expected);
    assert(!ui.status.className.includes('status-connected'));
    if (status >= 400) assert(ui.status.title.includes(String(status)));
});
test('HTML/challenge or invalid JSON cannot connect', async () => {
    const ui=runtime(async () => ({ok:true,status:200,json:async()=>{throw new SyntaxError('private body');}}));
    await flush(); assert.equal(ui.text.textContent, '服务状态无法确认');
    assert(!ui.status.title.includes('private body'));
});
test('network rejection remains distinct', async () => {
    const ui=runtime(async () => {throw new TypeError('private network details');});
    await flush(); assert.equal(ui.text.textContent, '网络连接失败');
    assert(!ui.status.title.includes('private network details'));
    assert.equal(ui.timers.size, 0);
});
test('timeout aborts real in-flight signal and allows recovery', async () => {
    let first=true;
    const ui=runtime((url, options) => {
        if (!first) return Promise.resolve(response(200));
        first=false;
        return new Promise((resolve,reject) => options?.signal?.addEventListener('abort', () => {
            const error=new Error('aborted'); error.name='AbortError'; reject(error);
        }));
    });
    const timer=[...ui.timers.values()].find(x=>x.ms===10000);
    assert(timer, 'a bounded health request must have a timeout');
    timer.fn(); await flush();
    assert(ui.calls[0][1].signal.aborted);
    assert.equal(ui.text.textContent, '连接检查超时');
    await ui.check(); await flush(); assert.equal(ui.text.textContent, '服务已连接');
    assert.equal(ui.timers.size, 0);
});
test('slow health probe uses successful readiness without claiming full health', async () => {
    const ui=runtime((url, options) => url === '/api/ready'
        ? Promise.resolve({ok:true,status:200,json:async()=>({ready:true})})
        : new Promise((_resolve,reject) => options.signal.addEventListener('abort',()=>reject(new Error('aborted')))));
    const timer=[...ui.timers.values()].find(x=>x.ms===10000);
    timer.fn(); await flush(); await flush();
    assert.equal(ui.calls[1][0],'/api/ready');
    assert.equal(ui.calls[1][1].cache,'no-store');
    assert.equal(ui.text.textContent,'服务可连接 · 健康检查较慢');
    assert(ui.status.className.includes('status-connected'));
    assert.equal(ui.timers.size,0);
});
test('overlapping checks share one request', async () => {
    let resolve;
    const ui=runtime(() => new Promise(done => {resolve=done;}));
    ui.check(); ui.check();
    assert.equal(ui.calls.length, 1);
    resolve(response(200)); await flush();
    assert.equal(ui.text.textContent, '服务已连接');
});
test('failed check recovers on the original periodic check', async () => {
    let n=0; const ui=runtime(async()=>response(n++===0?503:200)); await flush();
    assert.equal(ui.text.textContent, '服务暂不可用');
    assert.equal(ui.intervals.length, 1); assert.equal(ui.intervals[0].ms, 30000);
    ui.intervals[0].fn(); await flush(); assert.equal(ui.text.textContent, '服务已连接');
});
test('restored tab refreshes stale status without rapid duplicate checks', async () => {
    const ui=runtime(async()=>response(200)); await flush();
    const listener=ui.events.get('visibilitychange'); assert(listener);
    listener(); await flush(); assert.equal(ui.calls.length,1);
    ui.advance(30001); ui.document.visibilityState='hidden'; listener(); await flush();
    assert.equal(ui.calls.length,1);
    ui.document.visibilityState='visible'; listener(); await flush();
    assert.equal(ui.calls.length,2);
});
test('health request bypasses caches without changing endpoint', async () => {
    const ui=runtime(async()=>response(200)); await flush();
    assert.equal(ui.calls[0][0],'/api/health'); assert.equal(ui.calls[0][1]?.cache,'no-store');
});
test('all inline JavaScript compiles', () => {
    let count=0;
    const documentSource = html.replace(/<!--[\s\S]*?-->/g, '');
    for (const match of documentSource.matchAll(/^[ \t]*<script\b([^>]*)>([\s\S]*?)<\/script>/gmi)) {
        if (/\bsrc\s*=|\btype\s*=\s*["'](?:application\/ld\+json|application\/json)/i.test(match[1])) continue;
        new vm.Script(match[2], {filename:`inline-${++count}.js`});
    }
    assert(count>0);
});
(async () => {
    const results=[];
    for(const {name,fn} of cases) {
        try {await fn(); results.push({name,passed:true});}
        catch(error) {results.push({name,passed:false,error:error.message});}
    }
    const failed=results.filter(x=>!x.passed).length;
    process.stdout.write(JSON.stringify({file:htmlPath,total:results.length,passed:results.length-failed,failed,results},null,2)+'\n');
    process.exitCode=failed?1:0;
})();
