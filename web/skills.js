/*
 * skills.js —— 技能市场前端
 *
 * 目录来源:builtin(进程内已注册) / local(仓库内技能包) / installed(已安装) / remote(远程目录)
 * 安装来源语法:
 *   local:skills/<包名>            本地目录
 *   gh:owner/repo[/子目录][@分支]   GitHub 仓库
 *   url:https://…/包.zip           直链压缩包
 */
(function (global) {
    'use strict';

    const state = {
        view: 'discover',
        scope: 'all',
        query: '',
        category: 'all',
        kind: 'all',
        devMode: false,
        loading: false,
        lastLoadKey: '',
        entries: [],
        packs: [],
        faulty: {},
        permissionGrants: {},
        sequence: 0
    };
    const INTERNAL_DEV_SKILLS = new Set(['skill-creator', 'jev-decision', 'jev_decision']);
    const PACK_DEMO_PROMPTS = {
        travel: '从北京西站到天安门怎么去最环保',
        energy: '家里3口人，北京，有空调和冰箱，帮我制定一个家庭节能方案',
        policy: '北京居民阶梯电价标准是什么？'
    };
    let detailTrigger = null;
    const strings = value => Array.isArray(value) ? value.filter(item => typeof item === 'string') : [];

    function authHeaders() {
        const token = global.localStorage.getItem('green_agent_session_id');
        return token ? { 'Authorization': 'Bearer ' + token } : {};
    }

    function escapeHtml(value) {
        return String(value == null ? '' : value)
            .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
            .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
    }

    function toast(message, kind) {
        if (global.showFeedbackToast) {
            global.showFeedbackToast(message, kind || 'info');
            return;
        }
        console.log('[skills]', message);
    }

    async function api(path, options) {
        const response = await fetch(path, Object.assign({
            headers: Object.assign({ 'Content-Type': 'application/json' }, authHeaders()),
            cache: 'no-store'
        }, options || {}));
        let payload = {};
        try { payload = await response.json(); } catch (_) {}
        if (!response.ok) {
            // 错误信封是 {"ok":false,"error":{code,message}} —— 直接用 error 会渲染成 [object Object]
            const message = (window.StreamClient && window.StreamClient.extractErrorMessage)
                ? window.StreamClient.extractErrorMessage(payload, response.status)
                : (payload.error && payload.error.message) || payload.message || ('HTTP ' + response.status);
            const error = new Error(message);
            error.detail = payload.detail || payload;
            error.httpStatus = response.status;
            throw error;
        }
        return payload;
    }

    function scopeLabel(scope) {
        return { pack: '领域能力包', builtin: '内置', system: '系统指导', local: '仓库内', installed: '已安装', remote: '远程' }[scope] || scope;
    }

    function categoryLabel(category) {
        return {
            travel: '低碳出行', energy: '家庭节能', policy: '双碳政策', carbon: '碳管理',
            knowledge: '知识检索', lifestyle: '绿色生活', profile: '用户画像', reasoning: '智能推理',
            research: '研究', writing: '写作', report: '报告', general: '通用'
        }[category] || category || '综合';
    }

    function roleLabel(role, locked) {
        if (locked) return '核心守卫 · 不可跳过';
        return { critical: '核心必经', enrichment: '可选增强', guard: '安全门禁', delivery: '报告交付' }[role] || '执行节点';
    }

    function retrievalModeLabel(mode) {
        return {
            '3way_rrf_plus_ontology': '三路融合检索 + 本体知识图谱',
            'hybrid_rrf': '向量与关键词混合检索'
        }[mode] || mode || '三路融合检索';
    }

    function isInternalDevEntry(entry) {
        if (!entry || entry.kind === 'domain_pack') return false;
        const name = String(entry.name || '').toLowerCase();
        return INTERNAL_DEV_SKILLS.has(name) || String(entry.name_cn || '').includes('Jev');
    }

    function entryKey(entry) {
        if (!entry) return '';
        return entry.entry_id || (String(entry.scope || '') + ':' + String(entry.name || '') + ':' + String(entry.version || ''));
    }

    function isReadonlyGuidance(entry) {
        if (!entry || entry.kind === 'domain_pack') return false;
        return entry.execution_mode === 'readonly_guidance'
            || entry.scope === 'system'
            || entry.status === 'guidance'
            || entry.status === 'documentation';
    }

    function effectiveEntry(entry) {
        if (!entry || entry.kind === 'domain_pack') return entry;
        const override = entry.scope !== 'builtin' && entry.scope !== 'system' ? state.faulty[entry.name] : null;
        if (!override) return entry;
        return Object.assign({}, entry, {
            enabled: false,
            effective_active: false,
            admission_status: override.admission_status,
            status: override.admission_status,
            error_reason: override.error_reason
        });
    }

    function isFaultyEntry(entry) {
        const eff = effectiveEntry(entry);
        if (!eff || eff.kind === 'domain_pack' || eff.scope === 'builtin' || eff.scope === 'system') return false;
        const adm = String(eff.admission_status || '');
        const st = String(eff.status || '');
        if (adm === 'admission_rejected' || adm === 'error' || st === 'admission_rejected' || st === 'error') return true;
        if (eff.scope === 'installed' && eff.enabled && eff.effective_active === false) return true;
        return false;
    }

    function getErrorReasons(entry) {
        const eff = effectiveEntry(entry);
        const reasons = [];
        if (Array.isArray(eff && eff.error_reason)) {
            eff.error_reason.forEach(r => { if (r) reasons.push(String(r)); });
        } else if (eff && typeof eff.error_reason === 'string' && eff.error_reason.trim()) {
            reasons.push(eff.error_reason.trim());
        }
        if (!reasons.length && isFaultyEntry(eff)) {
            reasons.push(eff.admission_status || eff.status || 'admission_rejected');
        }
        return reasons;
    }

    function getPermissionMap(entry) {
        const perms = strings(entry && entry.permissions);
        const key = entryKey(entry);
        if (!state.permissionGrants[key]) {
            const map = {};
            perms.forEach(p => { map[p] = true; });
            state.permissionGrants[key] = map;
        }
        return state.permissionGrants[key];
    }

    function getDeniedPermissions(entry) {
        if (!entry || isReadonlyGuidance(entry)) return [];
        const perms = strings(entry.permissions);
        if (!perms.length) return [];
        const key = entryKey(entry);
        const map = state.permissionGrants[key];
        if (!map) return [];
        return perms.filter(p => map[p] === false);
    }

    function isRestrictedEntry(entry) {
        return getDeniedPermissions(entry).length > 0;
    }

    function matchesView(entry) {
        if (!entry) return false;
        if (state.view === 'packs') return entry.kind === 'domain_pack';
        if (state.view === 'mine') {
            if (entry.kind === 'domain_pack') return false;
            return entry.scope === 'installed' || entry.scope === 'builtin' || entry.scope === 'system' || isFaultyEntry(entry);
        }
        return true;
    }

    function visibleEntries() {
        return state.entries.filter(entry => (state.devMode || !isInternalDevEntry(entry)) && matchesView(entry));
    }

    function evaluateMutationResponse(payload, fallbackName) {
        if (!payload || typeof payload !== 'object' || Object.keys(payload).length === 0) {
            return {
                ok: false,
                name: fallbackName || '',
                status: 'admission_rejected',
                reasons: ['服务端返回空响应，操作未生效']
            };
        }
        const skill = (payload.skill && typeof payload.skill === 'object') ? payload.skill : payload;
        const name = skill.name || payload.name || fallbackName || '';
        const applied = (skill && skill.applied) || payload.applied || null;
        const appliedStatus = applied && typeof applied.status === 'string' ? applied.status : '';
        const admissionStatus = String(payload.admission_status || skill.admission_status || appliedStatus || '');
        const failureStatuses = new Set(['admission_rejected', 'error', 'bad_manifest', 'missing_entry', 'missing_files']);

        const reasons = [];
        const pushReason = value => {
            if (Array.isArray(value)) value.forEach(item => { if (item && !reasons.includes(String(item))) reasons.push(String(item)); });
            else if (typeof value === 'string' && value.trim() && !reasons.includes(value.trim())) reasons.push(value.trim());
        };
        pushReason(payload.error_reason);
        pushReason(skill.error_reason);
        if (applied) {
            pushReason(applied.errors);
            pushReason(applied.reason);
            pushReason(applied.error);
        }

        if (failureStatuses.has(admissionStatus) || failureStatuses.has(appliedStatus)) {
            return {
                ok: false,
                name: name,
                status: admissionStatus === 'error' || appliedStatus === 'error' ? 'error' : 'admission_rejected',
                reasons: reasons.length ? reasons : [admissionStatus || appliedStatus || 'admission_rejected']
            };
        }
        if (applied && applied.registration_empty) {
            return {
                ok: false,
                name: name,
                status: applied.host_first_shadowed ? 'shadowed' : 'empty_registration',
                reasons: reasons.length ? reasons : [applied.host_first_shadowed ? 'host_first_shadowed' : 'empty_registration']
            };
        }
        return { ok: true, name: name, status: admissionStatus || 'ok', reasons: reasons };
    }

    function packDemoPrompt(pack) {
        if (pack && Array.isArray(pack.sample_prompts) && pack.sample_prompts[0]) return String(pack.sample_prompts[0]);
        return PACK_DEMO_PROMPTS[(pack && pack.domain) || ''] || ('帮我体验' + ((pack && pack.name_cn) || '绿色低碳助手'));
    }

    function renderPackDagSvg(dag) {
        const nodes = Array.isArray(dag && dag.nodes) ? dag.nodes : [];
        if (!nodes.length) return '';
        const boxW = 148, boxH = 44, gapX = 28, padX = 16, padY = 18;
        const cols = Math.min(4, nodes.length);
        const rows = Math.ceil(nodes.length / cols);
        const width = padX * 2 + cols * boxW + Math.max(0, cols - 1) * gapX;
        const height = padY * 2 + rows * boxH + Math.max(0, rows - 1) * 32;
        const pos = {};
        const rects = nodes.map((n, idx) => {
            const r = Math.floor(idx / cols), c = idx % cols;
            const x = padX + c * (boxW + gapX), y = padY + r * (boxH + 32);
            pos[n.id] = { x: x + boxW / 2, y: y + boxH / 2, right: x + boxW, left: x, top: y, bottom: y + boxH };
            const fill = n.locked ? '#e3f4ea' : (n.role === 'enrichment' ? '#eef5fb' : '#ffffff');
            const stroke = n.locked ? '#157347' : (n.role === 'enrichment' ? '#3b7ea1' : '#b7d4c2');
            const title = (n.locked ? '🔒 ' : '') + String(n.label || n.id).slice(0, 14);
            return '<g class="pack-dag-node' + (idx === 0 ? ' is-selected' : '') + '" tabindex="0" role="button" data-dag-node-id="' + escapeHtml(n.id) + '" aria-label="查看编排节点 ' + escapeHtml(n.label || n.id) + '">' +
                '<rect x="' + x + '" y="' + y + '" width="' + boxW + '" height="' + boxH +
                '" rx="10" fill="' + fill + '" stroke="' + stroke + '" stroke-width="1.5"/>' +
                '<text x="' + (x + boxW / 2) + '" y="' + (y + 26) + '" text-anchor="middle" font-size="11.5" font-weight="600" fill="#173b2f">' +
                escapeHtml(title) + '</text></g>';
        }).join('');
        const edges = (Array.isArray(dag.edges) ? dag.edges : []).map(e => {
            const a = pos[e.from], b = pos[e.to];
            if (!a || !b) return '';
            const sameRow = Math.abs(a.y - b.y) < 4;
            const d = sameRow
                ? 'M ' + a.right + ' ' + a.y + ' L ' + (b.left - 4) + ' ' + b.y
                : 'M ' + a.x + ' ' + a.bottom + ' C ' + a.x + ' ' + (a.bottom + 16) + ', ' + b.x + ' ' + (b.top - 16) + ', ' + b.x + ' ' + (b.top - 4);
            return '<path d="' + d + '" fill="none" stroke="#5b9a7a" stroke-width="1.5" marker-end="url(#pack-arrow)"/>';
        }).join('');
        return '<svg class="pack-dag-svg" viewBox="0 0 ' + width + ' ' + height + '" role="group" aria-label="多技能编排流程图">' +
            '<defs><marker id="pack-arrow" markerWidth="8" markerHeight="6" refX="7" refY="3" orient="auto">' +
            '<polygon points="0 0, 8 3, 0 6" fill="#5b9a7a"/></marker></defs>' + edges + rects + '</svg>';
    }

    function renderPackCard(pack, index) {
        const hasHtml = !!(pack.report_capability && pack.report_capability.enabled);
        const pills = [
            '<span class="pack-pill">🧩 ' + (pack.skill_count || 0) + ' 步编排</span>',
            '<span class="pack-pill">🛡 ' + (pack.gate_count || 0) + ' 道核验</span>',
            hasHtml ? '<span class="pack-pill pack-pill-highlight">📊 交互报告</span>' : ''
        ].filter(Boolean).join('');
        const prompt = packDemoPrompt(pack);
        return '<div class="skill-card domain-pack-card" tabindex="0" role="group" aria-label="' + escapeHtml(pack.name_cn || pack.pack_id) +
            '" data-entry-index="' + index + '" data-name="' + escapeHtml(pack.pack_id) + '" data-kind="domain_pack">' +
            '<div class="skill-card-head"><span class="skill-category">' + escapeHtml(categoryLabel(pack.domain)) +
            '</span><span class="skill-scope-label pack-scope-badge">领域方案包</span></div>' +
            '<h3>' + escapeHtml(pack.name_cn || pack.pack_id) + '</h3>' +
            '<p class="pack-desc-clamp">' + escapeHtml(pack.description || '') + '</p>' +
            '<div class="pack-pills">' + pills + '</div>' +
            '<div class="skill-actions">' +
            '<button type="button" class="pack-try-btn" data-action="try-pack" data-prompt="' + escapeHtml(prompt) + '">查看示例</button>' +
            '<button type="button" class="ghost" data-action="detail" data-name="' + escapeHtml(pack.pack_id) + '">编排详情</button></div></div>';
    }

    function renderCategories() {
        const host = document.getElementById('skill-categories');
        if (!host) return;
        const values = [...new Set(visibleEntries().map(entry => entry.category || entry.domain || 'general'))].sort();
        if (state.category !== 'all' && !values.includes(state.category)) state.category = 'all';
        const chips = [['all', '全部'], ...values.map(value => [value, categoryLabel(value)])];
        host.innerHTML = chips.map(([value, label]) => '<button type="button" data-category="' +
            escapeHtml(value) + '" aria-pressed="' + String(state.category === value) + '">' +
            escapeHtml(label) + '</button>').join('');
    }

    function renderGrid() {
        const grid = document.getElementById('skill-grid');
        if (!grid) return;
        const entries = state.entries.map((entry, index) => ({entry, index})).filter(({entry}) => {
            if (!state.devMode && isInternalDevEntry(entry)) return false;
            if (!matchesView(entry)) return false;
            const catOk = state.category === 'all' || (entry.category || entry.domain || 'general') === state.category;
            const kindOk = state.kind === 'all' || (state.kind === 'pack' ? entry.kind === 'domain_pack' : entry.kind !== 'domain_pack');
            return catOk && kindOk;
        });
        if (state.view === 'mine') {
            entries.sort((a, b) => {
                const rank = item => isFaultyEntry(item.entry) ? 0 : (item.entry.scope === 'installed' ? 1 : (item.entry.scope === 'builtin' ? 2 : 3));
                return rank(a) - rank(b);
            });
        }
        const count = document.getElementById('skill-count');
        if (count) count.textContent = String(entries.length);
        grid.innerHTML = entries.length ? entries.map(({entry, index}) =>
            entry.kind === 'domain_pack' ? renderPackCard(entry, index) : renderCard(entry, index)
        ).join('') :
            '<div class="market-empty">没有匹配的技能或领域能力包。<button type="button" class="market-reset" data-market-reset>清除筛选</button></div>';
    }

    function renderCard(rawEntry, index) {
        const entry = effectiveEntry(rawEntry);
        const readonly = isReadonlyGuidance(entry);
        const faulty = isFaultyEntry(entry);
        const restricted = isRestrictedEntry(entry);
        const reasons = getErrorReasons(entry);
        const canInstall = !readonly && !faulty && entry.installable === true;
        const isBuiltin = entry.scope === 'builtin';
        const isInstalled = entry.scope === 'installed';
        const isExtension = isInstalled || entry.scope === 'local' || entry.scope === 'remote';
        const actions = [];

        const isPendingReview = entry.review_status === 'pending';
        const isRejectedReview = entry.review_status === 'rejected';
        if (faulty || isRejectedReview) {
            actions.push('<button type="button" class="ghost" data-action="try-skill" disabled aria-disabled="true">不可试用</button>');
            if (!isRejectedReview) {
                actions.push('<button type="button" class="ghost" data-action="retry" data-name="' + escapeHtml(entry.name) + '">重试</button>');
            }
            actions.push('<button type="button" class="ghost" data-action="rollback" data-name="' + escapeHtml(entry.name) + '">' +
                (isRejectedReview ? '确认回退' : '回退') + '</button>');
            actions.push('<button type="button" class="danger" data-action="uninstall" data-name="' + escapeHtml(entry.name) + '">移除</button>');
        } else if (isInstalled) {
            if (isPendingReview) {
                actions.push('<button type="button" class="ghost" data-action="update" disabled aria-disabled="true">审核中禁更新</button>');
            }
            actions.push('<button type="button" class="ghost" data-action="toggle" data-name="' +
                escapeHtml(entry.name) + '" data-enabled="' + (entry.enabled ? '1' : '0') + '">' +
                (entry.enabled ? '禁用' : '启用') + '</button>');
            actions.push('<button type="button" class="danger" data-action="uninstall" data-name="' +
                escapeHtml(entry.name) + '">卸载</button>');
        } else if (canInstall) {
            actions.push('<button type="button" data-action="install" data-source="' +
                escapeHtml(entry.source || '') + '" data-entry-index="' + index + '">安装</button>');
        } else {
            actions.push('<span class="skill-status">' + (readonly ? '只读指导' : (isBuiltin ? '内置生效中' : '已可使用')) + '</span>');
        }
        actions.push('<button type="button" class="ghost" data-action="detail" data-name="' +
            escapeHtml(entry.name) + '">详情</button>');

        const modeBadge = isBuiltin
            ? '<span class="skill-badge skill-badge-builtin">内置 · 只读</span>'
            : (readonly
                ? '<span class="skill-badge skill-badge-readonly">只读指导</span>'
                : '<span class="skill-badge skill-badge-executable">扩展 · 可执行</span>');
        const versionBadge = entry.version ? '<span class="skill-badge skill-badge-version">v' + escapeHtml(entry.version) + '</span>' : '';
        const reviewBadge = isPendingReview
            ? '<span class="skill-badge skill-badge-muted" data-review="pending">审核中</span>'
            : (isRejectedReview
                ? '<span class="skill-badge skill-badge-error" data-review="rejected">审核已驳回</span>'
                : (!isBuiltin && !faulty && entry.gate === 'approved'
                    ? '<span class="skill-badge skill-badge-active" data-review="approved">已通过人工审核</span>'
                    : ''));
        let stateBadge = '';
        if (faulty) {
            stateBadge = '<span class="skill-badge skill-badge-error" data-state="error">' +
                (entry.admission_status === 'shadowed' ? '被宿主覆盖' : '准入拒绝 / 异常') + '</span>';
        } else if (isBuiltin) {
            stateBadge = '<span class="skill-badge skill-badge-active" data-state="active">生效中</span>';
        } else if (isInstalled) {
            stateBadge = entry.enabled && entry.effective_active !== false
                ? '<span class="skill-badge skill-badge-active" data-state="active">已启用</span>'
                : '<span class="skill-badge skill-badge-muted" data-state="disabled">已停用</span>';
        } else if (canInstall) {
            stateBadge = '<span class="skill-badge skill-badge-muted" data-state="available">可安装</span>';
        }
        const restrictedBadge = restricted
            ? '<span class="skill-badge skill-badge-restricted" data-state="restricted">受限态</span>'
            : '';

        const actionTarget = (entry.action_target && entry.action_target.type)
            ? (entry.action_target.type + ':' + (entry.action_target.name || entry.name))
            : ((isBuiltin ? 'builtin' : (readonly ? 'system' : 'extension')) + ':' + entry.name);

        const cardClasses = [
            'skill-card',
            isInstalled && !faulty ? 'installed' : '',
            isBuiltin ? 'skill-card-builtin' : '',
            readonly ? 'skill-card-readonly' : '',
            faulty ? 'skill-card-faulty' : ''
        ].filter(Boolean).join(' ');

        return '<div class="' + cardClasses +
            '" tabindex="0" role="group" aria-label="' + escapeHtml(entry.name_cn || entry.name) +
            '" data-entry-index="' + index +
            '" data-entry-id="' + escapeHtml(entry.entry_id || '') +
            '" data-scope="' + escapeHtml(entry.scope || '') +
            '" data-version="' + escapeHtml(entry.version || '') +
            '" data-execution-mode="' + escapeHtml(readonly ? 'readonly_guidance' : 'executable') +
            '" data-effective-active="' + String(Boolean(!faulty && (entry.effective_active !== undefined ? entry.effective_active : (isBuiltin || (isInstalled && entry.enabled))))) +
            '" data-action-target="' + escapeHtml(actionTarget) +
            '" data-name="' + escapeHtml(entry.name) + '">' +
            '<div class="skill-card-head"><span class="skill-category">' + escapeHtml(categoryLabel(entry.category)) +
            '</span><span class="skill-scope-label">' + escapeHtml(scopeLabel(entry.scope)) + '</span></div>' +
            '<h3>' + escapeHtml(entry.name_cn || entry.name) + '</h3>' +
            '<div class="skill-badges-row">' + modeBadge + versionBadge + reviewBadge + stateBadge + restrictedBadge + '</div>' +
            '<p>' + escapeHtml(entry.description || '（无说明）') + '</p>' +
            ((faulty || isRejectedReview) ? '<div class="skill-error-banner" role="alert">' +
                (isRejectedReview ? '已驳回：' : '未生效：') + escapeHtml(reasons.join('；') || entry.rejection_reason || '未通过审核') + '</div>' : '') +
            (restricted && !faulty ? '<div class="skill-restricted-notice">已拒绝部分权限，当前处于受限态。</div>' : '') +
            (entry.when_to_use && !faulty ? '<div class="skill-when">适用：' +
                escapeHtml(String(entry.when_to_use).slice(0, 88)) + '</div>' : '') +
            '<div class="skill-actions">' + actions.join('') + '</div>' +
            '</div>';
    }

    /* ---------------- 详情弹窗 ---------------- */

    function closeDetail() {
        const overlay = document.getElementById('skill-detail-overlay');
        if (overlay) overlay.remove();
        document.removeEventListener('keydown', detailKeydown);
        if (detailTrigger && detailTrigger.isConnected) detailTrigger.focus();
        detailTrigger = null;
    }

    function detailKeydown(event) {
        if (event.key === 'Escape') { event.preventDefault(); closeDetail(); }
        if (event.key === 'Tab') {
            const overlay = document.getElementById('skill-detail-overlay');
            const controls = overlay ? Array.from(overlay.querySelectorAll('button:not(:disabled), a[href], input, select, textarea, [tabindex="0"]')).filter(el => el.getClientRects().length) : [];
            if (!controls.length) return;
            if (event.shiftKey && document.activeElement === controls[0]) { event.preventDefault(); controls[controls.length - 1].focus(); }
            else if (!event.shiftKey && document.activeElement === controls[controls.length - 1]) { event.preventDefault(); controls[0].focus(); }
        }
    }

    function preview(promptText) {
        const sample = String(promptText || '').trim();
        if (!sample) return;
        const trigger = detailTrigger || document.activeElement;
        closeDetail();
        detailTrigger = trigger;
        const overlay = document.createElement('div');
        overlay.className = 'auth-modal-overlay';
        overlay.id = 'skill-detail-overlay';
        overlay.innerHTML =
            '<div class="auth-modal-content skill-detail" role="dialog" aria-modal="true" aria-labelledby="skill-detail-title">' +
            '<h2 id="skill-detail-title">提问示例</h2>' +
            '<p class="skill-desc" data-role="sample"></p>' +
            '<p class="skill-meta">仅供参考，不会发送或记入你的资料。去对话后，请自行输入真实需求。</p>' +
            '<div class="skill-actions"><button type="button" class="ghost" data-role="close">返回市场</button>' +
            '<button type="button" data-role="ask" title="▶ 立即在对话中试用（手动输入）">去对话提问</button></div></div>';
        overlay.querySelector('[data-role="sample"]').textContent = sample;
        overlay.onclick = event => { if (event.target === overlay) closeDetail(); };
        overlay.querySelector('[data-role="close"]').addEventListener('click', closeDetail);
        overlay.querySelector('[data-role="ask"]').addEventListener('click', () => {
            closeDetail();
            document.querySelector('.tab[data-tab="chat"]')?.click();
            document.getElementById('message-input')?.focus();
        });
        document.body.appendChild(overlay);
        document.addEventListener('keydown', detailKeydown);
        overlay.querySelector('[data-role="close"]').focus();
    }

    function openPackDetail(pack) {
        const trigger = document.activeElement;
        closeDetail();
        detailTrigger = trigger;
        const overlay = document.createElement('div');
        overlay.className = 'auth-modal-overlay';
        overlay.id = 'skill-detail-overlay';
        overlay.onclick = (event) => { if (event.target === overlay) closeDetail(); };
        const dag = pack.orchestration_dag || {};
        const dagNodes = Array.isArray(dag.nodes) ? dag.nodes : [];
        const gatesHtml = (dag.gates || []).map(g => '<li><strong>' + escapeHtml(g.label || g.id) + '</strong></li>').join('');
        const skillsHtml = (pack.skills || []).map(s => '<li><strong>' + escapeHtml(s.name_cn || s.id) + '</strong>' +
            ' <span class="pack-role">' + escapeHtml(roleLabel(s.role, s.mandatory)) + '</span></li>').join('');
        const mcpHtml = (pack.mcp_bindings || []).map(m => '<li><strong>' + escapeHtml(m.server) + '</strong>：' +
            (m.tools || []).map(t => '<code>' + escapeHtml(t) + '</code>').join(' ') + '</li>').join('');
        const kb = pack.knowledge_bindings || {};
        const dagJson = JSON.stringify(pack.orchestration_dag || {}, null, 2);
        const demoPrompt = packDemoPrompt(pack);
        overlay.innerHTML =
            '<div class="auth-modal-content skill-detail pack-detail-modal" role="dialog" aria-modal="true" aria-labelledby="skill-detail-title">' +
            '<div class="pack-modal-head"><div><h2 id="skill-detail-title">' + escapeHtml(pack.name_cn || pack.pack_id) + '</h2>' +
            '<div class="skill-meta">领域方案包 · v' + escapeHtml(pack.version || '1.0.0') + ' · ' + escapeHtml(categoryLabel(pack.domain)) + '</div></div>' +
            '<button type="button" class="pack-modal-x" data-role="close" aria-label="关闭弹窗">✕</button></div>' +
            '<div class="skill-desc">' + escapeHtml(pack.description || '') + '</div>' +
            '<section class="pack-detail-section"><h3>交互式多技能编排流程（点击节点查看详情）</h3>' +
            '<div class="pack-dag-legend"><span>🔒 核心守卫（不可跳过）</span><span>🧩 必经步骤</span><span>✨ 可选增强</span></div>' +
            renderPackDagSvg(dag) +
            '<div class="pack-node-inspector" id="pack-node-inspector" role="status">点击上方任意流程节点，查看该步骤的职责与门禁约束。</div></section>' +
            '<section class="pack-detail-section"><h3>包含能力清单（' + (pack.skill_count || 0) + ' 项）</h3><ul class="pack-bullet-list">' + skillsHtml + '</ul></section>' +
            (gatesHtml ? '<section class="pack-detail-section"><h3>安全与准确性核验门禁（自动修复 ≤' + (dag.max_repair_passes || 2) + ' 轮）</h3><ul class="pack-bullet-list">' + gatesHtml + '</ul></section>' : '') +
            '<details class="pack-json-box"><summary>查看底层知识库、MCP 与 JSON 编排架构（高级）</summary>' +
            '<ul class="pack-bullet-list" style="margin-top:8px;">' +
            '<li><strong>检索模式</strong>：' + escapeHtml(retrievalModeLabel(kb.retrieval_mode)) + '</li>' +
            '<li><strong>本体知识域</strong>：' + escapeHtml((kb.neo4j_ontology_domains || []).join('、') || '通用') + '</li>' +
            '<li><strong>权威语料</strong>：' + escapeHtml((kb.curated_docs || []).join('；') || '全库') + '</li>' +
            mcpHtml + '</ul>' +
            '<pre tabindex="0"><code>' + escapeHtml(dagJson) + '</code></pre></details>' +
            '<div class="skill-actions pack-modal-footer">' +
            '<button type="button" class="pack-try-btn" data-role="try-pack">查看示例</button>' +
            '<button type="button" class="ghost" data-role="close">关闭</button></div></div>';
        function inspectNode(nodeId) {
            const node = dagNodes.find(n => n.id === nodeId) || dagNodes[0];
            if (!node) return;
            overlay.querySelectorAll('.pack-dag-node').forEach(g => g.classList.toggle('is-selected', g.dataset.dagNodeId === node.id));
            const box = overlay.querySelector('#pack-node-inspector');
            if (!box) return;
            const skillMeta = (pack.skills || []).find(s => s.id === node.id || s.name_cn === node.label);
            const rLabel = roleLabel(node.role, node.locked);
            box.textContent = '当前节点：' + (node.label || node.id) + ' · ' + rLabel +
                (skillMeta && skillMeta.description ? ' — ' + skillMeta.description : (node.locked ? '（系统强制执行，保障碳排与约束口径真实可核查）' : '（按需编排执行）'));
        }
        if (dagNodes.length) inspectNode(dagNodes[0].id);
        overlay.querySelectorAll('.pack-dag-node').forEach(g => {
            g.addEventListener('click', () => inspectNode(g.dataset.dagNodeId));
            g.addEventListener('keydown', ev => { if (ev.key === 'Enter' || ev.key === ' ') { ev.preventDefault(); inspectNode(g.dataset.dagNodeId); } });
        });
        overlay.querySelectorAll('[data-role="close"]').forEach(btn => btn.addEventListener('click', closeDetail));
        const tryBtn = overlay.querySelector('[data-role="try-pack"]');
        if (tryBtn) tryBtn.addEventListener('click', () => preview(demoPrompt));
        document.body.appendChild(overlay);
        document.addEventListener('keydown', detailKeydown);
        (tryBtn || overlay.querySelector('[data-role="close"]')).focus({ preventScroll: true });
    }

    function openDetail(rawEntry) {
        if (!rawEntry || typeof rawEntry !== 'object') return;
        if (rawEntry.kind === 'domain_pack') { openPackDetail(rawEntry); return; }
        const entry = effectiveEntry(rawEntry);
        const readonly = isReadonlyGuidance(entry);
        const faulty = isFaultyEntry(entry);
        const reasons = getErrorReasons(entry);
        const perms = readonly ? [] : strings(entry.permissions);
        const permMap = perms.length ? getPermissionMap(entry) : {};
        const denied = getDeniedPermissions(entry);

        const trigger = document.activeElement;
        closeDetail();
        detailTrigger = trigger;
        const overlay = document.createElement('div');
        overlay.className = 'auth-modal-overlay';
        overlay.id = 'skill-detail-overlay';
        overlay.onclick = (event) => { if (event.target === overlay) closeDetail(); };

        const rows = [];
        const addRow = (label, value) => {
            if (value === undefined || value === null || value === '' ) return;
            rows.push('<dt>' + escapeHtml(label) + '</dt><dd>' + escapeHtml(value) + '</dd>');
        };
        addRow('标识', entry.name);
        addRow('版本', entry.version);
        addRow('来源', scopeLabel(entry.scope) + (entry.scope === 'installed' ? '（已安装）' : (entry.scope === 'builtin' ? '（内置 · 只读）' : '')));
        addRow('执行模式', readonly ? '只读指导（无脚本/无工具调用）' : '可执行技能');
        addRow('实际生效', faulty ? '未生效（' + reasons.join('；') + '）' : (entry.effective_active === false ? '未生效' : '生效中'));
        addRow('分类', entry.category);
        addRow('作者', entry.author);
        addRow('许可', entry.license);
        addRow('依赖工具', readonly ? '无' : strings(entry.tools).join('、'));
        if (!readonly) addRow('申请权限', perms.join('、') || '无');
        addRow('触发短语', entry.when_to_use);
        addRow('安装源', entry.source);
        addRow('校验和', entry.checksum);
        addRow('主页', entry.homepage);
        addRow('标签', strings(entry.tags).join('、'));
        if (Array.isArray(entry.origins)) addRow('全部来源', entry.origins.filter(item => item && typeof item === 'object').map(item => scopeLabel(item.scope) + ' · ' + item.name + ' · v' + item.version).join('\n'));

        let securityBlock = '';
        if (faulty) {
            securityBlock = '<div class="skill-error-banner" role="alert"><strong>准入校验未通过 / 运行异常</strong><br/>原因：' +
                escapeHtml(reasons.join('；')) + '。已阻止生效，可重试、回退或移除该扩展。</div>';
        } else if (readonly) {
            securityBlock = '<div class="skill-readonly-notice" data-role="readonly-notice"><strong>只读指导技能</strong>：仅提供规范与方法说明，无脚本执行、无工具调用，无需权限授权。</div>';
        } else if (perms.length) {
            const checksHtml = perms.map(p => {
                const checked = permMap[p] !== false;
                return '<label class="skill-perm-item"><input type="checkbox" data-perm="' + escapeHtml(p) + '"' +
                    (checked ? ' checked' : '') + ' /><span>' + escapeHtml(p) + '</span></label>';
            }).join('');
            securityBlock =
                '<fieldset class="skill-perm-checklist" data-role="perm-checklist"><legend>逐项权限授权（可执行技能）</legend>' +
                checksHtml +
                '<div class="skill-restricted-notice" data-role="restricted-notice"' + (denied.length ? '' : ' hidden') + '>' +
                '<span class="skill-badge skill-badge-restricted" data-state="restricted">受限态</span> ' +
                '已拒绝部分权限（<span data-role="denied-list">' + escapeHtml(denied.join('、')) + '</span>），该技能将处于受限态，相关能力不可调用。</div>' +
                '</fieldset>';
        }

        const actions = ['<button type="button" class="ghost" data-role="close">关闭</button>'];
        if (faulty) {
            actions.push('<button type="button" class="ghost" data-role="try-skill" disabled aria-disabled="true">不可试用</button>');
            actions.push('<button type="button" class="ghost" data-role="retry">重试</button>');
            actions.push('<button type="button" class="ghost" data-role="rollback">回退</button>');
            actions.push('<button type="button" class="danger" data-role="uninstall">移除</button>');
        } else if (entry.scope === 'installed') {
            actions.push('<button type="button" class="ghost" data-role="toggle" data-enabled="' +
                (entry.enabled ? '1' : '0') + '">' + (entry.enabled ? '禁用' : '启用') + '</button>');
            actions.push('<button type="button" class="danger" data-role="uninstall">卸载</button>');
        } else if (!readonly && entry.installable) {
            actions.push('<button type="button" data-role="install">安装</button>');
        }

        overlay.innerHTML =
            '<div class="auth-modal-content skill-detail" role="dialog" aria-modal="true" aria-labelledby="skill-detail-title">' +
            '<h2 id="skill-detail-title">' + escapeHtml(entry.name_cn || entry.name) + '</h2>' +
            '<div class="skill-meta">v' + escapeHtml(entry.version || '-') + ' · ' +
            escapeHtml(scopeLabel(entry.scope)) + ' · ' + (readonly ? '只读指导' : (entry.scope === 'builtin' ? '内置 · 只读' : '扩展 · 可执行')) + '</div>' +
            '<div class="skill-desc">' + escapeHtml(entry.description || '（无说明）') + '</div>' +
            securityBlock +
            '<dl>' + rows.join('') + '</dl>' +
            '<section class="skill-files" aria-label="技能包文件"><h3>技能包文件</h3>' +
            '<div class="skill-file-origins"></div><p class="skill-file-status" role="status">正在读取文件目录…</p>' +
            '<div class="skill-file-browser"><nav class="skill-file-tree" aria-label="文件目录"></nav>' +
            '<div class="skill-file-preview"><p class="skill-file-meta"></p><pre tabindex="0"><code></code></pre></div></div></section>' +
            '<div class="skill-actions">' + actions.join('') + '</div>' +
            '</div>';

        overlay.querySelectorAll('input[type="checkbox"][data-perm]').forEach(box => {
            box.addEventListener('change', () => {
                const map = getPermissionMap(entry);
                map[box.dataset.perm] = box.checked;
                const nowDenied = getDeniedPermissions(entry);
                const notice = overlay.querySelector('[data-role="restricted-notice"]');
                const deniedList = overlay.querySelector('[data-role="denied-list"]');
                if (deniedList) deniedList.textContent = nowDenied.join('、');
                if (notice) notice.hidden = nowDenied.length === 0;
                renderGrid();
            });
        });

        overlay.querySelectorAll('button[data-role]').forEach((button) => {
            button.addEventListener('click', async () => {
                const role = button.dataset.role;
                if (button.disabled) return;
                closeDetail();
                if (role === 'install') installSkill(entry.source, entry.name);
                else if (role === 'uninstall') uninstallSkill(entry.name);
                else if (role === 'toggle') toggleSkill(entry.name, button.dataset.enabled === '1');
                else if (role === 'retry') retrySkill(entry.name);
                else if (role === 'rollback') rollbackSkill(entry.name);
            });
        });
        document.body.appendChild(overlay);
        document.addEventListener('keydown', detailKeydown);
        overlay.querySelector('[data-role="close"]').focus({ preventScroll: true });
        browseFiles(overlay, entry);
    }

    async function browseFiles(overlay, entry, originId) {
        const section = overlay.querySelector('.skill-files');
        const token = global.localStorage.getItem('green_agent_session_id');
        const seq = (section._sequence || 0) + 1; section._sequence = seq;
        const current = () => overlay.isConnected && section._sequence === seq && token === global.localStorage.getItem('green_agent_session_id');
        const status = section.querySelector('.skill-file-status');
        const tree = section.querySelector('.skill-file-tree');
        const code = section.querySelector('code');
        const meta = section.querySelector('.skill-file-meta');
        const originBox = section.querySelector('.skill-file-origins');
        tree.replaceChildren(); code.textContent = ''; meta.textContent = ''; status.textContent = '正在读取文件目录…';
        if (!entry.entry_id) { status.textContent = '当前目录版本尚未提供文件浏览标识，请刷新页面。'; return; }
        try {
            const params = new URLSearchParams({entry_id: entry.entry_id});
            if (originId) params.set('origin_id', originId);
            const payload = await api('/api/skills/files?' + params);
            if (!current()) return;
            originBox.replaceChildren();
            (Array.isArray(payload.origins) ? payload.origins : []).forEach(origin => {
                const button = document.createElement('button'); button.type = 'button'; button.className = 'ghost';
                button.textContent = origin.label || origin.name || '来源';
                button.setAttribute('aria-pressed', String(origin.origin_id === payload.origin_id));
                button.addEventListener('click', () => browseFiles(overlay, entry, origin.origin_id)); originBox.appendChild(button);
            });
            if (payload.available === false) {
                status.textContent = payload.reason || '此来源没有可浏览的本地快照。';
                if (typeof payload.source_url === 'string' && /^https:\/\/github\.com\//.test(payload.source_url)) {
                    const link = document.createElement('a'); link.href = payload.source_url; link.target = '_blank'; link.rel = 'noopener noreferrer';
                    link.textContent = '查看源仓库'; tree.appendChild(link);
                }
                return;
            }
            const files = Array.isArray(payload.files) ? payload.files : [];
            status.textContent = files.length ? '只读浏览 · v' + (payload.version || '-') + (payload.truncated ? ' · 目录达到显示上限，部分文件未列出' : '') : '当前技能包没有可浏览的文件。';
            let selection = 0;
            async function preview(file, button) {
                const mine = ++selection;
                tree.querySelectorAll('button').forEach(b => b.setAttribute('aria-pressed', String(b === button)));
                code.textContent = '读取中…'; meta.textContent = file.path || '';
                if (!file.previewable) { code.textContent = file.reason || '此文件不提供文本预览。'; return; }
                try {
                    const args = new URLSearchParams({entry_id: entry.entry_id, origin_id: payload.origin_id, path: file.path, sha256: file.sha256});
                    const data = await api('/api/skills/file?' + args);
                    if (!current() || mine !== selection) return;
                    meta.textContent = data.path + ' · ' + data.size + ' 字节 · SHA-256 ' + data.sha256;
                    code.textContent = typeof data.content === 'string' ? data.content : '未返回文本内容。';
                } catch (error) {
                    if (current() && mine === selection) code.textContent = error.message + (error.httpStatus === 409 ? ' 请关闭后重新打开该技能。' : '');
                }
            }
            const buttons = [];
            files.forEach(file => {
                const button = document.createElement('button'); button.type = 'button'; button.className = 'ghost skill-file-item';
                button.textContent = file.path; button.title = file.path + ' · ' + file.size + ' 字节';
                button.addEventListener('click', () => preview(file, button)); tree.appendChild(button); buttons.push(button);
            });
            const first = files.findIndex(f => f.path === 'SKILL.md' && f.previewable);
            const initial = first >= 0 ? first : files.findIndex(f => f.previewable);
            if (initial >= 0) preview(files[initial], buttons[initial]);
        } catch (error) { if (current()) status.textContent = '文件目录读取失败：' + error.message; }
    }

    async function loadSkillMarket() {
        const grid = document.getElementById('skill-grid');
        if (!grid) return;
        const loadKey = `${state.scope}::${state.query}`;
        if (state.loading && state.lastLoadKey === loadKey) return;
        state.lastLoadKey = loadKey;
        const sequence = ++state.sequence;
        const token = global.localStorage.getItem('green_agent_session_id');
        closeDetail();
        state.loading = true;
        grid.innerHTML = '<p class="market-empty">加载中…</p>';
        try {
            const params = new URLSearchParams();
            if (state.query) params.set('q', state.query);
            if (state.scope) params.set('scope', state.scope);
            const payload = await api('/api/skills?' + params.toString());
            if (sequence !== state.sequence || token !== global.localStorage.getItem('green_agent_session_id')) return;
            const skills = Array.isArray(payload.skills) ? payload.skills.filter(item => item && typeof item.name === 'string') : [];
            const packs = Array.isArray(payload.packs) ? payload.packs.filter(item => item && typeof item.pack_id === 'string') : [];
            state.packs = packs;
            if (state.scope === 'pack') {
                state.entries = packs;
            } else if (state.scope === 'all') {
                state.entries = packs.concat(skills);
            } else {
                state.entries = skills;
            }
            renderCategories();
            renderGrid();
        } catch (error) {
            if (sequence !== state.sequence || token !== global.localStorage.getItem('green_agent_session_id')) return;
            state.entries = [];
            const count = document.getElementById('skill-count');
            if (count) count.textContent = '—';
            const categories = document.getElementById('skill-categories');
            if (categories) categories.innerHTML = '';
            grid.innerHTML = error.httpStatus === 401 ?
                '<div class="market-empty market-login-state"><strong>登录后查看技能目录</strong><p>登录后可查看审核通过的技能、版本和使用方式。</p><button type="button" class="market-reset" data-market-login>登录或注册</button></div>' :
                '<p class="market-empty">技能目录加载失败：' + escapeHtml(error.message) + '</p>';
        } finally {
            if (sequence === state.sequence) state.loading = false;
        }
    }

    async function installSkill(source, fallbackName) {
        if (!source) { toast('请填写安装来源', 'info'); return; }
        toast('正在安装…', 'info');
        try {
            const payload = await api('/api/skills/install', {
                method: 'POST',
                body: JSON.stringify({ source: source })
            });
            const verdict = evaluateMutationResponse(payload, fallbackName || source);
            const name = verdict.name || fallbackName || source;
            if (!verdict.ok) {
                state.faulty[name] = {
                    admission_status: verdict.status,
                    error_reason: verdict.reasons,
                    enabled: false,
                    effective_active: false
                };
                toast('安装未生效（' + name + '）：' + verdict.reasons.join('；'), 'error');
            } else {
                delete state.faulty[name];
                toast('已安装 ' + name, 'success');
            }
            await loadSkillMarket();
        } catch (error) {
            const detail = error.detail && (error.detail.errors || error.detail.violations || error.detail.hint);
            toast('安装失败：' + error.message + (detail ? '（' + (Array.isArray(detail) ? detail.join('；') : detail) + '）' : ''), 'error');
        }
    }

    async function uninstallSkill(name) {
        try {
            await api('/api/skills/uninstall', { method: 'POST', body: JSON.stringify({ name: name }) });
            delete state.faulty[name];
            toast('已移除 ' + name, 'success');
            await loadSkillMarket();
        } catch (error) {
            toast('卸载失败：' + error.message, 'error');
        }
    }

    async function retrySkill(name) {
        if (!name) return;
        toast('正在重试 ' + name + '…', 'info');
        try {
            const payload = await api('/api/skills/update', {
                method: 'POST',
                body: JSON.stringify({ name: name })
            });
            const verdict = evaluateMutationResponse(payload, name);
            if (!verdict.ok) {
                state.faulty[name] = {
                    admission_status: verdict.status,
                    error_reason: verdict.reasons,
                    enabled: false,
                    effective_active: false
                };
                toast('重试未通过（' + name + '）：' + verdict.reasons.join('；'), 'error');
            } else {
                delete state.faulty[name];
                toast('已恢复并启用 ' + name, 'success');
            }
            await loadSkillMarket();
        } catch (error) {
            toast('重试失败：' + error.message, 'error');
        }
    }

    async function rollbackSkill(name) {
        if (!name) return;
        try {
            await api('/api/skills/rollback', {
                method: 'POST',
                body: JSON.stringify({ name: name })
            });
            delete state.faulty[name];
            toast('已回退 ' + name + '（不影响内置技能）', 'success');
            await loadSkillMarket();
        } catch (error) {
            toast('回退失败：' + error.message, 'error');
        }
    }

    async function toggleSkill(name, enabled) {
        try {
            const payload = await api('/api/skills/toggle', {
                method: 'POST',
                body: JSON.stringify({ name: name, enabled: !enabled })
            });
            const verdict = evaluateMutationResponse(payload, name);
            if (!verdict.ok) {
                state.faulty[name] = {
                    admission_status: verdict.status,
                    error_reason: verdict.reasons,
                    enabled: false,
                    effective_active: false
                };
                toast('操作未生效（' + name + '）：' + verdict.reasons.join('；'), 'error');
            } else {
                delete state.faulty[name];
                toast((enabled ? '已禁用 ' : '已启用 ') + name, 'success');
            }
            await loadSkillMarket();
        } catch (error) {
            toast('操作失败：' + error.message, 'error');
        }
    }

    async function runDoctor() {
        try {
            const payload = await api('/api/skills/doctor');
            const packages = payload.packages || [];
            if (!packages.length) { toast('没有已安装的技能包', 'info'); return; }
            const broken = packages.filter(p => !p.ok);
            const warned = packages.filter(p => p.ok && (p.warnings || []).length);
            const lines = packages.map(p => p.name + '：' + (p.ok ? '正常' : '异常') +
                (p.warnings && p.warnings.length ? '（' + p.warnings.join('；') + '）' : '') +
                (p.problems && p.problems.length ? '（' + p.problems.join('；') + '）' : ''));
            toast('技能自检：' + (broken.length ? broken.length + ' 个异常' : '全部正常') +
                (warned.length ? '，' + warned.length + ' 个有提醒' : ''), broken.length ? 'error' : 'success');
            console.log('[skills] doctor\n' + lines.join('\n'));
        } catch (error) {
            toast('自检失败：' + error.message, 'error');
        }
    }

    async function refreshCatalog() {
        try {
            const payload = await api('/api/skills/catalog/refresh', { method: 'POST', body: '{}' });
            toast('远程目录已刷新（' + (payload.count || 0) + ' 条）', 'success');
            state.scope = 'remote';
            const scopeSelect = document.getElementById('skill-scope');
            if (scopeSelect) scopeSelect.value = 'remote';
            await loadSkillMarket();
        } catch (error) {
            toast('刷新失败：' + error.message, 'error');
        }
    }

    function setView(view) {
        if (!['discover', 'packs', 'mine'].includes(view)) view = 'discover';
        state.view = view;
        const bar = document.getElementById('skill-views');
        if (bar) {
            bar.querySelectorAll('button[data-view]').forEach(btn => {
                const active = btn.dataset.view === view;
                btn.classList.toggle('active', active);
                btn.setAttribute('aria-selected', String(active));
            });
        }
        renderCategories();
        renderGrid();
    }

    function bind() {
        const grid = document.getElementById('skill-grid');
        if (grid && grid.dataset.marketBound) return;
        const views = document.getElementById('skill-views');
        if (views && !views.dataset.marketBound) {
            views.dataset.marketBound = '1';
            views.addEventListener('click', event => {
                const btn = event.target.closest('button[data-view]');
                if (!btn) return;
                setView(btn.dataset.view);
            });
        }
        if (grid && !grid.dataset.marketBound) {
            grid.dataset.marketBound = '1';
            grid.addEventListener('keydown', event => {
                if (event.target.matches('.skill-card') && (event.key === 'Enter' || event.key === ' ')) {
                    event.preventDefault(); openDetail(state.entries[Number(event.target.dataset.entryIndex)]);
                }
            });
            grid.addEventListener('click', (event) => {
                if (event.target.closest('[data-market-login]')) {
                    if (typeof global.showAuthModal === 'function') global.showAuthModal('login');
                    return;
                }
                if (event.target.closest('[data-market-reset]')) {
                    state.category = 'all'; state.scope = 'all'; state.query = '';
                    setView('discover');
                    const search = document.getElementById('skill-search');
                    const scope = document.getElementById('skill-scope');
                    if (search) search.value = '';
                    if (scope) scope.value = 'all';
                    loadSkillMarket();
                    return;
                }
                const button = event.target.closest('button[data-action]');
                if (button) {
                    if (button.disabled) return;
                    const action = button.dataset.action;
                    if (action === 'install') {
                        const card = button.closest('.skill-card');
                        const entry = card ? state.entries[Number(card.dataset.entryIndex)] : null;
                        if (entry && !isReadonlyGuidance(entry) && strings(entry.permissions).length > 0) {
                            openDetail(entry);
                        } else {
                            installSkill(button.dataset.source, entry && entry.name);
                        }
                    }
                    else if (action === 'uninstall') uninstallSkill(button.dataset.name);
                    else if (action === 'toggle') toggleSkill(button.dataset.name, button.dataset.enabled === '1');
                    else if (action === 'retry') retrySkill(button.dataset.name);
                    else if (action === 'rollback') rollbackSkill(button.dataset.name);
                    else if (action === 'try-pack') preview(button.dataset.prompt);
                    else if (action === 'detail') {
                        const entry = state.entries[Number(button.closest('.skill-card').dataset.entryIndex)];
                        if (entry) openDetail(entry);
                    }
                    return;
                }
                // 点卡片本体 → 打开详情(原来点卡片没反应,只能干看着)
                const card = event.target.closest('.skill-card');
                if (card) {
                    const entry = state.entries[Number(card.dataset.entryIndex)];
                    if (entry) openDetail(entry);
                }
            });
        }
        const categories = document.getElementById('skill-categories');
        if (categories && !categories.dataset.marketBound) {
            categories.dataset.marketBound = '1';
            categories.addEventListener('click', event => {
                const chip = event.target.closest('button[data-category]');
                if (!chip) return;
                state.category = chip.dataset.category;
                renderCategories();
                renderGrid();
            });
        }
        const search = document.getElementById('skill-search');
        if (search) {
            let timer = null;
            search.addEventListener('input', () => {
                clearTimeout(timer);
                timer = setTimeout(() => {
                    state.query = search.value.trim();
                    loadSkillMarket();
                }, 260);
            });
        }
        const scope = document.getElementById('skill-scope');
        if (scope) {
            scope.addEventListener('change', () => {
                state.scope = scope.value;
                loadSkillMarket();
            });
        }
        const refresh = document.getElementById('skill-refresh');
        if (refresh) refresh.addEventListener('click', refreshCatalog);
        const devToggle = document.getElementById('skill-dev-toggle');
        if (devToggle && !devToggle.dataset.marketBound) {
            devToggle.dataset.marketBound = '1';
            devToggle.addEventListener('click', () => {
                state.devMode = !state.devMode;
                devToggle.setAttribute('aria-pressed', String(state.devMode));
                devToggle.classList.toggle('active', state.devMode);
                const docBtn = document.getElementById('skill-doctor');
                if (docBtn) docBtn.hidden = !state.devMode;
                renderCategories();
                renderGrid();
            });
        }
        const doctor = document.getElementById('skill-doctor');
        if (doctor) doctor.addEventListener('click', runDoctor);
        const installBtn = document.getElementById('skill-install-btn');
        if (installBtn) {
            installBtn.addEventListener('click', () => {
                const input = document.getElementById('skill-source-input');
                installSkill(input ? input.value.trim() : '');
            });
        }
    }

    function renderOrchestrationBanner(container, payload) {
        if (!container || !payload) return;
        const candidates = Array.isArray(payload.candidates) ? payload.candidates : [];
        let active = payload.active || candidates[0] || null;
        const granted = new Set(Array.isArray(payload.granted_keys) ? payload.granted_keys : []);
        const replan = payload.replan || null;

        function paint() {
            const switchHtml = candidates.length > 1
                ? '<div class="skill-switcher" role="group" aria-label="多技能切换">' +
                  '<span class="skill-active-label" data-active-source="' + escapeHtml((active && active.source_label) || '') + '">' +
                  '当前技能：' + escapeHtml((active && (active.label || active.name)) || '') +
                  (active && active.source_label ? '（' + escapeHtml(active.source_label) + '）' : '') + '</span>' +
                  candidates.map((c, idx) => {
                      const isCur = active && active.key === c.key;
                      return '<button type="button" class="ghost' + (isCur ? ' active' : '') +
                          '" data-action="switch-active-skill" data-cand-index="' + idx +
                          '" aria-pressed="' + String(Boolean(isCur)) + '">' +
                          escapeHtml(c.label || c.name) + ' · ' + escapeHtml(c.source_label || '') + '</button>';
                  }).join('') +
                  '<span class="skill-auth-hint" data-role="auth-hint">' +
                  (active && active.requires_auth && !granted.has(active.key) ? '需要逐项授权' : '已授权，无需重复授权') +
                  '</span></div>'
                : '';
            const degradedHtml = replan && replan.status === 'degraded_clarify'
                ? '<div class="skill-error-banner skill-replan-banner" role="alert" data-role="replan-banner">' +
                  '<div><strong>已保留上一可用方案</strong>：' + escapeHtml(replan.preserved_summary || '前序方案') +
                  '。阻断原因：' + escapeHtml(replan.failure_reason || '重规划未取得新候选') + '</div>' +
                  '<div class="skill-actions">' +
                  '<button type="button" class="ghost" data-action="replan-retry">手动重试</button>' +
                  '<button type="button" class="ghost" data-action="replan-switch">改用其他技能</button>' +
                  '</div></div>'
                : '';
            container.innerHTML = switchHtml + degradedHtml;
            container.querySelectorAll('[data-action="switch-active-skill"]').forEach(btn => {
                btn.addEventListener('click', () => {
                    const next = candidates[Number(btn.dataset.candIndex)];
                    if (!next) return;
                    active = next;
                    paint();
                });
            });
        }
        paint();
    }

    global.SkillMarket = {
        preview,
        load: loadSkillMarket,
        setView: setView,
        install: installSkill,
        uninstall: uninstallSkill,
        toggle: toggleSkill,
        retry: retrySkill,
        rollback: rollbackSkill,
        doctor: runDoctor,
        refresh: refreshCatalog,
        openDetail: openDetail,
        closeDetail: closeDetail,
        renderOrchestrationBanner: renderOrchestrationBanner,
        bind: bind
    };

    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', bind);
    } else {
        bind();
    }
})(window);
