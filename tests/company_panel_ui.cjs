/*
 * company_panel_ui.cjs —— 前端多 Agent 面板 + stream-client 新事件回调测试
 * 不依赖浏览器:Node vm + 轻量 fake DOM。
 */
'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

/* ---------------- fake DOM ---------------- */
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
        this.unsafeHtml = false;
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
    set innerHTML(_value) {
        this.unsafeHtml = true;
        throw new Error('innerHTML must not be used');
    }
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
    addEventListener(type, fn) {
        (this.listeners[type] = this.listeners[type] || []).push(fn);
    }
    dispatchEvent(type) {
        for (const fn of this.listeners[type] || []) fn({ type, target: this });
    }
    click() {
        if (this.disabled) return;
        this.dispatchEvent('click');
    }
    walk(out = []) {
        out.push(this);
        for (const c of this.childNodes) c.walk(out);
        return out;
    }
    findAll(testId) { return this.walk().filter(n => n.getAttribute('data-testid') === testId); }
    find(testId) { return this.findAll(testId)[0] || null; }
    hasClass(name) { return (this.getAttribute('class') || '').split(/\s+/).includes(name); }
}

function makeDocument() {
    const doc = { created: [] };
    doc.createElement = tag => { const n = new FakeNode(tag, doc); doc.created.push(n); return n; };
    return doc;
}

/* ---------------- 载入 stream-client ---------------- */
const streamBox = { console, TextDecoder, AbortController, DOMException, setTimeout, clearTimeout };
streamBox.window = streamBox;
vm.runInNewContext(fs.readFileSync(path.join(__dirname, '../web/stream-client.js'), 'utf8'), streamBox);

function testStreamClient() {
    const got = { item: [], plan: [], approval: [], artifact: [] };
    const run = streamBox.StreamClient.createRun({
        onItem: d => got.item.push(d),
        onPlan: d => got.plan.push(d),
        onApproval: d => got.approval.push(d),
        onArtifact: d => got.artifact.push(d)
    });
    const feed = (id, event, data) => run._handle({ id, event, data: JSON.stringify(data) });
    feed(1, 'item', { ticket_id: 't1', status: 'running' });
    feed(2, 'plan', { version: 1, department: 'research', steps: [] });
    feed(3, 'approval', { approval_id: 'a1', status: 'requested' });
    feed(4, 'artifact', { artifact_id: 'f1', type: 'md', version: 1, ref: 'artifacts/f1.md', status: 'ready' });
    assert.equal(got.item.length, 1);
    assert.equal(got.item[0].ticket_id, 't1');
    assert.equal(got.plan.length, 1);
    assert.equal(got.plan[0].department, 'research');
    assert.equal(got.approval.length, 1);
    assert.equal(got.approval[0].approval_id, 'a1');
    assert.equal(got.artifact.length, 1);
    assert.equal(got.artifact[0].ref, 'artifacts/f1.md');

    // seq 去重:重复的 seq 不再触发回调
    feed(4, 'item', { ticket_id: 'dup' });
    feed(2, 'plan', { version: 2, steps: [] });
    assert.equal(got.item.length, 1, 'duplicate seq must be dropped');
    assert.equal(got.plan.length, 1, 'older seq must be dropped');
    assert.equal(run.lastSeq, 4);

    // 默认 no-op:不传回调也不报错
    const bare = streamBox.StreamClient.createRun({});
    bare._handle({ id: 1, event: 'item', data: '{}' });
    bare._handle({ id: 2, event: 'plan', data: '{}' });
    bare._handle({ id: 3, event: 'approval', data: '{}' });
    bare._handle({ id: 4, event: 'artifact', data: '{}' });
    assert.equal(bare.lastSeq, 4);

    // terminal 后事件不再回调
    feed(5, 'result', { message: 'ok' });
    assert.equal(run.terminal, true);
    feed(6, 'item', { ticket_id: 'late' });
    assert.equal(got.item.length, 1, 'no callbacks after terminal');
}

/* ---------------- 载入 company-panel ---------------- */
function loadPanel() {
    const doc = makeDocument();
    const box = { console, document: doc, setTimeout, clearTimeout };
    box.window = box;
    vm.runInNewContext(fs.readFileSync(path.join(__dirname, '../web/company-panel.js'), 'utf8'), box);
    return { panel: box.CompanyPanel, doc };
}

function testPanel() {
    const { panel, doc } = loadPanel();

    // 1) updatePlan 渲染步骤
    const approved = [];
    const declined = [];
    const ctrl = panel.create({
        onApprove: a => approved.push(a),
        onDecline: a => declined.push(a)
    });
    assert.equal(ctrl.element.tagName, 'SECTION');
    assert.ok(ctrl.element.hasClass('company-panel'));
    ctrl.updatePlan({
        version: 2, department: 'research',
        steps: [
            { id: 's1', title: '检索政策', status: 'done' },
            { id: 's2', title: '核对数据', status: 'running' },
            { id: 's3', title: '写初稿', status: 'blocked' },
            { id: 's4', title: '终审', status: 'pending' }
        ]
    });
    let steps = ctrl.element.findAll('plan-step');
    assert.equal(steps.length, 4);
    assert.equal(steps[0].getAttribute('data-status'), 'done');
    assert.ok(steps[0].textContent.includes('检索政策'));
    assert.ok(steps[0].textContent.includes('已完成'));
    assert.ok(steps[1].textContent.includes('进行中'));
    assert.ok(steps[2].textContent.includes('受阻'));
    assert.ok(steps[3].textContent.includes('待开始'));
    assert.ok(!/%/.test(steps.map(s => s.textContent).join('')), 'no fake percentages');
    const status = ctrl.element.find('company-status');
    assert.ok(status && status.textContent.includes('research'));

    // 2) updateItem 同 ticket_id 幂等更新
    const longSummary = 'x'.repeat(260);
    ctrl.updateItem({
        ticket_id: 't1', parent_id: null, department: 'research', role: '政策检索员',
        status: 'running', version: 1, started_at: '2026-12-21T10:00:00Z', finished_at: null,
        elapsed_ms: 1500, summary: longSummary, evidence_refs: ['e1', 'e2'], artifact_refs: ['a1'], error: null
    });
    ctrl.updateItem({
        ticket_id: 't2', parent_id: 't1', department: 'research', role: '数据核对员',
        status: 'running', version: 1, started_at: '2026-12-21T10:00:01Z', finished_at: null,
        elapsed_ms: 500, summary: '核对中', evidence_refs: [], artifact_refs: [], error: null
    });
    assert.equal(ctrl.element.findAll('ticket-row').length, 2);
    assert.ok(ctrl.element.find('company-status').textContent.includes('运行中 2'),
        'status bar counts running tickets');
    const firstRow = ctrl.element.findAll('ticket-row')[0];
    assert.ok(firstRow.find('ticket-summary').textContent.length <= 201, 'summary truncated to 200');
    assert.ok(firstRow.textContent.includes('证据 2'));
    assert.ok(firstRow.textContent.includes('产物 1'));

    ctrl.updateItem({
        ticket_id: 't1', department: 'research', role: '政策检索员',
        status: 'done', version: 2, started_at: '2026-12-21T10:00:00Z',
        finished_at: '2026-12-21T10:00:03Z', elapsed_ms: 3000,
        summary: '完成', evidence_refs: ['e1', 'e2', 'e3'], artifact_refs: ['a1'], error: null
    });
    const rows = ctrl.element.findAll('ticket-row');
    assert.equal(rows.length, 2, 'same ticket_id must update in place, not duplicate');
    assert.equal(rows[0].getAttribute('data-ticket-id'), 't1');
    assert.equal(rows[0].getAttribute('data-status'), 'done');
    assert.ok(rows[0].find('ticket-summary').textContent === '完成');
    assert.ok(rows[0].textContent.includes('证据 3'));
    assert.ok(ctrl.element.find('company-status').textContent.includes('运行中 1'));

    // 失败/受阻单独样式属性
    ctrl.updateItem({ ticket_id: 't2', department: 'research', role: '数据核对员', status: 'failed',
        summary: '失败', evidence_refs: [], artifact_refs: [], error: { code: 'E_TIMEOUT', message: '超时' } });
    assert.equal(ctrl.element.findAll('ticket-row')[1].getAttribute('data-status'), 'failed');
    assert.ok(ctrl.element.findAll('ticket-row')[1].textContent.includes('超时'));

    // 3) 审批:点击批准 → 回调 + 按钮禁用
    ctrl.addApproval({
        approval_id: 'ap1', action: 'send_email', target: '张三', data_scope: 'profile',
        status: 'requested', expires_at: '2026-12-21T12:00:00Z'
    });
    let card = ctrl.element.find('approval-card');
    assert.ok(card);
    assert.ok(card.textContent.includes('send_email'));
    assert.ok(card.textContent.includes('张三'));
    assert.ok(card.textContent.includes('profile'));
    let approveBtn = card.find('approve-btn');
    let declineBtn = card.find('decline-btn');
    assert.ok(approveBtn && declineBtn);
    approveBtn.click();
    assert.equal(approved.length, 1);
    assert.equal(approved[0].approval_id, 'ap1');
    assert.equal(approveBtn.disabled, true);
    assert.equal(declineBtn.disabled, true);
    approveBtn.click();
    declineBtn.click();
    assert.equal(approved.length, 1, 'disabled/decided approval ignores repeats');
    assert.equal(declined.length, 0);

    // 拒绝路径
    ctrl.addApproval({ approval_id: 'ap2', action: 'delete', target: 'x', data_scope: 'y',
        status: 'requested', expires_at: '' });
    const card2 = ctrl.element.findAll('approval-card')[1];
    card2.find('decline-btn').click();
    assert.equal(declined.length, 1);
    assert.equal(declined[0].approval_id, 'ap2');
    assert.equal(card2.find('decline-btn').disabled, true);
    assert.equal(card2.find('approve-btn').disabled, true);

    // 终态审批不渲染按钮
    for (const [id, st, label] of [['ap3', 'approved', '已批准'], ['ap4', 'declined', '已拒绝'], ['ap5', 'expired', '已过期']]) {
        ctrl.addApproval({ approval_id: id, action: 'act', target: 't', data_scope: 'd', status: st, expires_at: '' });
        const c = ctrl.element.findAll('approval-card').find(n => n.getAttribute('data-approval-id') === id);
        assert.ok(c, 'card exists for ' + id);
        assert.equal(c.find('approve-btn'), null, 'no approve button for ' + st);
        assert.equal(c.find('decline-btn'), null, 'no decline button for ' + st);
        assert.ok(c.textContent.includes(label));
    }

    // 4) 产物
    ctrl.addArtifact({ artifact_id: 'art1', type: 'report', version: 3, ref: 'artifacts/report.md', sha256: 'abc123', status: 'ready' });
    const arts = ctrl.element.findAll('artifact-row');
    assert.equal(arts.length, 1);
    assert.ok(arts[0].textContent.includes('art1'));
    assert.ok(arts[0].textContent.includes('report'));
    assert.ok(arts[0].textContent.includes('v3'));
    assert.ok(arts[0].textContent.includes('artifacts/report.md'));

    // 5) 畸形 / 缺失字段不抛错
    assert.doesNotThrow(() => {
        ctrl.updatePlan(null); ctrl.updatePlan(undefined); ctrl.updatePlan({}); ctrl.updatePlan({ steps: 'x' });
        ctrl.updateItem(null); ctrl.updateItem({}); ctrl.updateItem({ ticket_id: 'bad', evidence_refs: 'nope', artifact_refs: null });
        ctrl.updateItem({ ticket_id: 'bad2', summary: { evil: true }, status: null, department: 42 });
        ctrl.addApproval(null); ctrl.addApproval({}); ctrl.addApproval({ status: 'requested' });
        ctrl.addArtifact(null); ctrl.addArtifact({}); ctrl.addArtifact({ artifact_id: 'z' });
    });
    // 匿名审批(无 approval_id)行为正确
    const anonCards = ctrl.element.findAll('approval-card').filter(c => /^__anon_/.test(c.getAttribute('data-approval-id') || ''));
    assert.equal(anonCards.length, 2);
    assert.ok(anonCards[1].find('approve-btn'));

    // 6) <script> 文本只能作为 textContent,不被当作 HTML 解析
    ctrl.updateItem({
        ticket_id: 'xss', department: '<img src=x onerror=alert(1)>', role: '<script>alert(1)</script>',
        status: 'running', summary: '<script>alert("x")</script>', evidence_refs: [], artifact_refs: []
    });
    const xssRow = ctrl.element.findAll('ticket-row').find(n => n.getAttribute('data-ticket-id') === 'xss');
    assert.ok(xssRow, 'xss row rendered');
    assert.ok(xssRow.textContent.includes('<script>alert("x")</script>'), 'script text kept as literal text');
    assert.equal(xssRow.find('ticket-summary').childNodes.length, 0, 'summary is a text node, no parsed children');
    assert.equal(xssRow.find('ticket-summary').textContent, '<script>alert("x")</script>');
    assert.equal(doc.created.filter(n => n.unsafeHtml).length, 0, 'innerHTML never used');
    assert.equal(ctrl.element.walk().filter(n => n.tagName === 'SCRIPT' || n.tagName === 'IMG').length, 0,
        'no script/img elements created');

    // 7) reset 清空
    ctrl.reset();
    assert.equal(ctrl.element.findAll('plan-step').length, 0);
    assert.equal(ctrl.element.findAll('ticket-row').length, 0);
    assert.equal(ctrl.element.findAll('approval-card').length, 0);
    assert.equal(ctrl.element.findAll('artifact-row').length, 0);
    assert.ok(ctrl.element.find('company-status').textContent.includes('—'));
    assert.ok(ctrl.element.find('company-status').textContent.includes('运行中 0'));
    // reset 后可复用
    ctrl.updatePlan({ version: 1, department: 'writing', steps: [{ id: 's', title: '起草', status: 'pending' }] });
    assert.equal(ctrl.element.findAll('plan-step').length, 1);

    // 8) mount 追加到容器
    const container = doc.createElement('div');
    const mounted = panel.mount(container, {});
    assert.equal(container.childNodes.length, 1);
    assert.equal(container.childNodes[0], mounted.element);
    assert.ok(mounted.element.hasClass('company-panel'));

    // 默认回调 no-op 不抛错
    mounted.addApproval({ approval_id: 'noop', action: 'a', target: 't', data_scope: 'd', status: 'requested', expires_at: '' });
    assert.doesNotThrow(() => mounted.element.find('approve-btn').click());
    assert.equal(mounted.element.find('approve-btn').disabled, true);
}

function testPanelCleanup() {
    const { panel, doc } = loadPanel();
    let closed = 0;
    const ctrl = panel.create({ onClose: () => { closed += 1; } });
    // 空面板不显示任何区段
    assert.equal(ctrl.element.findAll('plan-step').length, 0);
    // 中文部门/角色名
    ctrl.updateItem({ ticket_id: 't1', department: 'travel', role: 'routes', status: 'done', summary: '路线核验', evidence_refs: [], artifact_refs: [] });
    assert.ok(ctrl.element.find('company-status').textContent.includes('出行部'));
    assert.ok(ctrl.element.find('ticket-department').textContent.includes('出行部'));
    assert.ok(ctrl.element.find('ticket-row').textContent.includes('路线核验'));
    // 无计划事件时不出现计划轨文字
    assert.equal(ctrl.element.findAll('plan-step').length, 0);
    // 关闭按钮隐藏并回调
    const closeBtn = ctrl.element.find('company-close');
    assert.ok(closeBtn, 'close button exists');
    closeBtn.click();
    assert.equal(ctrl.element.hidden, true);
    assert.equal(closed, 1);
    ctrl.close();
    assert.equal(closed, 2);
    // reset 清空
    ctrl.reset();
    assert.equal(ctrl.element.findAll('ticket-row').length, 0);
    assert.ok(ctrl.element.find('company-status').textContent.includes('—'));
}

let failed = false;
try {
    testStreamClient();
    console.log('PASS stream-client company events');
    testPanel();
    console.log('PASS company-panel rendering');
    testPanelCleanup();
    console.log('PASS company panel cleanup');
    console.log('PASS company panel UI');
} catch (error) {
    failed = true;
    console.error(error);
    process.exitCode = 1;
}
