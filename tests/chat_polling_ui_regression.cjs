const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const html = fs.readFileSync(path.join(__dirname, '../web/index.html'), 'utf8');
for (const match of html.matchAll(/^[ \t]*<script\b[^>]*>([\s\S]*?)<\/script>/gmi)) new vm.Script(match[1]);
const code = ['chatResponseOrError', 'getChatTransport', 'pollChatJob'].map(name => html.match(
    new RegExp(`^        (?:async )?function ${name}\\([^]*?^        }`, 'm'))[0]).join('\n');
function setup(replies) {
    const calls = [], delays = [], trace = [];
    let clears = 0;
    const context = vm.createContext({
        _chatTransport: null, DOMException, AbortController,
        clearAuthSession() {clears++;}, renderGuestStatus() {},
        getAuthHeaders: () => ({Authorization: 'Bearer synthetic-token'}),
        setTimeout: (fn, ms) => {delays.push(ms); queueMicrotask(fn); return 1;}, clearTimeout() {},
        fetch: async (url, options) => {
            calls.push({url, options});
            const reply = replies.shift();
            if (!reply) throw new Error('Unexpected request');
            if (reply instanceof Error) throw reply;
            return {ok: (reply.status || 200) < 400, status: reply.status || 200, json: async () => reply.data};
        }
    });
    vm.runInContext(code, context);
    return {context, calls, delays, trace, signal: new AbortController().signal, get clears() {return clears;}};
}
const id = 'synthetic-job-123456789';
const running = cursor => ({data: {status: 'running', cursor, events: [{id: 0, status: 'running', duration_ms: null}]}});
const done = {data: {status: 'done', cursor: 2, events: [{id: 0, status: 'done', duration_ms: 1234}], result: {message: 'answer', conversation_id: 'synthetic'}}};
(async () => {
    let checks = 0;
    {
        const s = setup([{data: {transport: 'polling'}}]);
        assert.equal(await s.context.getChatTransport(s.signal), 'polling');
        assert.equal(await s.context.getChatTransport(s.signal), 'polling');
        assert.equal(s.calls.length, 1); assert.equal(s.calls[0].options.cache, 'no-store'); checks++;
    }
    {
        const s = setup([{status: 404, data: {message: 'older local server'}}]);
        assert.equal(await s.context.getChatTransport(s.signal), 'sse');
        assert.equal(s.calls.length, 1); assert.ok(s.calls.every(c => c.options.method !== 'POST')); checks++;
    }
    {
        const s = setup([{status: 503, data: {message: 'temporarily unavailable'}}]);
        await assert.rejects(s.context.getChatTransport(s.signal), /temporarily unavailable/);
        assert.equal(s.calls.length, 1); assert.ok(s.calls.every(c => c.options.method !== 'POST')); checks++;
    }
    {
        const s = setup([{status: 202, data: {job_id: id}}, running(1), done]);
        const answer = await s.context.pollChatJob({message: 'question'}, s.signal, entry => s.trace.push(entry));
        assert.equal(answer.message, 'answer');
        assert.equal(s.calls.filter(c => c.options.method === 'POST').length, 1);
        assert.equal(s.calls[1].url, `/api/chat/jobs/${id}?after=0`);
        assert.equal(s.calls[2].url, `/api/chat/jobs/${id}?after=1`);
        assert.equal(s.calls[2].options.headers.Authorization, 'Bearer synthetic-token');
        assert.deepEqual(s.delays, [1500]);
        assert.equal(s.trace[0].duration_ms, null); assert.equal(s.trace[1].duration_ms, 1234); checks++;
    }
    {
        const s = setup([{status: 202, data: {job_id: id}}, new Error('Failed to fetch'), done]);
        let failure;
        try {await s.context.pollChatJob({message: 'question'}, s.signal, () => {});} catch (error) {failure = error;}
        assert.equal(failure.chatJobId, id); assert.equal(failure.chatSubmitted, true);
        assert.equal((await s.context.pollChatJob({}, s.signal, () => {}, failure.chatJobId)).message, 'answer');
        assert.equal(s.calls.filter(c => c.options.method === 'POST').length, 1); checks++;
    }
    {
        const s = setup([new Error('submission connection closed')]);
        let failure;
        try {await s.context.pollChatJob({message: 'question'}, s.signal, () => {});} catch (error) {failure = error;}
        assert.equal(failure.chatSubmitted, true); assert.equal(failure.chatJobId, undefined);
        assert.equal(s.calls.length, 1); checks++;
    }
    {
        const s = setup([{data: {status: 'failed', cursor: 1, events: [], error: {message: '本轮回答未能完成。'}}}]);
        let failure;
        try {await s.context.pollChatJob({}, s.signal, () => {}, id);} catch (error) {failure = error;}
        assert.equal(failure.jobFailed, true); assert.equal(failure.chatJobId, undefined);
        assert.equal(s.calls.filter(c => c.options.method === 'POST').length, 0); checks++;
    }
    {
        const s = setup([{status: 404, data: {error: {message: '本轮处理记录不存在或已过期。'}}}]);
        let failure;
        try {await s.context.pollChatJob({}, s.signal, () => {}, id);} catch (error) {failure = error;}
        assert.equal(failure.httpStatus, 404); assert.equal(failure.chatJobId, undefined);
        assert.equal(s.calls.length, 1); checks++;
    }
    {
        const s = setup([{status: 401, data: {}}]);
        let failure;
        try {await s.context.pollChatJob({}, s.signal, () => {}, id);} catch (error) {failure = error;}
        assert.equal(failure.authRequired, true); assert.equal(failure.chatJobId, id); assert.equal(s.clears, 1); checks++;
    }
    {
        const s = setup([{data: {status: 'running', cursor: -1, events: []}}]);
        await assert.rejects(s.context.pollChatJob({}, s.signal, () => {}, id), /数据暂不可用/);
        assert.equal(s.calls.length, 1); checks++;
    }
    assert.ok(html.includes("sendMessage(message, error.chatJobId || null)"));
    assert.ok(html.includes("if (!error.chatSubmitted || error.chatJobId)"));
    console.log(`PASS: ${checks} polling chat UI scenarios; inline scripts compile.`);
})().catch(error => {console.error(error); process.exitCode = 1;});
