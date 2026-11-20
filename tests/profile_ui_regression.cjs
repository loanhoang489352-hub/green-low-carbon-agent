const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const html = fs.readFileSync(path.join(__dirname, '../web/index.html'), 'utf8');
const names = ['escapeHtml', 'getAuthHeaders', 'loadProfile', 'renderHouseholdProfileFields', 'getKnowledgeLevelText',
    'getCommunicationStyleText', 'getInterestName', 'getSuggestionStrategy'];
const code = names.map(name => html.match(new RegExp(`^        (?:async )?function ${name}\\([^]*?^        }`, 'm'))[0]).join('\n');
function setup(context) {
    const element = { innerHTML: '', dataset: {} }, requests = [];
    const ctx = vm.createContext({ sessionId: 'session-a', userId: 'synthetic', isRegistered: true,
        identityEpoch: 0, profileRequestVersion: 0, profileRevision: null,
        console: { log() {}, error() {} }, document: { getElementById: () => element },
        renderProfileGuestGate() { element.innerHTML = 'guest'; },
        renderProfileSkeleton() { element.innerHTML = 'skeleton'; },
        renderProfileEmpty() { element.innerHTML = 'empty'; },
        fetch: async (url, options) => {
            requests.push({ url, options });
            return { ok: true, status: 200, json: async () => ({context}) };
        }
    });
    vm.runInContext(code, ctx);
    return { ctx, element, requests };
}
(async () => {
    const { ctx, element, requests } = setup({basic_info_summary: '新用户',
        household_summary: {summary: '5人家庭；重庆；设备：冰箱；月电费 300 元。历史资料待核对。<script>'},
        primary_interests: ['low_carbon_travel']});
    await ctx.loadProfile();
    assert.equal(requests[0].options.headers.Authorization, 'Bearer session-a');
    assert.ok(element.innerHTML.includes('家庭节能画像') && element.innerHTML.includes('5人家庭'));
    assert.ok(element.innerHTML.includes('历史资料待核对') && element.innerHTML.includes('低碳出行'));
    assert.ok(element.innerHTML.includes('基础信息未填写') && !element.innerHTML.includes('新用户'));
    assert.ok(element.innerHTML.includes('&lt;script&gt;') && !element.innerHTML.includes('<script>'));
    const legacy = setup({basic_info_summary: '北京'});
    await legacy.ctx.loadProfile();
    assert.ok(legacy.element.innerHTML.includes('尚未填写家庭信息'));
    const changed = setup({});
    let resolve;
    changed.ctx.fetch = () => new Promise(done => { resolve = done; });
    const pending = changed.ctx.loadProfile();
    changed.ctx.sessionId = 'session-b';
    resolve({ok: true, status: 200, json: async () => ({context: {household_summary: {summary: '旧账号'}}})});
    await pending;
    assert.equal(changed.element.innerHTML, '');
    console.log('PASS: household profile display, authenticated request, provenance, escaping, legacy response and account switch.');
})().catch(error => {console.error(error); process.exitCode = 1;});
