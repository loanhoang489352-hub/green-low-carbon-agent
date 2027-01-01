/*
 * company-panel.js —— 多 Agent「公司化」面板(纯 DOM,无 innerHTML)
 *
 * 事件来源:stream-client.js 的 onItem / onPlan / onApproval / onArtifact,
 * 数据全部由服务端真实状态驱动;本模块不伪造进度、百分比或思考内容。
 */
(function (global) {
    'use strict';

    var TICKET_STATUS = {
        open: '排队中', running: '进行中', blocked: '受阻',
        done: '已完成', failed: '失败', cancelled: '已取消'
    };
    var STEP_STATUS = {
        pending: '待开始', running: '进行中', done: '已完成', blocked: '受阻'
    };
    var APPROVAL_STATUS = {
        requested: '待审批', approved: '已批准', declined: '已拒绝', expired: '已过期'
    };
    var SUMMARY_LIMIT = 200;
    var DEPT_LABELS = { travel: '出行部', energy: '节能部', shared: '共享后台', general: '通用' };
    var ROLE_LABELS = {
        lead: '总控', intake: '资料收集', verify_places: '地点核验', routes: '路线核验',
        carbon_cost: '碳排与费用', reviewer: '方案审校', presenter: '方案呈现',
        estimate: '用量估算', candidates: '行动候选', weekly: '周计划'
    };
    var ARTIFACT_LABELS = { travel_routes: '出行路线', energy_plan: '节能方案' };
    function label(map, key) {
        var value = safeStr(key);
        return map[value] || value || '—';
    }

    function safeStr(value) {
        if (value === null || value === undefined) return '';
        if (typeof value === 'string') return value;
        if (typeof value === 'number' || typeof value === 'boolean') return String(value);
        return '';
    }

    function safeArr(value) {
        return Array.isArray(value) ? value : [];
    }

    function truncate(text, limit) {
        var str = safeStr(text);
        if (str.length <= limit) return str;
        return str.slice(0, limit) + '…';
    }

    function parseTime(value) {
        if (typeof value === 'number' && isFinite(value)) return value;
        if (typeof value === 'string' && value) {
            var ms = Date.parse(value);
            if (!isNaN(ms)) return ms;
        }
        return null;
    }

    function formatElapsed(ms) {
        if (typeof ms !== 'number' || !isFinite(ms) || ms < 0) return '';
        if (ms < 1000) return Math.round(ms) + 'ms';
        var seconds = ms / 1000;
        if (seconds < 60) return seconds.toFixed(1) + 's';
        var minutes = Math.floor(seconds / 60);
        var rest = Math.round(seconds - minutes * 60);
        return minutes + 'm' + (rest < 10 ? '0' : '') + rest + 's';
    }

    function ticketElapsed(item, now) {
        if (typeof item.elapsed_ms === 'number' && isFinite(item.elapsed_ms) && item.elapsed_ms >= 0) {
            return formatElapsed(item.elapsed_ms);
        }
        var start = parseTime(item.started_at);
        var end = parseTime(item.finished_at);
        if (start !== null && end !== null) return formatElapsed(Math.max(0, end - start));
        if (start !== null && item.status === 'running') return formatElapsed(Math.max(0, now - start));
        return '';
    }

    function create(options) {
        var opts = options || {};
        var doc = global.document;
        var onApprove = typeof opts.onApprove === 'function' ? opts.onApprove : function () {};
        var onDecline = typeof opts.onDecline === 'function' ? opts.onDecline : function () {};
        var onClose = typeof opts.onClose === 'function' ? opts.onClose : function () {};
        var onDetailsToggle = typeof opts.onDetailsToggle === 'function' ? opts.onDetailsToggle : null;

        var state = {
            plan: null,
            planDepartment: '',
            items: new Map(),
            approvals: new Map(),
            artifacts: new Map(),
            approvalSeq: 0,
            artifactSeq: 0
        };

        function make(tag, className, testId, text) {
            var node = doc.createElement(tag);
            if (className) node.setAttribute('class', className);
            if (testId) node.setAttribute('data-testid', testId);
            if (text !== undefined && text !== null) node.textContent = String(text);
            return node;
        }

        function clear(node) {
            while (node.firstChild) node.removeChild(node.firstChild);
        }

        /* ---------- 骨架 ---------- */
        var root = make('section', 'company-panel');
        root.setAttribute('aria-label', '多 Agent 协作面板');

        var statusBar = make('div', 'company-status-bar', 'company-status');
        var statusDept = make('span', 'company-status-dept');
        var statusRunning = make('span', 'company-status-running');
        statusBar.appendChild(statusDept);
        statusBar.appendChild(statusRunning);
        var closeBtn = make('button', 'company-close', 'company-close', '×');
        closeBtn.setAttribute('type', 'button');
        closeBtn.setAttribute('aria-label', '关闭协作面板');
        closeBtn.addEventListener('click', function () {
            root.hidden = true;
            try { onClose(); } catch (_) { /* 关闭回调异常不影响面板 */ }
        });
        statusBar.appendChild(closeBtn);

        var planSection = make('div', 'company-section company-plan');
        var planTitle = make('h3', 'company-section-title', null, '计划');
        var planList = make('ol', 'company-plan-rail');
        planSection.appendChild(planTitle);
        planSection.appendChild(planList);

        var ticketsSection = make('div', 'company-section company-tickets');
        var ticketsTitle = make('h3', 'company-section-title', null, '任务票');
        var ticketsList = make('div', 'company-ticket-tree');
        ticketsSection.appendChild(ticketsTitle);
        ticketsSection.appendChild(ticketsList);

        var approvalsSection = make('div', 'company-section company-approvals');
        var approvalsTitle = make('h3', 'company-section-title', null, '审批');
        var approvalsList = make('div', 'company-approval-list');
        approvalsSection.appendChild(approvalsTitle);
        approvalsSection.appendChild(approvalsList);

        var artifactsSection = make('div', 'company-section company-artifacts');
        var artifactsTitle = make('h3', 'company-section-title', null, '产物');
        var artifactsList = make('ul', 'company-artifact-list');
        artifactsSection.appendChild(artifactsTitle);
        artifactsSection.appendChild(artifactsList);

        root.appendChild(statusBar);
        root.appendChild(planSection);
        root.appendChild(ticketsSection);
        root.appendChild(approvalsSection);
        root.appendChild(artifactsSection);
        planSection.hidden = true;
        ticketsSection.hidden = true;
        approvalsSection.hidden = true;
        artifactsSection.hidden = true;

        /* ---------- 状态条 ---------- */
        function renderStatus() {
            var dept = state.planDepartment;
            if (!dept && state.items.size) {
                var last = null;
                state.items.forEach(function (item) { last = item; });
                dept = last ? safeStr(last.department) : '';
            }
            var running = 0;
            state.items.forEach(function (item) {
                if (item && item.status === 'running') running += 1;
            });
            statusDept.textContent = '当前部门：' + label(DEPT_LABELS, dept);
            statusRunning.textContent = '运行中 ' + running + ' 票';
            root.setAttribute('data-running', String(running));
        }

        /* ---------- 计划轨 ---------- */
        function renderPlan() {
            clear(planList);
            var plan = state.plan;
            if (!plan) { planSection.hidden = true; return; }
            var steps = safeArr(plan.steps);
            planSection.hidden = steps.length === 0;
            for (var i = 0; i < steps.length; i++) {
                var step = steps[i] && typeof steps[i] === 'object' ? steps[i] : {};
                var status = safeStr(step.status) || 'pending';
                var li = make('li', 'company-plan-step', 'plan-step');
                li.setAttribute('data-status', status);
                var name = make('span', 'plan-step-title', null, safeStr(step.title) || '未命名步骤');
                var label = make('span', 'plan-step-status', null, STEP_STATUS[status] || status);
                li.appendChild(name);
                li.appendChild(label);
                planList.appendChild(li);
            }
            root.setAttribute('data-plan-version', safeStr(plan.version));
        }

        /* ---------- 票树 ---------- */
        function buildTicket(item) {
            var status = safeStr(item.status) || 'open';
            var details = make('details', 'company-ticket', 'ticket-row');
            details.setAttribute('data-status', status);
            details.setAttribute('data-ticket-id', safeStr(item.ticket_id));
            if (item.parent_id) details.setAttribute('data-parent-id', safeStr(item.parent_id));

            var head = make('summary', 'company-ticket-head');
            head.appendChild(make('span', 'ticket-role', null, label(ROLE_LABELS, item.role) || '未命名角色'));
            head.appendChild(make('span', 'ticket-status', null, TICKET_STATUS[status] || status));
            var elapsed = ticketElapsed(item || {}, Date.now());
            if (elapsed) head.appendChild(make('span', 'ticket-elapsed', null, elapsed));
            var evidenceCount = safeArr(item.evidence_refs).length;
            var artifactCount = safeArr(item.artifact_refs).length;
            head.appendChild(make('span', 'ticket-counts',
                null, '证据 ' + evidenceCount + ' · 产物 ' + artifactCount));
            details.appendChild(head);

            var body = make('div', 'company-ticket-body');
            var summaryText = truncate(item.summary, SUMMARY_LIMIT);
            body.appendChild(make('p', 'ticket-summary', 'ticket-summary', summaryText || '（暂无摘要）'));
            var err = item.error && typeof item.error === 'object' ? item.error : null;
            if (err) {
                var errText = (safeStr(err.code) ? '[' + safeStr(err.code) + '] ' : '') + safeStr(err.message);
                if (errText) body.appendChild(make('p', 'ticket-error', 'ticket-error', errText));
            }
            details.appendChild(body);
            if (onDetailsToggle) {
                details.addEventListener('toggle', function () {
                    onDetailsToggle(item, !!details.open);
                });
            }
            return details;
        }

        function renderTickets() {
            clear(ticketsList);
            var groups = new Map();
            state.items.forEach(function (item) {
                var dept = safeStr(item.department) || '未分组';
                if (!groups.has(dept)) groups.set(dept, []);
                groups.get(dept).push(item);
            });
            groups.forEach(function (list, dept) {
                var group = make('div', 'company-dept-group');
                group.setAttribute('data-department', dept);
                group.appendChild(make('h4', 'company-dept-name', 'ticket-department', label(DEPT_LABELS, dept)));
                for (var i = 0; i < list.length; i++) {
                    group.appendChild(buildTicket(list[i]));
                }
                ticketsList.appendChild(group);
            });
            ticketsSection.hidden = state.items.size === 0;
            root.setAttribute('data-ticket-count', String(state.items.size));
        }

        /* ---------- 审批卡 ---------- */
        function buildApproval(approval, key) {
            var status = safeStr(approval.status) || 'requested';
            var card = make('div', 'company-approval-card', 'approval-card');
            card.setAttribute('data-status', status);
            card.setAttribute('data-approval-id', key);

            var head = make('div', 'approval-head');
            head.appendChild(make('span', 'approval-action', null, safeStr(approval.action) || '操作'));
            head.appendChild(make('span', 'approval-status', null, APPROVAL_STATUS[status] || status));
            card.appendChild(head);

            var meta = make('dl', 'approval-meta');
            var rows = [
                ['目标', safeStr(approval.target)],
                ['数据范围', safeStr(approval.data_scope)],
                ['有效期', safeStr(approval.expires_at)]
            ];
            for (var i = 0; i < rows.length; i++) {
                if (!rows[i][1]) continue;
                meta.appendChild(make('dt', null, null, rows[i][0]));
                meta.appendChild(make('dd', null, null, rows[i][1]));
            }
            card.appendChild(meta);

            if (status === 'requested') {
                var actions = make('div', 'approval-actions');
                var approveBtn = make('button', 'approval-btn approval-approve', 'approve-btn', '批准');
                approveBtn.setAttribute('type', 'button');
                var declineBtn = make('button', 'approval-btn approval-decline', 'decline-btn', '拒绝');
                declineBtn.setAttribute('type', 'button');
                var decided = false;
                function decide(kind) {
                    if (decided) return;
                    decided = true;
                    approveBtn.disabled = true;
                    declineBtn.disabled = true;
                    card.setAttribute('data-decided', kind);
                    try {
                        if (kind === 'approve') onApprove(approval);
                        else onDecline(approval);
                    } catch (_) { /* 回调异常不影响面板 */ }
                }
                approveBtn.addEventListener('click', function () { decide('approve'); });
                declineBtn.addEventListener('click', function () { decide('decline'); });
                actions.appendChild(approveBtn);
                actions.appendChild(declineBtn);
                card.appendChild(actions);
            }
            return card;
        }

        function renderApprovals() {
            clear(approvalsList);
            state.approvals.forEach(function (entry, key) {
                approvalsList.appendChild(buildApproval(entry, key));
            });
            approvalsSection.hidden = state.approvals.size === 0;
        }

        /* ---------- 产物区 ---------- */
        function renderArtifacts() {
            clear(artifactsList);
            state.artifacts.forEach(function (artifact, key) {
                var li = make('li', 'company-artifact', 'artifact-row');
                li.setAttribute('data-artifact-id', key);
                li.appendChild(make('span', 'artifact-id', null, safeStr(artifact.artifact_id) || '未命名产物'));
                li.appendChild(make('span', 'artifact-type', null, label(ARTIFACT_LABELS, artifact.type)));
                var version = safeStr(artifact.version);
                if (version) li.appendChild(make('span', 'artifact-version', null, 'v' + version));
                var ref = safeStr(artifact.ref);
                if (ref) li.appendChild(make('span', 'artifact-ref', null, ref));
                var sha = safeStr(artifact.sha256);
                if (sha) {
                    var shaNode = make('span', 'artifact-sha', null, sha);
                    shaNode.setAttribute('title', sha);
                    li.appendChild(shaNode);
                }
                artifactsList.appendChild(li);
            });
            artifactsSection.hidden = state.artifacts.size === 0;
            root.setAttribute('data-artifact-count', String(state.artifacts.size));
        }

        /* ---------- 对外 API ---------- */
        function updatePlan(plan) {
            try {
                if (!plan || typeof plan !== 'object') return;
                state.plan = plan;
                if (plan.department !== undefined && plan.department !== null) {
                    state.planDepartment = safeStr(plan.department);
                }
                renderPlan();
                renderStatus();
            } catch (_) { /* 单条畸形事件不得破坏面板 */ }
        }

        function updateItem(item) {
            try {
                if (!item || typeof item !== 'object') return;
                var id = safeStr(item.ticket_id);
                if (!id) return;
                state.items.set(id, item);
                renderTickets();
                renderStatus();
            } catch (_) {}
        }

        function addApproval(approval) {
            try {
                if (!approval || typeof approval !== 'object') return;
                var id = safeStr(approval.approval_id);
                if (!id) id = '__anon_' + (++state.approvalSeq);
                state.approvals.set(id, approval);
                renderApprovals();
            } catch (_) {}
        }

        function addArtifact(artifact) {
            try {
                if (!artifact || typeof artifact !== 'object') return;
                var id = safeStr(artifact.artifact_id);
                if (!id) id = '__anon_' + (++state.artifactSeq);
                else if (artifact.version !== undefined && artifact.version !== null && artifact.version !== '') {
                    id = id + '@' + safeStr(artifact.version);
                }
                state.artifacts.set(id, artifact);
                renderArtifacts();
            } catch (_) {}
        }

        function close() {
            root.hidden = true;
            try { onClose(); } catch (_) {}
        }

        function reset() {
            state.plan = null;
            state.planDepartment = '';
            state.items.clear();
            state.approvals.clear();
            state.artifacts.clear();
            try {
                renderPlan();
                renderTickets();
                renderApprovals();
                renderArtifacts();
                renderStatus();
                root.removeAttribute('data-plan-version');
                root.removeAttribute('data-ticket-count');
                root.removeAttribute('data-artifact-count');
            } catch (_) {}
        }

        reset();

        return {
            element: root,
            updatePlan: updatePlan,
            updateItem: updateItem,
            addApproval: addApproval,
            addArtifact: addArtifact,
            reset: reset,
            close: close
        };
    }

    function mount(container, options) {
        var controller = create(options);
        if (container && typeof container.appendChild === 'function') {
            container.appendChild(controller.element);
        }
        return controller;
    }

    global.CompanyPanel = { create: create, mount: mount };
})(window);
