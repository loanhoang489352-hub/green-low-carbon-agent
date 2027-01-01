const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const client = fs.readFileSync(require.resolve('../web/stream-client.js'), 'utf8');

function fixture(status, retry, acceptAt = 2, code = 'DEPENDENCY_DOWN') {
    const requests = [], delays = [], statuses = [];
    const controller = new AbortController();
    const box = {AbortController, DOMException, clearTimeout,
        setTimeout(resolve, delay) { delays.push(delay); queueMicrotask(resolve); },
        async fetch(url, init) {
            requests.push({url, body: init.body});
            if (requests.length === acceptAt) {
                return {ok: true, json: async () => ({stream_id: 'accepted'})};
            }
            return {ok: false, status, headers: {get: () => retry},
                json: async () => ({error: {code}})};
        }
    };
    box.window = box;
    vm.runInNewContext(client, box);
    const run = box.StreamClient.createRun({message: 'test', clientRunId: 'fixed',
        signal: controller.signal, onStatus: s => statuses.push(s.status)});
    return {run, requests, delays, controller, statuses};
}

(async () => {
    const f = fixture(503, '2', 3);
    await f.run._start();
    assert.equal(f.run.streamId, 'accepted');
    assert.deepEqual(f.statuses, ['busy', 'busy']);
    assert.equal(f.requests.length, 3);
    assert.equal(new Set(f.requests.map(r => r.body)).size, 1);
    assert.equal(JSON.parse(f.requests[0].body).client_run_id, 'fixed');
    assert.ok(f.delays.length === 2 && f.delays.every(ms => ms >= 2000 && ms < 2400));
    const busy = fixture(503, '2', 4);
    await assert.rejects(busy.run._start(), {httpStatus: 503});
    assert.equal(busy.requests.length, 3);
    for (const [status, retry, code] of [[429,'2'],[401,'2'],[503,'2','OTHER'],[503,null],[503,'90'],[503,'-2']]) {
        const denied = fixture(status, retry, 2, code);
        await assert.rejects(denied.run._start(), {httpStatus: status});
        assert.equal(denied.requests.length, 1);
    }
    for (const cancel of [f => f.controller.abort(), f => f.run.cancel()]) {
        const stop = fixture(503,'2');
        stop.run.onStatus = () => cancel(stop);
        await assert.rejects(stop.run._start(), {name: 'AbortError'});
        assert.equal(stop.requests.length, 1);
    }
    const race = fixture(503, '2', 1);
    const pending = race.run._start();
    await race.run.cancel();
    await assert.rejects(pending, {name: 'AbortError'});
    assert.equal(race.requests[1].url, '/api/runs/accepted/cancel');
    console.log('PASS admission retry, idempotency, explicit denial, abort and late acknowledgement');
})().catch(err => {console.error(err); process.exitCode = 1;});

