/* Unified Post-Confirmation Decision & Action Studio (theory-showcase-v2).
 * Implements approved U1-A / U2-A / U3-A / U4-A architecture:
 *   - Strict Lifecycle Gate: NEVER mounts on intake / draft / choosing turns.
 *   - Default 44px Collapsed Interactive Pill Dock (auto-opens Tab 2 ONLY on energy post_action).
 *   - 4 Focused Tabs inside ONE unified Codex-styled surface (.thx-card.ga-studio):
 *       Tab 1 (mixer) : Live utility_v2 UtilityMixer synced in-place with Slot 3 Energy card / Travel map
 *       Tab 2 (action): TTM 5-Stage + Single If-Then (.codex-intent-card + .ics) + Beta-Bernoulli
 *                       Check-In (bound to real plan_id) + Domain-Specific 6-Barrier Rescue
 *       Tab 3 (belief): 4-Ledger Scoped Belief (F / B0 / C(σ) / W + expired recovery) + Real Harness G1-G6
 *       Tab 4 (plan)  : Plan-and-Execute × ReAct × Reflexion Global Plan & Cross-Turn Evolution
 *   - Single authoritative HTML Report link right inside the dock bar (zero duplication).
 *   - Pure DOM (createElement + textContent only; zero raw innerHTML). */
(function (root, factory) {
    'use strict';
    var api = factory();
    if (typeof module === 'object' && module.exports) module.exports = api;
    else root.TheoryShowcase = api;
})(typeof globalThis !== 'undefined' ? globalThis : this, function () {
    'use strict';

    var STAGES = ['无意向', '意向', '准备', '行动', '维持'];
    var STAGE_ROLE = {
        '无意向': '零压力了解 · 先看零舒适损失收益',
        '意向': '透明权衡 · 省钱/减碳/舒适对比',
        '准备': 'If-Then 执行意图 · 情境触发微计划',
        '行动': '排障稳态 · 降幅替换防流失',
        '维持': '自主巩固 · 防反弹与按需进阶'
    };
    var BAND_META = {
        step_down: { label: 'Lv.1 温和降幅', cls: 'thx-band-down', maxDiff: 1 },
        steady: { label: 'Lv.2 稳态推进', cls: 'thx-band-steady', maxDiff: 2 },
        stretch: { label: 'Lv.3 进阶挑战', cls: 'thx-band-up', maxDiff: 3 }
    };
    var ENERGY_BARRIER_SPECS = [
        { key: 'comfort', label: '影响舒适', fallback: '已提高零舒适损失行动权重，并为温控/淋浴类动作切换降幅微步版本（保留原候选在可行池）。' },
        { key: 'family', label: '家人顾虑', fallback: '已提升「个人可独立完成」行动权重，先落地无需他人配合的微动作，再温和沟通共同习惯。' },
        { key: 'forgot', label: '容易忘记', fallback: '已绑定日常习惯锚点与 Gollwitzer If-Then 触发句，可一键导出 .ics 日历提醒降低记忆负荷。' },
        { key: 'temporary_barrier', label: '临时受限', fallback: '已归入临时作用域约束 C(σ)，不污染长期画像；到期后自动恢复该行动资格。' },
        { key: 'unsupported', label: '设备不支持', fallback: '已归入客观事实限制 F（非个人厌恶），后续设备更换后可随时启用。' },
        { key: 'already', label: '本来就在做', fallback: '已计入既成行为基线 B0，不重复算增量收益，自动递补下一项高增量行动。' }
    ];
    var TRAVEL_BARRIER_SPECS = [
        { key: 'comfort', label: '突发恶劣天气', fallback: '已按安全护栏自动切换至遮蔽型地铁/公交路线，雨雪大风下不勉强露天骑行或长距离步行。' },
        { key: 'family', label: '同行或带重物', fallback: '已优先保留少换乘、短步行的舒适公交/地铁方案，不给携带重物或老人小孩增加折腾。' },
        { key: 'forgot', label: '临时赶时间', fallback: '已为你备好 If-Then 提前 10 分钟看班次触发句，可导出 .ics 提醒；急事时可临时切快线不计失败。' },
        { key: 'temporary_barrier', label: '临时路线受限', fallback: '已归入本次/短期作用域约束 C(σ)，不污染长期出行偏好；限制解除后自动恢复。' },
        { key: 'unsupported', label: '缺车或站点远', fallback: '已记为客观可达性限制 F，自动切换为无需共享单车或换乘更少的已核验路线。' },
        { key: 'already', label: '本来就低碳出行', fallback: '已计入既成出行基线 B0，持续巩固当前节奏，不重复计算增量碳排。' }
    ];

    var CSS = '.ga-studio{margin:12px 0 4px;border:1px solid var(--cx-border-strong,#cddbd2);border-radius:12px;background:var(--cx-surface,#ffffff);color:var(--cx-ink,#162c25);overflow:hidden;box-shadow:0 1px 4px rgba(15,45,34,.04)}' +
        '.ga-studio-dock{display:flex;flex-wrap:wrap;align-items:center;gap:6px;padding:8px 12px;background:var(--cx-sidebar,#f4f7f5);min-height:44px}' +
        '.ga-studio-brand{font-size:12px;font-weight:700;color:var(--cx-accent-deep,#0b4f3d);white-space:nowrap;margin-right:2px}' +
        '.ga-dock-pills{display:flex;flex-wrap:wrap;align-items:center;gap:5px;flex:1 1 auto;min-width:0}' +
        '.ga-dock-pill{cursor:pointer;display:inline-flex;align-items:center;gap:4px;padding:4px 11px;border-radius:999px;border:1px solid #c4d7cc !important;background:#ffffff !important;color:#16382d !important;font-size:11.5px;font-weight:600;line-height:1.35;box-shadow:none !important;opacity:1 !important}' +
        '.ga-dock-pill:hover{border-color:#0f6950 !important;color:#0b4f3d !important;background:#edf7f2 !important}' +
        '.ga-dock-pill.active,.ga-dock-pill.active:hover{background:#0f6950 !important;border-color:#0f6950 !important;color:#ffffff !important}' +
        '.ga-dock-right{display:inline-flex;align-items:center;gap:6px;margin-left:auto;flex-shrink:0}' +
        '.thx-report-link{display:inline-flex;align-items:center;gap:4px;padding:5px 11px;border-radius:8px;background:#0f6950 !important;color:#ffffff !important;font-size:11.5px;font-weight:600;text-decoration:none;border:0 !important;cursor:pointer;white-space:nowrap}' +
        '.thx-report-link:hover{background:#0b4f3d !important;color:#ffffff !important}' +
        '.thx-toggle{cursor:pointer;padding:4px 10px;border:1px solid #c4d7cc !important;border-radius:8px;background:#ffffff !important;color:#274a3e !important;font-size:11.5px;font-weight:600;white-space:nowrap;box-shadow:none !important}' +
        '.thx-toggle:hover{border-color:#0f6950 !important;color:#0b4f3d !important;background:#edf7f2 !important}' +
        '.thx-body{padding:12px 14px;border-top:1px solid var(--cx-border,#e3eae5);background:#fff}.thx-body.collapsed{display:none}' +
        '.ga-tab-pane{display:none}.ga-tab-pane.active{display:flex;flex-direction:column;gap:10px}' +
        '.thx-sec{border:1px solid var(--cx-border,#e3eae5);border-radius:10px;background:#fafdfb;padding:10px 12px}' +
        '.thx-sec-h{display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:6px;margin-bottom:6px}' +
        '.thx-sec-title{font-size:12px;font-weight:700;color:var(--cx-accent-deep,#0b4f3d)}' +
        '.thx-sec-meta{font-size:11px;color:var(--cx-muted,#72857c)}' +
        '.thx-pill{display:inline-flex;align-items:center;padding:2px 8px;border-radius:999px;font-size:11px;font-weight:600;background:#fff;border:1px solid #c4dcd0;color:#1d5440}' +
        '.thx-pill.emerald{background:#d1fae5;border-color:#6ee7b7;color:#065f46}' +
        '.thx-pill.amber{background:#fef3c7;border-color:#fcd34d;color:#92400e}' +
        '.thx-chips{display:flex;flex-wrap:wrap;gap:6px}' +
        '.thx-chip{font-size:11.5px;padding:3px 9px;border-radius:8px;background:#f3f8f4;border:1px solid #d7e7dd;color:#214b3c}' +
        '.thx-chip.recovered{background:#ecfdf5;border-color:#6ee7b7;color:#047857;font-weight:600}' +
        '.thx-chip.excluded{background:#fef2f2;border-color:#fecaca;color:#991b1b}' +
        '.thx-stepper{display:grid;grid-template-columns:repeat(5,minmax(0,1fr));gap:4px;margin:4px 0 6px}' +
        '.thx-step{text-align:center;padding:5px 4px;border-radius:7px;border:1px solid #dce9e1;background:#f7faf8;font-size:11px;color:#627b6e;font-weight:600}' +
        '.thx-step.done{background:#e6f4ec;border-color:#a7d7bc;color:#1c5b43}' +
        '.thx-step.active{background:var(--cx-accent,#0f6950);border-color:var(--cx-accent,#0f6950);color:#fff}' +
        '.thx-note{font-size:11.5px;color:#4f695c;line-height:1.5;margin:4px 0 0}' +
        '.thx-ladder-top{display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:6px;margin-bottom:5px}' +
        '.thx-band-down{background:#fef3c7;border-color:#fcd34d;color:#92400e}' +
        '.thx-band-steady{background:#e0f2fe;border-color:#7dd3fc;color:#075985}' +
        '.thx-band-up{background:#d1fae5;border-color:#6ee7b7;color:#065f46}' +
        '.thx-meter{height:9px;border-radius:999px;background:#e8f0eb;overflow:hidden}' +
        '.thx-meter-fill{height:100%;border-radius:999px;background:linear-gradient(90deg,#10b981,#059669);transition:width .3s ease}' +
        '.thx-checkin-row{display:flex;flex-wrap:wrap;gap:6px;margin-top:8px;align-items:center}' +
        '.thx-btn{cursor:pointer;padding:4px 10px;border-radius:8px;border:1px solid #bfd7c9;background:#fff;color:#174b39;font-size:11.5px;font-weight:600}' +
        '.thx-btn:hover{background:#eef7f1;border-color:#174b39}.thx-btn:disabled{opacity:.55;cursor:wait}' +
        '.thx-btn.primary{background:var(--cx-accent,#0f6950);border-color:var(--cx-accent,#0f6950);color:#fff}' +
        '.thx-checkin-msg{font-size:11.5px;color:#065f46;margin-top:5px;min-height:16px}' +
        '.thx-barrier-bar{display:flex;flex-wrap:wrap;gap:6px;margin-top:4px}' +
        '.thx-bchip{cursor:pointer;padding:4px 10px;border-radius:999px;border:1px solid #cbdcd2;background:#fff;color:#214a3b;font-size:11.5px;font-weight:600}' +
        '.thx-bchip:hover,.thx-bchip.active{background:var(--cx-accent,#0f6950);color:#fff;border-color:var(--cx-accent,#0f6950)}' +
        '.thx-rescue-box{display:none;margin-top:7px;padding:8px 11px;border-radius:9px;background:#f0fdf6;border:1px solid #86efac;font-size:12px;color:#14532d;line-height:1.55}' +
        '.thx-rescue-box.show{display:block}' +
        '.thx-plan-list{list-style:none;padding:0;margin:5px 0 0;display:flex;flex-direction:column;gap:5px}' +
        '.thx-plan-item{display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:6px;padding:6px 9px;border-radius:8px;border:1px solid #e1ede6;background:#fff;font-size:11.5px}' +
        '.thx-plan-item.replanned{border-color:#fcd34d;background:#fffbeb}' +
        '.thx-plan-item.failed{border-color:#fecaca;background:#fef2f2}' +
        '.thx-plan-left{display:flex;align-items:center;gap:6px;font-weight:600;color:#173d30}' +
        '.thx-plan-badge{font-size:10.5px;padding:1px 7px;border-radius:999px;font-weight:700;background:#d1fae5;color:#065f46}' +
        '.thx-plan-item.replanned .thx-plan-badge{background:#fef3c7;color:#92400e}' +
        '.thx-plan-item.failed .thx-plan-badge{background:#fee2e2;color:#991b1b}' +
        '.thx-reflex-bar{margin-top:6px;padding:7px 10px;border-radius:8px;background:#eef8f2;border:1px solid #bfe0cc;font-size:11.5px;color:#154a36;line-height:1.5}' +
        '.ga-studio .umx{margin:0;border:0;padding:2px 0;background:transparent;box-shadow:none}' +
        '.ga-studio .codex-intent-card{margin:0;box-shadow:none}' +
        '@media(max-width:560px){.ga-studio-dock{padding:8px 10px}.ga-dock-right{width:100%;justify-content:flex-end}.thx-stepper{gap:3px}.thx-step{font-size:10px;padding:4px 2px}.thx-body{padding:10px}}';

    function authHeaders(doc) {
        try {
            var tok = (doc.defaultView || window).localStorage.getItem('green_agent_session_id');
            return tok ? { 'Authorization': 'Bearer ' + tok } : null;
        } catch (_) { return null; }
    }

    function safeReportUrl(url) {
        return typeof url === 'string' && /^\/api\/reports\/by-user\/[A-Za-z0-9_-]+\/\d{4}\/\d{2}\/[A-Za-z0-9_.-]+\.html$/.test(url);
    }

    function downloadIcsLocal(doc, title, cue, action, fallback) {
        var win = doc.defaultView || window;
        if (win.CodexStream && typeof win.CodexStream.downloadIcs === 'function') {
            win.CodexStream.downloadIcs(title, cue, action, fallback);
            return;
        }
        var now = new Date();
        var pad = function (n) { return String(n).padStart(2, '0'); };
        var fmt = function (d) {
            return d.getFullYear() + pad(d.getMonth() + 1) + pad(d.getDate()) + 'T' +
                pad(d.getHours()) + pad(d.getMinutes()) + '00';
        };
        var start = new Date(now.getTime() + 86400000);
        start.setHours(21, 30, 0, 0);
        var end = new Date(start.getTime() + 900000);
        var esc = function (s) { return String(s || '').replace(/\r?\n/g, '\\n').replace(/,/g, '\\,').replace(/;/g, '\\;'); };
        var lines = [
            'BEGIN:VCALENDAR', 'VERSION:2.0', 'PRODID:-//Green Agent//If-Then Action//ZH',
            'BEGIN:VEVENT', 'UID:green-' + now.getTime() + '@greenagent.top',
            'DTSTAMP:' + fmt(now), 'DTSTART:' + fmt(start), 'DTEND:' + fmt(end),
            'SUMMARY:🌿 ' + esc(title || '低碳微行动'),
            'DESCRIPTION:如果：' + esc(cue) + '\\n就：' + esc(action) + (fallback ? '\\n遇阻退路：' + esc(fallback) : ''),
            'RRULE:FREQ=DAILY;COUNT=7', 'END:VEVENT', 'END:VCALENDAR', ''
        ];
        var blob = new Blob([lines.join('\r\n')], { type: 'text/calendar;charset=utf-8' });
        var url = URL.createObjectURL(blob);
        var a = doc.createElement('a');
        a.href = url; a.download = 'green_if_then_reminder.ics';
        doc.body.appendChild(a);
        try { a.click(); } finally { a.remove(); setTimeout(function () { URL.revokeObjectURL(url); }, 10000); }
    }

    function resolveLifecycleStage(personalization, toolResult) {
        var isEnergy = Boolean(
            (toolResult && toolResult.request_kind === 'energy') ||
            (personalization && (personalization.energy_plan || personalization.plan_stage || personalization.energy_intake_active))
        );
        var isTravel = Boolean(
            (toolResult && (toolResult.request_kind === 'route' || toolResult.request_kind === 'itinerary' || (Array.isArray(toolResult.routes) && toolResult.routes.length > 0))) ||
            (personalization && (personalization.travel_harness || personalization.travel_stage || personalization.travel_intake_active))
        );
        if (isEnergy) {
            if (personalization && (personalization.energy_intake_active || personalization.should_intake)) {
                return { domain: 'energy', stage: 'intake', allowStudio: false };
            }
            var eStage = (toolResult && toolResult.energy && toolResult.energy.plan_stage) ||
                (personalization && personalization.plan_stage) ||
                (personalization && personalization.html_report_url ? 'confirmed' : 'draft');
            return {
                domain: 'energy',
                stage: eStage,
                allowStudio: eStage === 'confirmed' || eStage === 'post_action'
            };
        }
        if (isTravel) {
            if (personalization && personalization.travel_intake_active) {
                return { domain: 'travel', stage: 'intake', allowStudio: false };
            }
            var it = toolResult && toolResult.itinerary;
            var tStage = (toolResult && toolResult.travel_stage) || (personalization && personalization.travel_stage) || '';
            if (!tStage) {
                if (toolResult && (toolResult.error || toolResult.error_category || (Array.isArray(toolResult.missing_fields) && toolResult.missing_fields.length))) {
                    tStage = 'intake';
                } else if (it && (it.choice_stage || (it.hotel_choice_required && !(it.selected_hotel && it.selected_hotel.id)))) {
                    tStage = 'choosing';
                } else if (it && toolResult.report_allowed === true) {
                    tStage = 'confirmed';
                } else if (toolResult && Array.isArray(toolResult.routes) && toolResult.routes.length > 0) {
                    tStage = 'choosing';
                } else {
                    tStage = 'intake';
                }
            }
            return {
                domain: 'travel',
                stage: tStage,
                allowStudio: tStage === 'confirmed'
            };
        }
        return { domain: 'general', stage: 'general', allowStudio: Boolean(personalization && (personalization.execution_plan || personalization.reflexion)) };
    }

    function detectBehaviorContext(domain, personalization, toolResult) {
        var actionId = '';
        var actionTitle = '';
        var planId = (toolResult && toolResult.energy && toolResult.energy.plan_id) || (personalization && personalization.plan_id) || '';
        if (domain === 'energy') {
            var actions = (personalization && personalization.energy_plan && Array.isArray(personalization.energy_plan.actions))
                ? personalization.energy_plan.actions
                : (toolResult && toolResult.energy && Array.isArray(toolResult.energy.utility_rows) ? toolResult.energy.utility_rows : []);
            if (actions.length) {
                actionId = String(actions[0].id || '');
                actionTitle = String(actions[0].title || '');
            }
            return { domain: 'energy', behaviorKey: 'home_reduce_electricity', actionId: actionId || 'ac_temp_26', actionTitle: actionTitle || '家庭节能微行动', planId: String(planId || '') };
        }
        if (domain === 'travel') {
            var rec = toolResult && toolResult.recommended;
            actionTitle = (toolResult && toolResult.confirmed_route) || (rec && rec.type ? String(rec.type) : '低碳出行方案');
            actionId = /骑行/.test(actionTitle) ? 'cycling' : (/步行/.test(actionTitle) ? 'walking' : 'transit');
            return { domain: 'travel', behaviorKey: 'commute_transit', actionId: actionId, actionTitle: actionTitle, planId: '' };
        }
        return { domain: 'general', behaviorKey: 'home_reduce_electricity', actionId: 'general_action', actionTitle: '低碳微行动', planId: '' };
    }

    function canRenderMixer(domain, toolResult) {
        if (!toolResult || typeof toolResult !== 'object') return false;
        if (domain === 'energy') {
            return Boolean(toolResult.energy && Array.isArray(toolResult.energy.utility_rows) && toolResult.energy.utility_rows.length >= 2);
        }
        if (domain === 'travel') {
            var routes = Array.isArray(toolResult.routes) ? toolResult.routes : [];
            var strats = (toolResult.itinerary && Array.isArray(toolResult.itinerary.strategies)) ? toolResult.itinerary.strategies : [];
            return (routes.length >= 2 || strats.length >= 2) && toolResult.report_allowed !== false;
        }
        return false;
    }

    function syncTravelMapAndCards(messageEl, ranked) {
        if (!messageEl || !Array.isArray(ranked) || !ranked.length) return;
        var travelCard = messageEl.querySelector('.travel-card');
        if (!travelCard) return;
        var routesWrap = travelCard.querySelector('.travel-card-routes');
        var msgId = messageEl.dataset.messageId;
        var topItem = ranked[0] && ranked[0].item;
        if (routesWrap && topItem && !topItem.isStrategy) {
            var tileByIndex = {};
            Array.from(routesWrap.querySelectorAll('.travel-route')).forEach(function (el) {
                tileByIndex[el.dataset.routeIndex] = el;
            });
            ranked.forEach(function (entry, idx) {
                var tile = tileByIndex[entry.item.routeIndex];
                if (!tile) return;
                tile.classList.toggle('recommended', idx === 0);
                const badge = tile.querySelector('.travel-route-badge');
                if (idx !== 0) badge?.remove();
                else if (!badge) {
                    const mark = tile.ownerDocument.createElement('span');
                    mark.className = 'travel-route-badge';
                    mark.textContent = '预览首选';
                    tile.querySelector('.travel-route-head')?.appendChild(mark);
                }
                routesWrap.appendChild(tile);
            });
            var win = messageEl.ownerDocument.defaultView || window;
            if (typeof topItem.routeIndex === 'number' && msgId && typeof win.selectTravelRoute === 'function') {
                try { win.selectTravelRoute(msgId, topItem.routeIndex); } catch (_) {}
            }
        }
    }

    function mountLocalPreview(messageEl, data, opts) {
        if (!data || data.request_kind !== 'route' || data.route_scope !== 'local' ||
            data.travel_stage !== 'choosing' || data.error || data.itinerary ||
            !data.recommended || !Array.isArray(data.preview_indexes) || !Array.isArray(data.routes)) return;
        const card = messageEl.querySelector('.travel-card');
        if (!card || card.querySelector('.ga-route-preview')) return;
        const pool = data.preview_indexes.map(i => data.routes[i]).filter(r => r && !r.composition && r.recommendation_eligible !== false);
        if (!pool.length) return;
        const doc = card.ownerDocument;
        function add(parent, tag, text) {
            const el = doc.createElement(tag);
            if (text != null) el.textContent = text;
            parent.appendChild(el);
            return el;
        }
        const report = doc.createElement('section');
        report.className = 'ga-route-preview';
        report.setAttribute('aria-label', '同城路线报告');
        add(report, 'small', '同城路线报告  /  核验通过 · 未锁定');
        const body = add(report, 'div');
        body.setAttribute('aria-live', 'polite');
        const metrics = [['duration_min','耗时',' 分钟',0], ['cost_yuan','费用',' 元',1],
                         ['carbon_kg','估算碳排',' kg',2], ['distance_km','里程',' km',1]];
        card._updatePreview = i => {
            const r = data.routes[i];
            if (!pool.includes(r)) return;
            body.replaceChildren();
            const title = card.querySelector('[data-route-index="'+i+'"] .travel-route-mode')?.textContent || r.type;
            add(body, 'h4', title + (r.line && r.line !== r.type ? ' · ' + r.line : ''));
            const grid = add(body, 'dl');
            metrics.forEach(([key,label,unit,digits]) => {
                const value = r[key], cell = add(grid, 'div');
                add(cell, 'dt', label);
                const carbon = key === 'carbon_kg';
                const valid = n => Number.isFinite(n) && n >= 0;
                if (carbon) {
                    const label = doc.defaultView.travelCarbonLabel;
                    add(cell, 'dd', typeof label === 'function' ? label(r) : '待核实');
                    // Compare totals only when every alternative has the same declared basis.
                    if (!pool.every(other => valid(other[key]) && !other.carbon_kg_range &&
                        !['partial','unknown','unavailable','not_applicable','missing_factor',
                          'not_quantified','incomplete'].includes(other.carbon_status))) return;
                    if (!['carbon_boundary','carbon_unit','carbon_factor_unit','carbon_factor_version',
                        'carbon_reference_scope'].every(field => r[field] &&
                        pool.every(other => other[field] === r[field]))) return;
                } else {
                    const format = doc.defaultView.formatTravelMetric;
                    add(cell, 'dd', format ? format(value, unit, digits) :
                        (valid(value) ? value.toFixed(digits) + unit : '未知'));
                }
                if (!valid(value)) return;
                const known = pool.map(item => item[key]).filter(valid);
                if (known.length < 2) return;
                const delta = value - Math.min(...known);
                const comparisonUnit = carbon ? ' kg' : unit;
                const difference = delta.toFixed(digits);
                add(cell, 'small', delta === 0 ? '已知最低' : Number(difference) === 0
                    ? '差异小于显示精度' : '比最低值多 ' + difference + comparisonUnit);
            });
            const steps = (Array.isArray(r.steps) ? r.steps : []).map(s => typeof s === 'string' ? s : s?.instruction).filter(Boolean);
            if (steps.length) {
                const list = add(body, 'ol');
                steps.forEach(s => add(list, 'li', s));
            }
            const source = [r.route_source, r.fare_source, r.weather_note, r.cost_note]
                .filter(x => typeof x === 'string' && x.trim());
            if (source.length) add(body, 'p', source.join(' · '));
        };
        card._updatePreview(Number(card.querySelector('.travel-route.focused')?.dataset.routeIndex ?? data.preview_indexes[0]));
        add(report, 'p', '仅比较本次可选路线。缺失值不参与比较，碳排为估算。切换方案不会记录出发。');
        card.insertBefore(report, card.querySelector('.travel-card-actions'));
        if (pool.length > 1 && doc.defaultView.UtilityMixer) {
            const details = add(report, 'details');
            add(details, 'summary', '调整偏好，预览路线排序');
            doc.defaultView.UtilityMixer.mountTravel(details, data, {
                targetContainer: details, fetch: opts.fetch,
                onRankChange: ranked => syncTravelMapAndCards(messageEl, ranked)
            });
        }
    }

    function mount(messageEl, personalization, toolResult, opts) {
        opts = opts || {};
        if (!messageEl) return null;
        personalization = (personalization && typeof personalization === 'object') ? personalization : {};
        var host = messageEl.querySelector('.message-content') || messageEl;
        if (host.querySelector('.thx-card')) return null;

        var lc = resolveLifecycleStage(personalization, toolResult);
        if (!lc.allowStudio) {
            if (lc.stage === 'choosing' && personalization.travel_harness?.gates_passed !== false)
                mountLocalPreview(messageEl, toolResult, opts);
            return null;
        }

        var execPlan = personalization.execution_plan || null;
        var reflexion = personalization.reflexion || null;
        var belief = personalization.belief_projection || null;
        var scaffold = personalization.behavior_scaffold || null;
        var harness = personalization.travel_harness || null;
        var constraintApp = personalization.constraint_application || null;
        var exposureId = personalization.exposure_decision_id || null;
        var reportUrl = personalization.html_report_url || null;
        var hasMixer = canRenderMixer(lc.domain, toolResult);

        if (!hasMixer && !execPlan && !reflexion && !belief && !scaffold && !harness && !constraintApp && !exposureId && !safeReportUrl(reportUrl)) {
            return null;
        }

        var doc = host.ownerDocument;
        var win = doc.defaultView || window;
        if (!doc.getElementById('thx-style')) {
            var st = doc.createElement('style');
            st.id = 'thx-style';
            st.textContent = CSS;
            doc.head.appendChild(st);
        }

        var bctx = detectBehaviorContext(lc.domain, personalization, toolResult);
        var card = doc.createElement('section');
        card.className = 'thx-card ga-studio';
        card.setAttribute('role', 'region');
        card.setAttribute('aria-label', '调整方案和查看进度');
        card.dataset.domain = bctx.domain;
        card.dataset.stage = lc.stage;

        var tabs = [];
        var panes = {};
        var pillBtns = {};

        // ---- 1. Dock Bar (44px collapsed default per U4-A) ----
        var dock = doc.createElement('div');
        dock.className = 'thx-top ga-studio-dock';
        var brand = doc.createElement('span');
        brand.className = 'ga-studio-brand';
        brand.textContent = lc.domain === 'general' ? '任务进度与核对' : '调整方案与执行';
        var pillRow = doc.createElement('div');
        pillRow.className = 'ga-dock-pills';
        var rightRow = doc.createElement('div');
        rightRow.className = 'ga-dock-right';

        var body = doc.createElement('div');
        body.className = 'thx-body collapsed';

        var activeTab = null;
        var expanded = false;

        var toggleBtn = doc.createElement('button');
        toggleBtn.type = 'button';
        toggleBtn.className = 'thx-toggle';
        toggleBtn.setAttribute('aria-expanded', 'false');
        toggleBtn.textContent = '展开 ▾';

        function setOpenState(isOpen, tabKey) {
            expanded = Boolean(isOpen);
            if (expanded) {
                activeTab = tabKey || activeTab || (tabs[0] && tabs[0].key) || null;
            }
            body.classList.toggle('collapsed', !expanded);
            toggleBtn.setAttribute('aria-expanded', expanded ? 'true' : 'false');
            toggleBtn.textContent = expanded ? '收起 ▴' : '展开 ▾';
            tabs.forEach(function (t) {
                var isAct = expanded && activeTab === t.key;
                if (pillBtns[t.key]) {
                    pillBtns[t.key].classList.toggle('active', isAct);
                    pillBtns[t.key].setAttribute('aria-pressed', isAct ? 'true' : 'false');
                }
                if (panes[t.key]) panes[t.key].classList.toggle('active', isAct);
            });
        }

        toggleBtn.addEventListener('click', function () {
            setOpenState(!expanded, activeTab);
        });

        function registerTab(key, label) {
            tabs.push({ key: key, label: label });
            var btn = doc.createElement('button');
            btn.type = 'button';
            btn.className = 'ga-dock-pill';
            btn.setAttribute('aria-pressed', 'false');
            btn.dataset.studioTab = key;
            btn.textContent = label;
            btn.addEventListener('click', function () {
                if (expanded && activeTab === key) {
                    setOpenState(false);
                } else {
                    setOpenState(true, key);
                }
            });
            pillBtns[key] = btn;
            pillRow.appendChild(btn);

            var pane = doc.createElement('div');
            pane.className = 'ga-tab-pane';
            pane.dataset.studioPane = key;
            panes[key] = pane;
            body.appendChild(pane);
            return pane;
        }

        // ---- Tab 1: Live UtilityMixer (synced in-place with Slot 3!) ----
        if (hasMixer && win.UtilityMixer) {
            var mixPane = registerTab('mixer', '🎛 偏好调音台');
            var mixerOpts = {
                targetContainer: mixPane,
                compact: true,
                fetch: opts.fetch,
                onRankChange: function (ranked, _weights, baselineOrder) {
                    if (lc.domain === 'energy') {
                        var ec = messageEl.querySelector('.energy-card');
                        if (ec && typeof ec._applyUtilityRanking === 'function') {
                            ec._applyUtilityRanking(ranked, baselineOrder);
                        }
                    } else if (lc.domain === 'travel') {
                        syncTravelMapAndCards(messageEl, ranked);
                    }
                }
            };
            try {
                if (lc.domain === 'energy') win.UtilityMixer.mountEnergy(host, toolResult, mixerOpts);
                else if (lc.domain === 'travel') win.UtilityMixer.mountTravel(host, toolResult, mixerOpts);
            } catch (_) {}
        }

        // ---- Tab 2: Action Closure (TTM + Single If-Then/.ics + Beta-Bernoulli Check-In + Domain Barriers) ----
        if (scaffold || lc.domain === 'energy' || lc.domain === 'travel') {
            var stageTag = (scaffold && scaffold.stage) ? (' · ' + scaffold.stage) : '';
            var actPane = registerTab('action', '🎯 开始行动' + stageTag);

            if (scaffold) {
                var secTtm = doc.createElement('div');
                secTtm.className = 'thx-sec';
                var h2 = doc.createElement('div'); h2.className = 'thx-sec-h';
                var t2 = doc.createElement('span'); t2.className = 'thx-sec-title';
                t2.textContent = '下一步怎么做';
                var m2 = doc.createElement('span'); m2.className = 'thx-sec-meta';
                m2.textContent = scaffold.perceived_control === 'constrained' ? '先从容易做到的开始' : '按当前进度建议';
                h2.append(t2, m2);
                secTtm.appendChild(h2);

                var curStage = scaffold.stage || '准备';
                var curIdx = STAGES.indexOf(curStage);
                if (curIdx < 0) curIdx = 2;
                var stepper = doc.createElement('div'); stepper.className = 'thx-stepper';
                STAGES.forEach(function (stName, idx) {
                    var cell = doc.createElement('div');
                    cell.className = 'thx-step' + (idx === curIdx ? ' active' : (idx < curIdx ? ' done' : ''));
                    cell.textContent = (idx < curIdx ? '✓ ' : (idx === curIdx ? '● ' : '')) + stName;
                    stepper.appendChild(cell);
                });
                secTtm.appendChild(stepper);
                var stNote = doc.createElement('p'); stNote.className = 'thx-note';
                stNote.textContent = '当前处于「' + curStage + '」阶段 → ' + (STAGE_ROLE[curStage] || scaffold.headline || '个性化支架');
                secTtm.appendChild(stNote);
                actPane.appendChild(secTtm);

                // Single consolidated Gollwitzer If-Then + .ics card (no duplicate wedged above trace!)
                var rawPlan = scaffold.if_then_plan || scaffold.implementation_intention;
                var plan = rawPlan && typeof rawPlan === 'object' ? {
                    cue: rawPlan.cue || rawPlan.if_cue || '',
                    action: rawPlan.action || rawPlan.then_action || '',
                    fallback: rawPlan.fallback || rawPlan.fallback_action || ''
                } : null;
                if (plan && (plan.cue || plan.action)) {
                    var icard = doc.createElement('div');
                    icard.className = 'codex-intent-card';
                    icard.setAttribute('role', 'region');
                    icard.setAttribute('aria-label', '行动执行意图卡');
                    var ihead = doc.createElement('div'); ihead.className = 'codex-intent-head';
                    var ibadge = doc.createElement('span'); ibadge.className = 'codex-intent-badge';
                    ibadge.textContent = 'If-Then 执行意图 · ' + curStage;
                    var icsBtn = doc.createElement('button');
                    icsBtn.type = 'button';
                    icsBtn.className = 'codex-ics-btn';
                    icsBtn.style.marginLeft = 'auto';
                    icsBtn.textContent = '📅 导出日历提醒 (.ics)';
                    icsBtn.addEventListener('click', function () {
                        downloadIcsLocal(doc, scaffold.headline || bctx.actionTitle, plan.cue, plan.action, plan.fallback);
                        icsBtn.textContent = '✓ 已导出 .ics';
                        setTimeout(function () { icsBtn.textContent = '📅 导出日历提醒 (.ics)'; }, 2200);
                    });
                    ihead.append(ibadge, icsBtn);
                    icard.appendChild(ihead);
                    var dl = doc.createElement('dl'); dl.className = 'codex-intent-grid';
                    [['触发时机（如果）', plan.cue], ['微行动（那么）', plan.action], ['弹性替补', plan.fallback]].forEach(function (pair) {
                        if (!pair[1]) return;
                        var dt = doc.createElement('dt'); dt.textContent = pair[0];
                        var dd = doc.createElement('dd'); dd.textContent = String(pair[1]);
                        dl.append(dt, dd);
                    });
                    icard.appendChild(dl);
                    actPane.appendChild(icard);
                }
            }

            // Beta-Bernoulli Adaptive Capability-Difficulty Ladder + 1-Click Check-In
            if (scaffold && scaffold.adaptive_difficulty) {
                var diffState = Object.assign({}, scaffold.adaptive_difficulty);
                var post = diffState.posterior || { alpha: 2.0, beta: 2.0, mean: diffState.posterior_mean || 0.5 };
                var sec3 = doc.createElement('div');
                sec3.className = 'thx-sec';
                sec3.dataset.role = 'adaptive-ladder';
                var h3 = doc.createElement('div'); h3.className = 'thx-sec-h';
                var t3 = doc.createElement('span'); t3.className = 'thx-sec-title';
                t3.textContent = '根据打卡调整难度';
                var bandBadge = doc.createElement('span');
                h3.append(t3, bandBadge);
                sec3.appendChild(h3);

                var ltop = doc.createElement('div'); ltop.className = 'thx-ladder-top';
                var postLabel = doc.createElement('span'); postLabel.className = 'thx-sec-meta';
                var countLabel = doc.createElement('span'); countLabel.className = 'thx-sec-meta';
                ltop.append(postLabel, countLabel);
                sec3.appendChild(ltop);

                var meter = doc.createElement('div'); meter.className = 'thx-meter';
                var fill = doc.createElement('div'); fill.className = 'thx-meter-fill';
                meter.appendChild(fill);
                sec3.appendChild(meter);

                var reasonP = doc.createElement('p'); reasonP.className = 'thx-note';
                sec3.appendChild(reasonP);

                var lastLadderState = diffState;
                function renderLadder(d) {
                    lastLadderState = d;
                    var bm = BAND_META[d.band] || BAND_META.steady;
                    bandBadge.className = 'thx-pill ' + bm.cls;
                    bandBadge.textContent = bm.label + '（难度上限 ≤' + (d.max_difficulty || bm.maxDiff) + '）';
                    var mean = typeof d.posterior_mean === 'number' ? d.posterior_mean : ((d.posterior && d.posterior.mean) || 0.5);
                    var alpha = (d.posterior && typeof d.posterior.alpha === 'number') ? d.posterior.alpha : (2 + (d.eligible_successes || 0));
                    var beta = (d.posterior && typeof d.posterior.beta === 'number') ? d.posterior.beta : (2 + (d.eligible_failures || 0));
                    postLabel.textContent = '后验完成估计 p̂ = ' + (mean * 100).toFixed(1) + '%（α=' + alpha.toFixed(1) + ', β=' + beta.toFixed(1) + '）';
                    var succ = d.eligible_successes || 0, fail = d.eligible_failures || 0;
                    countLabel.textContent = '可行动日：成功 ' + succ + ' · 未成 ' + fail + '（无机会日不扣分）';
                    fill.style.width = Math.max(6, Math.min(100, Math.round(mean * 100))) + '%';
                    reasonP.textContent = (d.reason || d.recovery_message || '依据有行动机会的自报打卡动态调整难度。') +
                        (d.recovery_message && d.reason ? (' ' + d.recovery_message) : '');
                    sec3.dataset.band = d.band || 'steady';
                    sec3.dataset.mean = String(mean.toFixed(4));
                }
                renderLadder(diffState);

                var checkinRow = doc.createElement('div'); checkinRow.className = 'thx-checkin-row';
                var checkinMsg = doc.createElement('div'); checkinMsg.className = 'thx-checkin-msg'; checkinMsg.setAttribute('role', 'status');
                var headers = authHeaders(doc);
                var localAlpha = (post && typeof post.alpha === 'number') ? post.alpha : 2.0;
                var localBeta = (post && typeof post.beta === 'number') ? post.beta : 2.0;
                var localSucc = diffState.eligible_successes || 0;
                var localFail = diffState.eligible_failures || 0;

                function buildOptimisticLadder(level, alphaIn, betaIn, succIn, failIn, notePrefix) {
                    var na = alphaIn, nbv = betaIn, ns = succIn, nf = failIn;
                    if (level === 'full' || level === 'partial') { na += 1; ns += 1; }
                    else if (level === 'none') { nbv += 1; nf += 1; }
                    var m = na / (na + nbv);
                    var band = m < 0.35 ? 'step_down' : (m >= 0.70 && ns >= 3 ? 'stretch' : 'steady');
                    return {
                        alpha: na, beta: nbv, succ: ns, fail: nf,
                        state: {
                            band: band,
                            max_difficulty: band === 'step_down' ? 1 : (band === 'stretch' ? 3 : 2),
                            posterior_mean: m,
                            eligible_successes: ns,
                            eligible_failures: nf,
                            posterior: { alpha: na, beta: nbv, mean: m },
                            reason: notePrefix + '：完成 ' + ns + '/' + (ns + nf) + ' 次。',
                            recovery_message: level === 'no_opportunity' ? '无机会日不计入失败。' : ''
                        }
                    };
                }

                var CHECKIN_BTNS = [
                    { level: 'full', label: '✓ 今日做到', primary: true },
                    { level: 'partial', label: '◐ 做到一半', primary: false },
                    { level: 'none', label: '✕ 今天没做到', primary: false },
                    { level: 'no_opportunity', label: '○ 今日无机会（不扣分）', primary: false }
                ];
                var allCheckBtns = [];
                CHECKIN_BTNS.forEach(function (spec) {
                    var btn = doc.createElement('button');
                    btn.type = 'button';
                    btn.className = 'thx-btn' + (spec.primary ? ' primary' : '');
                    btn.dataset.checkinLevel = spec.level;
                    btn.textContent = spec.label;
                    btn.addEventListener('click', function () {
                        if (headers || opts.fetch) {
                            var snap = {
                                ladder: lastLadderState,
                                alpha: localAlpha,
                                beta: localBeta,
                                succ: localSucc,
                                fail: localFail
                            };
                            var opt = buildOptimisticLadder(spec.level, localAlpha, localBeta, localSucc, localFail, '即时预览（正在同步云端）');
                            allCheckBtns.forEach(function (b) { b.disabled = true; b.classList.remove('is-optimistic'); });
                            btn.classList.add('is-optimistic');
                            renderLadder(opt.state);
                            checkinMsg.textContent = '✓ 已记录（正在云端同步…）';
                            var bodyPayload = {
                                consent: true,
                                level: spec.level,
                                behavior_key: bctx.behaviorKey,
                                action_id: bctx.actionId
                            };
                            if (bctx.planId) bodyPayload.plan_id = bctx.planId;
                            (opts.fetch || fetch)('/api/behavior/quick-checkin', {
                                method: 'POST',
                                headers: Object.assign({ 'Content-Type': 'application/json' }, headers || {}),
                                body: JSON.stringify(bodyPayload)
                            }).then(function (r) {
                                return r.json().then(function (j) { if (!r.ok) throw new Error(j.message || 'checkin_failed'); return j; });
                            }).then(function (j) {
                                if (j && j.adaptive_difficulty) {
                                    renderLadder(j.adaptive_difficulty);
                                    var ad = j.adaptive_difficulty;
                                    var ap = ad.posterior || {};
                                    localAlpha = typeof ap.alpha === 'number' ? ap.alpha : opt.alpha;
                                    localBeta = typeof ap.beta === 'number' ? ap.beta : opt.beta;
                                    localSucc = typeof ad.eligible_successes === 'number' ? ad.eligible_successes : opt.succ;
                                    localFail = typeof ad.eligible_failures === 'number' ? ad.eligible_failures : opt.fail;
                                } else {
                                    localAlpha = opt.alpha; localBeta = opt.beta; localSucc = opt.succ; localFail = opt.fail;
                                }
                                checkinMsg.textContent = '✓ ' + (j.message || '本次打卡已同步。');
                            }).catch(function () {
                                localAlpha = snap.alpha; localBeta = snap.beta; localSucc = snap.succ; localFail = snap.fail;
                                btn.classList.remove('is-optimistic');
                                renderLadder(snap.ladder);
                                checkinMsg.textContent = '提交未完成，已恢复原状态，请稍后重试。';
                            }).then(function () {
                                allCheckBtns.forEach(function (b) { b.disabled = false; });
                            });
                        } else {
                            var optLocal = buildOptimisticLadder(spec.level, localAlpha, localBeta, localSucc, localFail, '本地试算（登录后自动持久化）');
                            localAlpha = optLocal.alpha; localBeta = optLocal.beta; localSucc = optLocal.succ; localFail = optLocal.fail;
                            renderLadder(optLocal.state);
                            checkinMsg.textContent = '✓ 已实时更新后验预览；登录后自动写入账号记录。';
                        }
                    });
                    allCheckBtns.push(btn);
                    checkinRow.appendChild(btn);
                });
                sec3.append(checkinRow, checkinMsg);
                actPane.appendChild(sec3);
            }

            // Domain-Specific 6-Barrier Closed-Loop Rescue (ZERO Energy copy leaking into Travel!)
            var barrierSpecs = lc.domain === 'travel' ? TRAVEL_BARRIER_SPECS : ENERGY_BARRIER_SPECS;
            var sec4 = doc.createElement('div');
            sec4.className = 'thx-sec';
            var h4 = doc.createElement('div'); h4.className = 'thx-sec-h';
            var t4 = doc.createElement('span'); t4.className = 'thx-sec-title';
            t4.textContent = lc.domain === 'travel' ? '路上遇到变化？' : '家里遇到什么困难？';
            var m4 = doc.createElement('span'); m4.className = 'thx-sec-meta';
            m4.textContent = '遇到阻力点一下，立刻给降幅微步或备选';
            h4.append(t4, m4);
            sec4.appendChild(h4);

            var bbar = doc.createElement('div'); bbar.className = 'thx-barrier-bar';
            var rbox = doc.createElement('div'); rbox.className = 'thx-rescue-box'; rbox.setAttribute('role', 'status');
            var bBtns = [];
            barrierSpecs.forEach(function (bs) {
                var btn = doc.createElement('button');
                btn.type = 'button';
                btn.className = 'thx-bchip';
                btn.dataset.barrier = bs.key;
                btn.textContent = bs.label;
                btn.addEventListener('click', function () {
                    bBtns.forEach(function (x) { x.classList.remove('active'); });
                    btn.classList.add('active');
                    var hdrs = authHeaders(doc);
                    if (hdrs || opts.fetch) {
                        rbox.textContent = '正在生成降幅替补方案…';
                        rbox.classList.add('show');
                        (opts.fetch || fetch)('/api/behavior/barrier-rescue', {
                            method: 'POST',
                            headers: Object.assign({ 'Content-Type': 'application/json' }, hdrs || {}),
                            body: JSON.stringify({
                                barrier: bs.key,
                                action_id: bctx.actionId,
                                action_title: bctx.actionTitle,
                                behavior_key: bctx.behaviorKey
                            })
                        }).then(function (r) { return r.json().then(function (j) { if (!r.ok) throw new Error('err'); return j; }); })
                        .then(function (j) {
                            var notes = (j.adaptation && Array.isArray(j.adaptation.coaching_notes)) ? j.adaptation.coaching_notes : [];
                            var steps = (j.adaptation && j.adaptation.step_down_variants) ? Object.values(j.adaptation.step_down_variants) : [];
                            var fb = (j.if_then_plan && j.if_then_plan.fallback) ? (' 弹性退路：' + j.if_then_plan.fallback) : '';
                            var lead = lc.domain === 'travel' ? bs.fallback : (notes[0] || bs.fallback);
                            rbox.textContent = lead + (lc.domain !== 'travel' && steps.length ? (' 推荐降幅微步：' + steps[0]) : '') + fb;
                            rbox.classList.add('show');
                        }).catch(function () {
                            rbox.textContent = bs.fallback;
                            rbox.classList.add('show');
                        });
                    } else {
                        rbox.textContent = bs.fallback;
                        rbox.classList.add('show');
                    }
                });
                bBtns.push(btn);
                bbar.appendChild(btn);
            });
            sec4.append(bbar, rbox);
            actPane.appendChild(sec4);
        }

        // ---- Tab 3: 4-Ledger Belief & Real Harness Gates ----
        if (belief || constraintApp || exposureId || harness) {
            var gateSuffix = '';
            if (harness && harness.gates && Object.keys(harness.gates).length) {
                var gv = Object.values(harness.gates);
                gateSuffix = ' · ' + gv.filter(function (v) { return v === true; }).length + '/' + gv.length;
            }
            var belPane = registerTab('belief', '🛡 依据与检查' + gateSuffix);

            var sec1 = doc.createElement('div');
            sec1.className = 'thx-sec';
            var h1 = doc.createElement('div'); h1.className = 'thx-sec-h';
            var t1 = doc.createElement('span'); t1.className = 'thx-sec-title';
            t1.textContent = '这次考虑了哪些条件';
            var m1 = doc.createElement('span'); m1.className = 'thx-sec-meta';
            m1.textContent = exposureId ? '已记录本次推荐' : '本次方案';
            h1.append(t1, m1);
            sec1.appendChild(h1);

            var chips1 = doc.createElement('div'); chips1.className = 'thx-chips';
            if (belief) {
                var pri = belief.effective_priority || 'balanced';
                var priMap = { balanced: '均衡', money: '省钱优先', environment: '减碳优先', eco: '减碳优先', comfort: '舒适优先', easy: '少折腾优先' };
                var cPri = doc.createElement('span'); cPri.className = 'thx-chip';
                cPri.textContent = '偏好：' + (priMap[pri] || pri);
                chips1.appendChild(cPri);

                var factKeys = Object.keys(belief.active_facts || {});
                if (factKeys.length) {
                    var cF = doc.createElement('span'); cF.className = 'thx-chip';
                    cF.textContent = '已知条件：' + factKeys.slice(0, 4).join('、');
                    chips1.appendChild(cF);
                }
                var b0 = Array.isArray(belief.baseline_habits) ? belief.baseline_habits : [];
                if (b0.length) {
                    var cB0 = doc.createElement('span'); cB0.className = 'thx-chip';
                    cB0.textContent = '已有习惯：' + b0.length + ' 项（不重复算增量）';
                    chips1.appendChild(cB0);
                }
                var excl = belief.active_exclusions || {};
                Object.keys(excl).slice(0, 4).forEach(function (k) {
                    var ev = excl[k] || {};
                    var scCn = { permanent: '永久', recurring: '周期', temporary: '临时', single_turn: '单次' }[ev.scope_type] || '限定';
                    var cEx = doc.createElement('span'); cEx.className = 'thx-chip excluded';
                    cEx.textContent = scCn + '避开：' + k + (ev.valid_until ? (' 至 ' + ev.valid_until) : '');
                    chips1.appendChild(cEx);
                });
                var recov = Array.isArray(belief.expired_or_lifted_constraints) ? belief.expired_or_lifted_constraints : [];
                if (recov.length) {
                    var cRec = doc.createElement('span'); cRec.className = 'thx-chip recovered';
                    cRec.textContent = '✓ 临时障碍已到期自动恢复：' + recov.slice(0, 3).join('、');
                    chips1.appendChild(cRec);
                }
            }
            if (constraintApp && Array.isArray(constraintApp.kept_ids)) {
                var cPool = doc.createElement('span'); cPool.className = 'thx-chip';
                var totalN = Array.isArray(constraintApp.candidate_ids) ? constraintApp.candidate_ids.length : constraintApp.kept_ids.length;
                cPool.textContent = '符合条件：' + constraintApp.kept_ids.length + ' / ' + totalN + ' 项';
                chips1.appendChild(cPool);
            }
            if (!chips1.childNodes.length) {
                var cDef = doc.createElement('span'); cDef.className = 'thx-chip';
                cDef.textContent = '本轮没有可展示的家庭条件或偏好记录。';
                chips1.appendChild(cDef);
            }
            sec1.appendChild(chips1);
            belPane.appendChild(sec1);

            var secG = doc.createElement('div');
            secG.className = 'thx-sec';
            var gTitle = doc.createElement('div'); gTitle.className = 'thx-sec-title';
            gTitle.style.marginBottom = '6px';
            gTitle.textContent = harness ? '出行方案检查' : '依据与估算';
            secG.appendChild(gTitle);
            var gChips = doc.createElement('div'); gChips.className = 'thx-chips';
            if (harness && harness.gates && Object.keys(harness.gates).length) {
                Object.keys(harness.gates).forEach(function (k) {
                    var ok = harness.gates[k] === true;
                    var chip = doc.createElement('span');
                    chip.className = 'thx-chip ' + (ok ? 'recovered' : 'excluded');
                    var gate = k.split('_')[0];
                    var names = {G1:'来源', G2:'天气与范围', G3:'碳排估算', G4:'隐私', G5:'排序', G6:'完整性'};
                    chip.textContent = (ok ? '✓ ' : '待核对 · ') + (names[gate] || gate);
                    gChips.appendChild(chip);
                });
            } else {
                var gOk = doc.createElement('span');
                gOk.className = 'thx-chip';
                gOk.textContent = '本轮未提供逐项检查结果。估算口径和来源可在方案中查看。';
                gChips.appendChild(gOk);
            }
            secG.appendChild(gChips);
            belPane.appendChild(secG);
        }

        // ---- Tab 4: Plan-and-Execute × ReAct × Reflexion ----
        if (execPlan || reflexion) {
            var planPane = registerTab('plan', '🧭 任务进度');
            var sec0 = doc.createElement('div');
            sec0.className = 'thx-sec';
            sec0.dataset.role = 'cognitive-plan';
            var h0 = doc.createElement('div'); h0.className = 'thx-sec-h';
            var t0 = doc.createElement('span'); t0.className = 'thx-sec-title';
            t0.textContent = '任务步骤和核对结果';
            var m0 = doc.createElement('span'); m0.className = 'thx-sec-meta';
            var metaParts = [];
            if (reflexion && reflexion.parallel_tool_batches > 0) metaParts.push('并行批次 ' + reflexion.parallel_tool_batches);
            if (execPlan && execPlan.replan_count > 0) metaParts.push('动态重规划 ' + execPlan.replan_count + ' 次');
            if (reflexion && reflexion.recalled_count > 0) metaParts.push('参考过往记录 ' + reflexion.recalled_count + ' 条');
            m0.textContent = metaParts.length ? metaParts.join(' · ') : '全局规划 + 自评核验';
            h0.append(t0, m0);
            sec0.appendChild(h0);

            if (execPlan && Array.isArray(execPlan.steps) && execPlan.steps.length) {
                var ul = doc.createElement('ul');
                ul.className = 'thx-plan-list';
                execPlan.steps.forEach(function (st) {
                    var li = doc.createElement('li');
                    var states = {
                        complete: ['✓', '已完成'], waiting_user: ['○', '等你确认'], partial: ['…', '部分完成'],
                        done: ['✓', '已完成'], completed: ['✓', '已完成'], success: ['✓', '已完成'],
                        pending: ['○', '待开始'], running: ['…', '进行中'], in_progress: ['…', '进行中'],
                        replanned: ['↻', '已调整'], failed: ['!', '未完成'], blocked: ['!', '受阻'],
                        skipped: ['–', '已跳过'], cancelled: ['–', '已取消'], unknown: ['?', '待核对']
                    };
                    var stCode = Object.prototype.hasOwnProperty.call(states, st.status) ? st.status : 'unknown';
                    li.className = 'thx-plan-item ' + stCode;
                    var left = doc.createElement('span'); left.className = 'thx-plan-left';
                    var icon = states[stCode][0];
                    left.textContent = icon + ' ' + String(st.step_id || '') + '. ' + String(st.title || '');
                    var right = doc.createElement('span'); right.className = 'thx-plan-badge';
                    var badgeText = states[stCode][1];
                    right.textContent = st.summary ? (badgeText + ' · ' + String(st.summary).slice(0, 40)) : badgeText;
                    li.append(left, right);
                    ul.appendChild(li);
                });
                sec0.appendChild(ul);
            }
            if (reflexion) {
                var rbar = doc.createElement('div');
                rbar.className = 'thx-reflex-bar';
                var evo = reflexion.evolution || {};
                var rParts = [(reflexion.revised ? '已修订 · ' : '') + (reflexion.verdict === 'complete' ? '自查通过' : '仍需核对')];
                if (reflexion.critique) rParts.push('评语：' + String(reflexion.critique).slice(0, 80));
                if (reflexion.saved_lesson) rParts.push('沉淀经验：' + String(reflexion.saved_lesson).slice(0, 90));
                if (evo.total_lessons > 0) rParts.push('经验库累计 ' + evo.total_lessons + ' 条（均置信 ' + Number(evo.avg_confidence || 0).toFixed(2) + '）');
                rbar.textContent = rParts.join(' ｜ ');
                sec0.appendChild(rbar);
            }
            planPane.appendChild(sec0);
        }

        // Single authoritative HTML report link in the dock bar itself!
        if (safeReportUrl(reportUrl)) {
            var rLink = doc.createElement('a');
            rLink.className = 'thx-report-link';
            rLink.href = reportUrl;
            rLink.target = '_blank';
            rLink.rel = 'noopener noreferrer';
            rLink.textContent = lc.domain === 'travel' ? '📊 完整出行 HTML 报告 ↗' : '📊 完整节能 HTML 报告 ↗';
            rightRow.appendChild(rLink);
        }
        if (tabs.length) {
            rightRow.appendChild(toggleBtn);
        }

        dock.append(brand, pillRow, rightRow);
        card.append(dock, body);

        // Auto-open ONLY on energy post_action (check-in/barrier coaching); confirmed defaults to 44px collapsed dock (U4-A)!
        if (lc.domain === 'energy' && lc.stage === 'post_action' && panes.action) {
            setOpenState(true, 'action');
        } else {
            setOpenState(false);
        }

        // Expose programmatic openTab for tests & quick-jump buttons
        card.openStudioTab = function (key) { setOpenState(true, key); };

        var studioSlot = host.querySelector('.msg-slot-studio');
        var footerSlot = host.querySelector('.msg-slot-footer, .message-feedback');
        if (studioSlot) studioSlot.appendChild(card);
        else if (footerSlot) host.insertBefore(card, footerSlot);
        else host.appendChild(card);

        return card;
    }

    return {
        STAGES: STAGES,
        BARRIER_SPECS: ENERGY_BARRIER_SPECS,
        ENERGY_BARRIER_SPECS: ENERGY_BARRIER_SPECS,
        TRAVEL_BARRIER_SPECS: TRAVEL_BARRIER_SPECS,
        resolveLifecycleStage: resolveLifecycleStage,
        mount: mount,
        version: 'theory-showcase-v2'
    };
});
