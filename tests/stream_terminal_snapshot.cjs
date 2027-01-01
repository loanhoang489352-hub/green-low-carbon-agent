const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const box = { console, TextDecoder, AbortController, DOMException, setTimeout, clearTimeout };
box.window = box;
vm.runInNewContext(fs.readFileSync(path.join(__dirname, '../web/stream-client.js'), 'utf8'), box);
async function main() {
    for (const status of ['done', 'failed', 'cancelled', 'interrupted']) {
        let received = '';
        const paged = box.StreamClient.createRun({ onDelta(piece) { received += piece; } });
        const result = status === 'done' ? { message: 'xyz' } : null;
        let seq = 0;
        for (const text of 'xyz') {
            seq++;
            paged._applySnapshot({ status, cursor: seq, has_more: seq < 3, result,
                events: [{seq, type: 'delta', data: {text}}] });
            assert.equal(paged.terminal, seq === 3);
        }
        assert.equal(received, 'xyz');
        assert.equal(paged.partialText, 'xyz');
        assert.equal(paged.lastSeq, 3);
    }
    const stopped = new AbortController(); stopped.abort();
    const run = box.StreamClient.createRun({ signal: stopped.signal, headers: { 'X-Test': 'yes' } });
    run.streamId = 'run/1';
    let calls = 0, states = [];
    box.fetch = async (url, init) => { calls++; assert.equal(url, '/api/runs/run%2F1'); assert.equal(init.headers['X-Test'], 'yes'); assert.equal(init.signal.aborted, false); const status = states.shift(); if (status === 'network') throw new Error('lost'); return { ok: true, json: async () => ({ stream_id: 'run/1', status }) }; };
    states = ['running', 'cancelled']; calls = 0;
    assert.equal((await run.waitForTerminal({ timeoutMs: 300, intervalMs: 1, maxAttempts: 4 })).status, 'cancelled'); assert.equal(calls, 2);
    for (const status of ['completed', 'failed', 'interrupted']) { states = [status]; assert.equal((await run.waitForTerminal({ timeoutMs: 300, intervalMs: 1, maxAttempts: 2 })).status, status); }
    states = ['network', 'cancelled']; calls = 0;
    assert.equal((await run.waitForTerminal({ timeoutMs: 300, intervalMs: 1, maxAttempts: 3 })).status, 'cancelled'); assert.equal(calls, 2);
    states = ['running', 'running', 'running']; calls = 0;
    assert.equal(await run.waitForTerminal({ timeoutMs: 300, intervalMs: 1, maxAttempts: 2 }), null); assert.equal(calls, 2);
    box.fetch = () => new Promise(() => { });
    const start = Date.now(); assert.equal(await run.waitForTerminal({ timeoutMs: 30, intervalMs: 1, maxAttempts: 2 }), null); assert.ok(Date.now() - start < 500);
    run.streamId = null; calls = 0; box.fetch = () => { calls++; throw new Error('unexpected'); };
    assert.equal(await run.waitForTerminal({ timeoutMs: 30 }), null); assert.equal(calls, 0);
    console.log('PASS bounded terminal snapshot');
}
main().catch(error => { console.error(error); process.exitCode = 1; });