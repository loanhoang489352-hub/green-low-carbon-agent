const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const html = fs.readFileSync(require('node:path').join(__dirname, '../web/index.html'), 'utf8');
const names = ['escapeHtml', 'traceDetailText', 'traceDurationText', 'traceRowContent'];
const globals = names.map(name => html.match(new RegExp(`^        function ${name}\\([^]*?^        }`, 'm'))[0]).join('\n');
const append = html.match(/^                function appendLiveTrace\([^]*?^                }/m)[0];
const rows = [], map = new Map();
const ctx = vm.createContext({ liveTraceRows: map,
    liveTraceBox: { querySelector: () => ({ appendChild: row => rows.push(row) }) },
    document: { createElement: () => ({ innerHTML: '' }) } });
vm.runInContext(globals + '\n' + append, ctx);
ctx.appendLiveTrace({ id: 0, step: 'llm', label: '生成回答', status: 'running' });
assert.equal(rows.length, 1);
assert.ok(rows[0].innerHTML.includes('进行中'));
ctx.appendLiveTrace({ id: 0, step: 'llm', label: '生成回答', status: 'done', detail: { summary: '已生成回答。' } });
assert.equal(rows.length, 1);
assert.ok(rows[0].innerHTML.includes('已完成'));
assert.ok(!rows[0].innerHTML.includes('进行中'));
const rendered = ctx.traceRowContent({ step: 'intent', label: '<script>', status: 'done',
    detail: { summary: '根据已有画像制定方案', domain: 'energy', act: 'plan' } });
assert.ok(!rendered.includes('<script>'));
assert.ok(!rendered.includes('domain:'));
assert.ok(rendered.includes('根据已有画像制定方案'));
assert.equal(ctx.traceDurationText({duration_ms: 1234, timing_kind: 'span'}), '耗时 1.23 秒');
assert.equal(ctx.traceDurationText({duration_ms: 0, timing_kind: 'event'}), '事件记录 <1 毫秒');
assert.equal(ctx.traceDurationText({step: 'done', elapsed_ms: 4567}), '总耗时 4.57 秒');
assert.equal(ctx.traceDurationText({status: 'running', duration_ms: null}), '计时中');
console.log('PASS: live step update, final state, readable detail, HTML escaping.');
