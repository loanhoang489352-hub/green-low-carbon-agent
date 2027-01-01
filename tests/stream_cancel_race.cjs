const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const box = { console, TextDecoder, AbortController, DOMException, setTimeout, clearTimeout };
box.window = box;
let releaseCreate;
let rejectCreate;
let cancels = 0;
box.fetch = (url, init) => {
    if (url === '/api/runs') {
        return new Promise((resolve, reject) => {
            releaseCreate = () => resolve({ ok: true, json: async () => ({ stream_id: 'run-1' }) });
            rejectCreate = reject;
            if (init.signal) init.signal.addEventListener('abort', () => reject(new DOMException('Aborted', 'AbortError')), { once: true });
        });
    }
    if (url === '/api/runs/run-1/cancel') {
        cancels++;
        return Promise.resolve({ ok: true });
    }
    throw new Error('Unexpected request: ' + url);
};
vm.runInNewContext(fs.readFileSync(path.join(__dirname, '../web/stream-client.js'), 'utf8'), box);
async function main() {
    const controller = new AbortController();
    const run = box.StreamClient.createRun({ message: 'test', clientRunId: 'test-id', signal: controller.signal });
    const rejected = assert.rejects(run.execute(), { name: 'AbortError' });
    controller.abort();
    await run.cancel();
    await rejected;
    releaseCreate();
    await new Promise(resolve => setTimeout(resolve, 20));
    assert.equal(cancels, 1, 'late create response must trigger cancellation');
    console.log('PASS late create cancellation');
    const normalController = new AbortController();
    const normal = box.StreamClient.createRun({ message: 'test', clientRunId: 'normal', signal: normalController.signal });
    const normalStarted = normal._start();
    releaseCreate();
    await normalStarted;
    assert.equal(normal.streamId, 'run-1');
    assert.equal(cancels, 1, 'normal creation must not cancel');
    const noSignal = box.StreamClient.createRun({ message: 'test', clientRunId: 'no-signal' });
    const pending = noSignal._start();
    await noSignal.cancel();
    releaseCreate();
    await assert.rejects(pending, { name: 'AbortError' });
    assert.equal(cancels, 2, 'cancel during creation without a signal must cancel the late run');
    console.log('PASS normal and no-signal creation');
    const failController = new AbortController();
    const failing = box.StreamClient.createRun({ message: 'test', clientRunId: 'failure', signal: failController.signal });
    const aborted = assert.rejects(failing.execute(), { name: 'AbortError' });
    failController.abort();
    await failing.cancel();
    await aborted;
    rejectCreate(new Error('network failure'));
    await new Promise(resolve => setTimeout(resolve, 20));
    assert.equal(cancels, 2, 'failed creation cannot be cancelled by stream id');
    console.log('PASS late create failure');
}
main().catch(error => { console.error(error); process.exitCode = 1; });