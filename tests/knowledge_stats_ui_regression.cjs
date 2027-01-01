const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const html = fs.readFileSync(process.argv[2] || path.join(__dirname, '../web/index.html'), 'utf8');
for (const match of html.matchAll(/^[ \t]*<script\b[^>]*>([\s\S]*?)<\/script>/gmi)) new vm.Script(match[1]);
const code = ['knowledgeStatsView', 'loadKnowledgeStats'].map(name => html.match(
    new RegExp(`^        (?:async )?function ${name}\\([^]*?^        }`, 'm'))[0]).join('\n');
function setup() {
    const el = {textContent: '', style: {}}, subtitle = {textContent: ''};
    const timeouts = new Map(), intervals = new Map(), calls = [];
    let next = 1, clock = 0;
    const ctx = vm.createContext({knowledgeStatsInFlight: false, knowledgeStatsRetryTimer: null,
        AbortController,
        performance: {now: () => clock}, console: {error() {}},
        document: {getElementById: id => id === 'doc-count' ? el : subtitle},
        setTimeout: (fn, delay) => {const id = next++; timeouts.set(id, {fn, delay}); return id;},
        clearTimeout: id => timeouts.delete(id),
        setInterval: fn => {const id = next++; intervals.set(id, fn); return id;},
        clearInterval: id => intervals.delete(id),
        fetch: async (url, options) => {
            calls.push({url, options});
            return {ok: true, status: 200, json: async () => ({rag_enabled: true, knowledge_base_files: 44,
                rag_stats: {vector_store_count: 763, bm25_doc_count: 763}})};
        }
    });
    vm.runInContext(code, ctx);
    return {ctx, el, subtitle, timeouts, intervals, calls, advance: ms => {clock += ms;}};
}
(async () => {
    let checks = 0;
    {
        const s = setup();
        await s.ctx.loadKnowledgeStats();
        assert.equal(s.el.textContent, '763');
        assert.ok(s.subtitle.textContent.includes('RAG 已加载'));
        assert.ok(s.el.title.includes('BM25 索引 763'));
        assert.equal(s.timeouts.size + s.intervals.size, 0);
        assert.equal(s.calls[0].options.cache, 'no-store'); checks++;
    }
    {
        const s = setup();
        let resolve;
        s.ctx.fetch = () => new Promise(done => {resolve = done;});
        const pending = s.ctx.loadKnowledgeStats();
        assert.equal(s.el.textContent, '加载中');
        s.advance(12000); [...s.intervals.values()][0]();
        assert.ok(s.subtitle.textContent.includes('12 秒'));
        await s.ctx.loadKnowledgeStats(); // Ignore overlapping automatic/manual calls.
        resolve({ok: true, json: async () => ({total_documents: 44, knowledge_base_files: 44})});
        await pending; assert.equal(s.intervals.size, 0); checks++;
    }
    for (const failure of ['http', 'network', 'invalid']) {
        const s = setup(), goodFetch = s.ctx.fetch;
        s.ctx.fetch = async () => {
            if (failure === 'network') throw new Error('connection closed');
            return {ok: failure !== 'http', status: 503, json: async () => ({code: 'INTERNAL'})};
        };
        await s.ctx.loadKnowledgeStats();
        assert.equal(s.el.textContent, '?');
        const retry = [...s.timeouts.values()][0];
        assert.equal(retry.delay, 2000);
        s.ctx.fetch = goodFetch; await retry.fn();
        assert.equal(s.el.textContent, '763'); assert.equal(s.timeouts.size, 0); checks++;
    }
    {
        const s = setup();
        s.ctx.fetch = (_url, options) => new Promise((_resolve, reject) => {
            options.signal.addEventListener('abort', () => reject(new Error('aborted')));
        });
        const pending = s.ctx.loadKnowledgeStats();
        const deadline = [...s.timeouts.values()].find(x => x.delay === 12000);
        assert(deadline, 'knowledge stats must have a twelve-second deadline');
        deadline.fn(); await pending;
        assert.equal(s.el.textContent, '?');
        assert.ok(s.subtitle.textContent.includes('知识统计请求超时'));
        assert.equal(s.intervals.size, 0);
        assert.equal([...s.timeouts.values()].filter(x => x.delay === 2000).length, 1);
        checks++;
    }
    {
        const s = setup();
        s.ctx.fetch = async (_url, options) => ({ok: true, status: 200,
            json: () => new Promise((_resolve, reject) =>
                options.signal.addEventListener('abort', () => reject(new Error('body incomplete'))))});
        const pending = s.ctx.loadKnowledgeStats();
        await new Promise(resolve => setImmediate(resolve));
        [...s.timeouts.values()].find(x => x.delay === 12000).fn();
        await pending;
        assert.equal(s.el.textContent, '?');
        assert.ok(s.subtitle.textContent.includes('知识统计请求超时'));
        assert.equal(s.intervals.size, 0);
        checks++;
    }
    {
        const s = setup();
        s.ctx.fetch = async () => ({ok: true, json: async () => ({rag_enabled: true, knowledge_base_files: 44,
            rag_stats: {vector_store_count: 0, bm25_doc_count: 0}})});
        await s.ctx.loadKnowledgeStats();
        assert.equal(s.el.textContent, '加载中'); assert.equal(s.timeouts.size, 1);
        await s.ctx.loadKnowledgeStats(8);
        assert.equal(s.timeouts.size, 0); assert.ok(s.subtitle.textContent.includes('点击知识条目')); checks++;
    }
    {
        const s = setup();
        const view = s.ctx.knowledgeStatsView({rag_enabled: false, total_documents: 0});
        assert.equal(view.total, 0); assert.equal(view.pending, false);
        assert.throws(() => s.ctx.knowledgeStatsView([]));
        assert.throws(() => s.ctx.knowledgeStatsView({code: 'INTERNAL'})); checks++;
    }
    console.log(`PASS: ${checks} knowledge statistics UI scenarios; inline scripts compile.`);
})().catch(error => {console.error(error); process.exitCode = 1;});
