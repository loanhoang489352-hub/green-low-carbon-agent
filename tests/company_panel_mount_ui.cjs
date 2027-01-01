/*
 * company_panel_mount_ui.cjs —— 首页挂载多 Agent 面板的静态校验 + 审批诚实性校验
 * 不依赖浏览器:静态解析 web/index.html + Node vm 执行 web/company-panel.js。
 */
'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const html = fs.readFileSync(path.join(__dirname, '../web/index.html'), 'utf8');

function testStaticMount() {
    // 1) 样式与脚本引用
    assert.ok(html.includes('/company-panel.css?v=20261221.1'), 'index.html must link company-panel.css');
    assert.ok(html.includes('/company-panel.js?v=20261221.1'), 'index.html must load company-panel.js');
    assert.ok(/<link\s+rel="stylesheet"\s+href="\/company-panel\.css\?v=20261221\.1">/.test(html),
        'stylesheet link tag present');
    const streamPos = html.indexOf('<script src="/stream-client.js?v=');
    const panelPos = html.indexOf('<script src="/company-panel.js?v=20261221.1"></script>');
    assert.ok(streamPos > -1 && panelPos > -1, 'stream-client.js and company-panel.js tags present');
    assert.ok(panelPos > streamPos, 'company-panel.js must come after stream-client.js');

    // 2) 容器(默认隐藏)
    assert.ok(/<div\s+id="company-panel"\s+class="company-panel-host"\s+hidden><\/div>/.test(html),
        'hidden #company-panel host container present');

    // 3) 主聊天 createRun 选项(带 onDelta/appendDelta 与 onTrace/appendLiveTrace 的那一处)
    const callToken = 'window.StreamClient.createRun({';
    let cursor = 0, mainBlock = null;
    while ((cursor = html.indexOf(callToken, cursor)) !== -1) {
        const tail = html.slice(cursor, cursor + 4000);
        if (tail.includes('onDelta: appendDelta') && tail.includes('onTrace: appendLiveTrace')) {
            const end = tail.indexOf('turnStreamRun = _activeStreamRun');
            assert.ok(end > -1, 'main createRun block end marker found');
            mainBlock = tail.slice(0, end);
            break;
        }
        cursor += callToken.length;
    }
    assert.ok(mainBlock, 'main chat createRun block found');
    for (const [cb, method] of [
        ['onItem', 'updateItem'], ['onPlan', 'updatePlan'],
        ['onApproval', 'addApproval'], ['onArtifact', 'addArtifact']
    ]) {
        assert.ok(new RegExp(cb + ':\\s*\\(?\\w+\\)?\\s*=>\\s*_companyView\\(\\)\\?\\.' + method + '\\(').test(mainBlock)
            || new RegExp(cb + ':[^,\\n]*' + method).test(mainBlock),
            'main createRun has ' + cb + ' -> ' + method);
    }
    assert.ok(mainBlock.includes('_companyView'), 'callbacks go through _companyView');

    // _companyView 惰性创建并引用 window.CompanyPanel,挂在 #company-panel
    const viewStart = html.indexOf('function _companyView()');
    assert.ok(viewStart > -1, '_companyView defined');
    const viewBody = html.slice(viewStart, viewStart + 1200);
    assert.ok(viewBody.includes('window.CompanyPanel'), '_companyView references window.CompanyPanel');
    assert.ok(viewBody.includes('CompanyPanel.create'), '_companyView creates controller');
    assert.ok(viewBody.includes("getElementById('company-panel')"), '_companyView mounts into #company-panel');
    assert.ok(/if\s*\(!host\)|if\s*\(host\)/.test(viewBody), 'mount handles missing host');
    assert.ok(viewBody.includes('host.hidden = false'), 'panel shown only when controller created');

    // 清理:新对话 / 打开历史 / 重置身份 均调用 _resetCompanyPanel
    const resetBodyStart = html.indexOf('function _resetCompanyPanel()');
    assert.ok(resetBodyStart > -1, '_resetCompanyPanel defined');
    const resetBody = html.slice(resetBodyStart, resetBodyStart + 400);
    assert.ok(resetBody.includes('_companyCtrl.reset()'), 'reset clears controller state');
    assert.ok(resetBody.includes('host.hidden = true'), 'reset hides host');
    const resetCalls = (html.match(/_resetCompanyPanel\(\);/g) || []).length;
    assert.ok(resetCalls >= 3, 'cleanup hooks call _resetCompanyPanel in new/open/reset paths (got ' + resetCalls + ')');
}

/* ---------------- fake DOM(仅 company-panel.js 所需) ---------------- */
class FakeNode {
    constructor(tag, doc) {
        this.tagName = String(tag).toUpperCase();
        this.ownerDocument = doc;
        this.attributes = Object.create(null);
        this.childNodes = [];
        this.parentNode = null;
        this.listeners = Object.create(null);
        this._text = '';
        this.disabled = false;
        this.open = false;
    }
    get firstChild() { return this.childNodes[0] || null; }
    set textContent(value) {
        this.childNodes = [];
        this._text = value === null || value === undefined ? '' : String(value);
    }
    get textContent() {
        if (this.childNodes.length) return this.childNodes.map(c => c.textContent).join('');
        return this._text;
    }
    set innerHTML(_value) { throw new Error('innerHTML must not be used'); }
    setAttribute(name, value) {
        this.attributes[name] = String(value);
        if (name === 'open') this.open = true;
    }
    removeAttribute(name) { delete this.attributes[name]; if (name === 'open') this.open = false; }
    getAttribute(name) { return name in this.attributes ? this.attributes[name] : null; }
    hasAttribute(name) { return name in this.attributes; }
    appendChild(child) {
        if (child.parentNode) child.parentNode.removeChild(child);
        child.parentNode = this;
        this.childNodes.push(child);
        return child;
    }
    removeChild(child) {
        const idx = this.childNodes.indexOf(child);
        if (idx >= 0) this.childNodes.splice(idx, 1);
        child.parentNode = null;
        return child;
    }
    addEventListener(type, fn) { (this.listeners[type] = this.listeners[type] || []).push(fn); }
    dispatchEvent(type) { for (const fn of this.listeners[type] || []) fn({ type, target: this }); }
    click() { if (this.disabled) return; this.dispatchEvent('click'); }
    walk(out = []) { out.push(this); for (const c of this.childNodes) c.walk(out); return out; }
    findAll(testId) { return this.walk().filter(n => n.getAttribute('data-testid') === testId); }
    find(testId) { return this.findAll(testId)[0] || null; }
}

function testHonestApproval() {
    const doc = { createElement: tag => new FakeNode(tag, doc) };
    let fetchCalls = 0;
    const box = {
        console, document: doc, setTimeout, clearTimeout,
        fetch: () => { fetchCalls++; throw new Error('panel must not call fetch'); },
        dispatchEvent: () => { throw new Error('panel must not dispatch directly'); }
    };
    box.window = box;
    vm.runInNewContext(fs.readFileSync(path.join(__dirname, '../web/company-panel.js'), 'utf8'), box);
    assert.ok(box.CompanyPanel && typeof box.CompanyPanel.create === 'function', 'CompanyPanel.create available');
    const calls = { approve: [], decline: [] };
    const ctrl = box.CompanyPanel.create({
        onApprove: a => calls.approve.push(a),
        onDecline: a => calls.decline.push(a)
    });
    ctrl.addApproval({
        approval_id: 'ap1', action: 'send_email', target: '张三', data_scope: 'profile',
        status: 'requested', expires_at: '2026-12-21T12:00:00Z'
    });
    const card = ctrl.element.find('approval-card');
    assert.ok(card, 'approval card rendered');
    const approveBtn = card.find('approve-btn');
    const declineBtn = card.find('decline-btn');
    assert.ok(approveBtn && declineBtn, 'approve/decline buttons rendered');

    // 点击前:待审批
    assert.ok(card.textContent.includes('待审批'), 'requested status label honest');
    approveBtn.click();
    assert.equal(calls.approve.length, 1, 'onApprove invoked once');
    assert.equal(approveBtn.disabled, true, 'approve button disabled after click');
    assert.equal(declineBtn.disabled, true, 'decline button disabled after click');

    // 点击后:界面不得宣称服务端已批准
    const afterText = card.textContent + ' ' + approveBtn.textContent;
    assert.ok(!/已批准/.test(afterText), 'clicked card must not claim server-approved');
    assert.ok(!/服务端[^，。]*已(批准|确认)/.test(afterText), 'no fake server confirmation wording');
    assert.ok(!/已提交|已生效|审批通过/.test(afterText), 'no fabricated submission/effect claim');
    assert.equal(fetchCalls, 0, 'no fake API call on approval click');

    // 服务端驱动的终态仍可显示(已批准来自 approval.status,而非前端自造)
    ctrl.addApproval({ approval_id: 'ap2', action: 'act', target: 't', data_scope: 'd', status: 'approved', expires_at: '' });
    const doneCard = ctrl.element.findAll('approval-card').find(n => n.getAttribute('data-approval-id') === 'ap2');
    assert.ok(doneCard && doneCard.textContent.includes('已批准'), 'server terminal status still rendered');
    assert.equal(doneCard.find('approve-btn'), null, 'terminal approval has no buttons');
}

try {
    testStaticMount();
    console.log('PASS index.html company panel static mount');
    testHonestApproval();
    console.log('PASS company panel honest approval wording');
    console.log('PASS company panel mount UI');
} catch (error) {
    console.error(error);
    process.exitCode = 1;
}
