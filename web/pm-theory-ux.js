/* PM & Thesis Theory Surface Layer (2027-01-02):
 *  - P0-1: 3-scenario instant re-ranking chips (<50ms) + ScopedBeliefStore toggle
 *  - P0-2: Surfaced '今晚试试 (If-Then)' + '做不到换一个 (TTM step-down)' CTAs
 *  - P0-3: Wallet/time-first hero benefit + collapsible '核算依据' fold
 *  - P1-1: Two-period bill compare + IPMVP honest verification modal (/api/energy/bill-verify)
 *  - P1-2: '我的低碳成长' drawer integrating web/behavior.js + /api/behavior/growth-summary
 */
(function (global) {
    'use strict';

    function authHeaders() {
        var token = '';
        try {
            token = global.localStorage.getItem('green_agent_token')
                || global.localStorage.getItem('auth_token')
                || global.localStorage.getItem('token')
                || '';
        } catch (_) {}
        var h = { 'Content-Type': 'application/json' };
        if (token) h['Authorization'] = 'Bearer ' + token;
        return h;
    }

    function postJson(url, payload) {
        return fetch(url, {
            method: 'POST',
            headers: authHeaders(),
            body: JSON.stringify(payload || {}),
        }).then(function (r) {
            return r.json().catch(function () { return { ok: false }; });
        }).catch(function () {
            return { ok: false, offline: true };
        });
    }

    function el(doc, tag, text, cls) {
        var n = doc.createElement(tag);
        if (text) n.textContent = text;
        if (cls) n.className = cls;
        return n;
    }

    var TRAVEL_PRESETS = [
        { id: 'fastest', label: '⚡ 最快到达', weights: { duration: 0.60, cost: 0.15, carbon: 0.15, weather: 0.10 } },
        { id: 'cheapest', label: '💰 最省钱', weights: { cost: 0.60, duration: 0.15, carbon: 0.15, weather: 0.10 } },
        { id: 'lowest_carbon', label: '🌿 最低碳', weights: { carbon: 0.60, duration: 0.15, cost: 0.15, weather: 0.10 } },
    ];

    var ENERGY_PRESETS = [
        { id: 'comfort', variant: 'easy', label: '❄️ 保舒适', weights: { comfort: 0.55, money: 0.20, carbon: 0.15, effort: 0.10 } },
        { id: 'money', variant: 'money', label: '💰 猛省钱', weights: { money: 0.60, carbon: 0.15, comfort: 0.15, effort: 0.10 } },
        { id: 'easy', variant: 'easy', label: '⚡ 零折腾', weights: { effort: 0.55, comfort: 0.25, money: 0.10, carbon: 0.10 } },
    ];

    function buildScopeTogglePill(doc, domain, targetLabel, targetKey) {
        var wrap = el(doc, 'div', '', 'pm-scope-bar');
        wrap.appendChild(el(doc, 'span', '约束生效范围：' + (targetLabel || '当前偏好'), 'pm-scope-label'));
        var currentScope = 'single_turn';
        var btnSingle = el(doc, 'button', '仅本次生效', 'pm-scope-btn active');
        btnSingle.type = 'button';
        btnSingle.dataset.scopeType = 'single_turn';
        var btnStand = el(doc, 'button', '记为长期习惯', 'pm-scope-btn');
        btnStand.type = 'button';
        btnStand.dataset.scopeType = 'standing';
        var status = el(doc, 'span', '', 'pm-scope-status');

        function setScope(nextScope) {
            currentScope = nextScope;
            btnSingle.classList.toggle('active', currentScope === 'single_turn');
            btnStand.classList.toggle('active', currentScope === 'standing');
            status.textContent = currentScope === 'single_turn' ? '已设为仅本次生效' : '已记为长期习惯';
            postJson('/api/belief/scope-toggle', {
                domain: domain,
                target: targetKey || targetLabel || 'user_preference',
                scope_type: currentScope,
                value: true,
            });
        }
        btnSingle.addEventListener('click', function () { setScope('single_turn'); });
        btnStand.addEventListener('click', function () { setScope('standing'); });
        wrap.appendChild(btnSingle);
        wrap.appendChild(btnStand);
        wrap.appendChild(status);
        return wrap;
    }

    function attachTravelScenarioBar(cardEl, routes) {
        if (!cardEl || cardEl.querySelector('.pm-scenario-bar')) return;
        var doc = cardEl.ownerDocument;
        var listEl = cardEl.querySelector('.travel-card-routes');
        if (!listEl) return;

        var bar = el(doc, 'div', '', 'pm-scenario-bar');
        bar.setAttribute('role', 'group');
        bar.setAttribute('aria-label', '出行场景一键重排');
        var note = el(doc, 'span', '', 'pm-scenario-note');

        TRAVEL_PRESETS.forEach(function (preset, idx) {
            var btn = el(doc, 'button', preset.label, 'pm-scenario-chip' + (idx === 2 ? ' active' : ''));
            btn.type = 'button';
            btn.dataset.scenarioId = preset.id;
            btn.addEventListener('click', function () {
                bar.querySelectorAll('.pm-scenario-chip').forEach(function (b) {
                    b.classList.toggle('active', b === btn);
                });
                var cards = Array.from(listEl.children);
                cards.sort(function (a, b) {
                    var am = Number(a.dataset.durationMin || a.dataset.duration || 999);
                    var bm = Number(b.dataset.durationMin || b.dataset.duration || 999);
                    var ac = Number(a.dataset.costCny || a.dataset.cost || 999);
                    var bc = Number(b.dataset.costCny || b.dataset.cost || 999);
                    var ak = Number(a.dataset.carbonKg || a.dataset.carbon || 999);
                    var bk = Number(b.dataset.carbonKg || b.dataset.carbon || 999);
                    if (preset.id === 'fastest') return am - bm;
                    if (preset.id === 'cheapest') return ac - bc;
                    return ak - bk;
                });
                cards.forEach(function (c) { listEl.appendChild(c); });
                note.textContent = '已按「' + preset.label.replace(/^[^\s]+\s/, '') + '」实时重排';
                postJson('/api/utility-weights', {
                    domain: 'travel',
                    weights: preset.weights,
                    preset: preset.id,
                    selected_id: preset.id,
                    candidates: (Array.isArray(routes) ? routes : []).map(function (r, i) {
                        return (r && (r.id || r.type || r.mode)) || ('route_' + i);
                    }),
                });
            });
            bar.appendChild(btn);
        });
        bar.appendChild(note);

        var scopeBar = buildScopeTogglePill(doc, 'travel', '本次出行偏好', 'travel_mode_preference');
        listEl.parentNode.insertBefore(bar, listEl);
        listEl.parentNode.insertBefore(scopeBar, listEl);
    }

    function openBillVerifyModal() {
        var doc = global.document;
        var existing = doc.getElementById('pm-bill-verify-modal');
        if (existing) existing.remove();

        var backdrop = el(doc, 'div', '', 'pm-modal-backdrop');
        backdrop.id = 'pm-bill-verify-modal';
        var modal = el(doc, 'div', '', 'pm-modal');
        modal.setAttribute('role', 'dialog');
        modal.setAttribute('aria-label', '两期电费单日均对比与 IPMVP 真实节电核验');

        var head = el(doc, 'div', '', 'pm-modal-head');
        head.appendChild(el(doc, 'h3', '📸 两期电费单 · 真实节电核验'));
        var closeBtn = el(doc, 'button', '✕', 'pm-modal-close');
        closeBtn.type = 'button';
        closeBtn.addEventListener('click', function () { backdrop.remove(); });
        head.appendChild(closeBtn);
        modal.appendChild(head);

        modal.appendChild(el(doc, 'p', '输入或拍两期电费单，自动按天数日均归一化并经 IPMVP 气象回归门禁核验（不足 12 个月诚实标「未核证」）。', 'pm-modal-sub'));

        var form = el(doc, 'div', '', 'pm-bill-grid');
        function mkField(id, label, val) {
            var wrap = el(doc, 'label', label, 'pm-bill-field');
            var inp = doc.createElement('input');
            inp.type = 'number';
            inp.id = id;
            inp.value = String(val);
            inp.step = 'any';
            wrap.appendChild(inp);
            return wrap;
        }
        form.appendChild(mkField('pm-bill-prev-kwh', '上期用电 (度)', 310));
        form.appendChild(mkField('pm-bill-prev-days', '上期天数', 31));
        form.appendChild(mkField('pm-bill-curr-kwh', '本期用电 (度)', 260));
        form.appendChild(mkField('pm-bill-curr-days', '本期天数', 30));
        modal.appendChild(form);

        var runBtn = el(doc, 'button', '⚡ 立即核验真实节电', 'pm-primary-btn');
        runBtn.type = 'button';
        var resultBox = el(doc, 'div', '', 'pm-bill-result');
        runBtn.addEventListener('click', function () {
            var prevKwh = Number(doc.getElementById('pm-bill-prev-kwh').value);
            var prevDays = Number(doc.getElementById('pm-bill-prev-days').value);
            var currKwh = Number(doc.getElementById('pm-bill-curr-kwh').value);
            var currDays = Number(doc.getElementById('pm-bill-curr-days').value);
            if (!(prevDays > 0 && currDays > 0) || prevKwh < 0 || currKwh < 0) {
                resultBox.textContent = '请输入有效的用电度数（>=0）与账期天数（>0）。';
                return;
            }
            var prevDaily = prevKwh / prevDays;
            var currDaily = currKwh / currDays;
            var deltaPct = prevDaily > 0 ? ((currDaily - prevDaily) / prevDaily) * 100 : 0;
            resultBox.textContent = '正在核验两期账单与 IPMVP 门禁...';
            postJson('/api/energy/bill-verify', {
                previous: { energy_kwh: prevKwh, days: prevDays },
                current: { energy_kwh: currKwh, days: currDays },
            }).then(function (resp) {
                resultBox.replaceChildren();
                var badge = el(
                    doc,
                    'div',
                    (resp && resp.honest_status_badge) || '未核证 · 样本不足待累积（仅展示日均对比）',
                    'pm-honest-badge'
                );
                resultBox.appendChild(badge);
                resultBox.appendChild(el(
                    doc,
                    'p',
                    '日均用电：上期 ' + prevDaily.toFixed(2) + ' 度/天 → 本期 ' + currDaily.toFixed(2)
                        + ' 度/天（变化 ' + (deltaPct >= 0 ? '+' : '') + deltaPct.toFixed(1) + '%）。'
                ));
                if (resp && resp.comparison && resp.comparison.summary) {
                    resultBox.appendChild(el(doc, 'p', resp.comparison.summary));
                }
            });
        });
        modal.appendChild(runBtn);
        modal.appendChild(resultBox);
        backdrop.appendChild(modal);
        backdrop.addEventListener('click', function (e) { if (e.target === backdrop) backdrop.remove(); });
        doc.body.appendChild(backdrop);
    }

    function openGrowthDrawer() {
        var doc = global.document;
        var existing = doc.getElementById('pm-growth-modal');
        if (existing) existing.remove();

        var backdrop = el(doc, 'div', '', 'pm-modal-backdrop');
        backdrop.id = 'pm-growth-modal';
        var modal = el(doc, 'div', '', 'pm-modal');
        modal.setAttribute('role', 'dialog');
        modal.setAttribute('aria-label', '我的低碳成长');

        var head = el(doc, 'div', '', 'pm-modal-head');
        head.appendChild(el(doc, 'h3', '🌱 我的低碳成长'));
        var closeBtn = el(doc, 'button', '✕', 'pm-modal-close');
        closeBtn.type = 'button';
        closeBtn.addEventListener('click', function () { backdrop.remove(); });
        head.appendChild(closeBtn);
        modal.appendChild(head);

        var statsBox = el(doc, 'div', '正在加载成长数据...', 'pm-growth-stats');
        modal.appendChild(statsBox);

        var theoryHost = el(doc, 'div', '', 'pm-growth-theory-host');
        modal.appendChild(theoryHost);

        fetch('/api/behavior/growth-summary', { headers: authHeaders() })
            .then(function (r) { return r.json().catch(function () { return {}; }); })
            .catch(function () { return {}; })
            .then(function (d) {
                statsBox.replaceChildren();
                var stageMap = {
                    precontemplation: '探索期',
                    contemplation: '有意愿期',
                    preparation: '准备行动期',
                    action: '行动养成期',
                    maintenance: '稳定习惯期',
                };
                var stage = stageMap[(d && d.ttm_stage) || 'preparation'] || '准备行动期';
                var money = (d && typeof d.estimated_savings_cny === 'number') ? d.estimated_savings_cny : 0;
                var co2 = (d && typeof d.estimated_co2e_kg === 'number') ? d.estimated_co2e_kg : 0;
                var cnt = (d && typeof d.completed_count === 'number') ? d.completed_count : 0;
                statsBox.appendChild(el(doc, 'div', '当前阶段：' + stage + ' · 已完成 ' + cnt + ' 次微行动', 'pm-growth-pill'));
                statsBox.appendChild(el(doc, 'div', '累计预计省 ¥' + money.toFixed(1) + ' · 顺便减碳 ' + co2.toFixed(2) + ' kg', 'pm-growth-kpi'));
                var billBtn = el(doc, 'button', '📸 传两期电费单核验真实节电', 'pm-secondary-btn');
                billBtn.type = 'button';
                billBtn.addEventListener('click', function () {
                    backdrop.remove();
                    openBillVerifyModal();
                });
                statsBox.appendChild(billBtn);
            });

        if (global.BehaviorTheoryView && typeof global.BehaviorTheoryView.mount === 'function') {
            try { global.BehaviorTheoryView.mount(theoryHost); } catch (_) {}
        }

        backdrop.appendChild(modal);
        backdrop.addEventListener('click', function (e) { if (e.target === backdrop) backdrop.remove(); });
        doc.body.appendChild(backdrop);
    }

    function injectLifeScenarioBar() {
        var doc = global.document;
        if (!doc || doc.getElementById('pm-life-entry-bar')) return;
        var welcome = doc.getElementById('welcome');
        var anchor = (welcome && (welcome.querySelector('.welcome-cards') || welcome))
            || doc.querySelector('.empty-cards')
            || doc.querySelector('.chat-container');
        if (!anchor) return;
        var bar = el(doc, 'div', '', 'pm-life-entry-bar');
        bar.id = 'pm-life-entry-bar';
        var billBtn = el(doc, 'button', '📸 拍两期电费单，算真实省了多少', 'pm-life-chip');
        billBtn.type = 'button';
        billBtn.id = 'pm-open-bill-verify';
        billBtn.addEventListener('click', openBillVerifyModal);
        var growthBtn = el(doc, 'button', '🌱 我的低碳成长', 'pm-life-chip');
        growthBtn.type = 'button';
        growthBtn.id = 'pm-open-growth';
        growthBtn.addEventListener('click', openGrowthDrawer);
        bar.appendChild(billBtn);
        bar.appendChild(growthBtn);
        if (welcome && anchor === welcome) {
            welcome.appendChild(bar);
        } else if (anchor.parentNode) {
            anchor.parentNode.insertBefore(bar, anchor.nextSibling);
        }
    }

    if (global.document) {
        var scheduleInject = function () {
            injectLifeScenarioBar();
            global.setTimeout(injectLifeScenarioBar, 120);
        };
        if (global.document.readyState === 'loading') {
            global.document.addEventListener('DOMContentLoaded', scheduleInject);
        } else {
            scheduleInject();
        }
    }

    global.PMTheoryUX = {
        ENERGY_PRESETS: ENERGY_PRESETS,
        TRAVEL_PRESETS: TRAVEL_PRESETS,
        buildScopeTogglePill: buildScopeTogglePill,
        attachTravelScenarioBar: attachTravelScenarioBar,
        openBillVerifyModal: openBillVerifyModal,
        openGrowthDrawer: openGrowthDrawer,
        postJson: postJson,
    };
})(window);
