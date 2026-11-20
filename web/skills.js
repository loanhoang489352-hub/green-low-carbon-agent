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

    const state = { scope: 'all', query: '', loading: false, entries: [], sequence: 0 };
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
        return { builtin: '内置', local: '仓库内', installed: '已安装', remote: '远程' }[scope] || scope;
    }

    function renderCard(entry, index) {
        const installed = entry.scope === 'installed' || entry.scope === 'builtin';
        const canInstall = entry.installable === true;
        const actions = [];

        if (entry.scope === 'installed') {
            actions.push('<button type="button" class="ghost" data-action="toggle" data-name="' +
                escapeHtml(entry.name) + '" data-enabled="' + (entry.enabled ? '1' : '0') + '">' +
                (entry.enabled ? '禁用' : '启用') + '</button>');
            actions.push('<button type="button" class="danger" data-action="uninstall" data-name="' +
                escapeHtml(entry.name) + '">卸载</button>');
        } else if (canInstall) {
            actions.push('<button type="button" data-action="install" data-source="' +
                escapeHtml(entry.source || '') + '">安装</button>');
        } else {
            actions.push('<span class="skill-meta">' + (entry.status === 'documentation' ? '说明文档' : '当前环境已具备') + '</span>');
        }
        actions.push('<button type="button" class="ghost" data-action="detail" data-name="' +
            escapeHtml(entry.name) + '">详情</button>');

        const meta = [];
        meta.push('<span>' + escapeHtml(scopeLabel(entry.scope)) + '</span>');
        if (entry.version) meta.push('<span>v' + escapeHtml(entry.version) + '</span>');
        if (entry.category) meta.push('<span>' + escapeHtml(entry.category) + '</span>');
        if (entry.author) meta.push('<span>' + escapeHtml(entry.author) + '</span>');
        if (strings(entry.permissions).length) {
            meta.push('<span>权限:' + escapeHtml(strings(entry.permissions).join(',')) + '</span>');
        }
        if (Array.isArray(entry.origins) && entry.origins.length > 1) meta.push('<span>已合并 ' + entry.origins.length + ' 个来源</span>');

        return '<div class="skill-card' + (entry.scope === 'installed' ? ' installed' : '') +
            '" tabindex="0" role="group" aria-label="' + escapeHtml(entry.name_cn || entry.name) + '" data-entry-index="' + index + '" data-name="' + escapeHtml(entry.name) + '">' +
            '<h3>' + escapeHtml(entry.name_cn || entry.name) + '</h3>' +
            '<div class="skill-meta">' + meta.join('') + '</div>' +
            '<p>' + escapeHtml(entry.description || '（无说明）') + '</p>' +
            (entry.when_to_use ? '<div class="skill-meta"><span>触发：' +
                escapeHtml(String(entry.when_to_use).slice(0, 60)) + '</span></div>' : '') +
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

    function openDetail(entry) {
        if (!entry || typeof entry !== 'object') return;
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
        addRow('来源', scopeLabel(entry.scope) + (entry.scope === 'installed' ? '（已安装）' : ''));
        addRow('分类', entry.category);
        addRow('作者', entry.author);
        addRow('许可', entry.license);
        addRow('依赖工具', strings(entry.tools).join('、'));
        addRow('申请权限', strings(entry.permissions).join('、') || '无');
        addRow('触发短语', entry.when_to_use);
        addRow('安装源', entry.source);
        addRow('校验和', entry.checksum);
        addRow('主页', entry.homepage);
        addRow('标签', strings(entry.tags).join('、'));
        if (Array.isArray(entry.origins)) addRow('全部来源', entry.origins.filter(item => item && typeof item === 'object').map(item => scopeLabel(item.scope) + ' · ' + item.name + ' · v' + item.version).join('\n'));

        const actions = ['<button type="button" class="ghost" data-role="close">关闭</button>'];
        if (entry.scope === 'installed') {
            actions.push('<button type="button" class="ghost" data-role="toggle" data-enabled="' +
                (entry.enabled ? '1' : '0') + '">' + (entry.enabled ? '禁用' : '启用') + '</button>');
            actions.push('<button type="button" class="danger" data-role="uninstall">卸载</button>');
        } else if (entry.installable) {
            actions.push('<button type="button" data-role="install">安装</button>');
        }

        overlay.innerHTML =
            '<div class="auth-modal-content skill-detail" role="dialog" aria-modal="true" aria-labelledby="skill-detail-title">' +
            '<h2 id="skill-detail-title">' + escapeHtml(entry.name_cn || entry.name) + '</h2>' +
            '<div class="skill-meta">v' + escapeHtml(entry.version || '-') + ' · ' +
            escapeHtml(scopeLabel(entry.scope)) + '</div>' +
            '<div class="skill-desc">' + escapeHtml(entry.description || '（无说明）') + '</div>' +
            '<dl>' + rows.join('') + '</dl>' +
            '<section class="skill-files" aria-label="技能包文件"><h3>技能包文件</h3>' +
            '<div class="skill-file-origins"></div><p class="skill-file-status" role="status">正在读取文件目录…</p>' +
            '<div class="skill-file-browser"><nav class="skill-file-tree" aria-label="文件目录"></nav>' +
            '<div class="skill-file-preview"><p class="skill-file-meta"></p><pre tabindex="0"><code></code></pre></div></div></section>' +
            '<div class="skill-actions">' + actions.join('') + '</div>' +
            '</div>';

        overlay.querySelectorAll('button[data-role]').forEach((button) => {
            button.addEventListener('click', async () => {
                const role = button.dataset.role;
                closeDetail();
                if (role === 'install') installSkill(entry.source);
                else if (role === 'uninstall') uninstallSkill(entry.name);
                else if (role === 'toggle') toggleSkill(entry.name, button.dataset.enabled === '1');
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
            state.entries = skills;
            if (!skills.length) {
                grid.innerHTML = '<p class="market-empty">没有匹配的技能。</p>';
                return;
            }
            grid.innerHTML = skills.map(renderCard).join('');
        } catch (error) {
            if (sequence !== state.sequence || token !== global.localStorage.getItem('green_agent_session_id')) return;
            state.entries = [];
            grid.innerHTML = '<p class="market-empty">技能目录加载失败：' +
                escapeHtml(error.message) + '</p>';
        } finally {
            if (sequence === state.sequence) state.loading = false;
        }
    }

    async function installSkill(source) {
        if (!source) { toast('请填写安装来源', 'info'); return; }
        toast('正在安装…', 'info');
        try {
            const payload = await api('/api/skills/install', {
                method: 'POST',
                body: JSON.stringify({ source: source })
            });
            const name = (payload.skill && payload.skill.name) || source;
            const applied = payload.skill && payload.skill.applied;
            if (applied && applied.status === 'error') {
                toast('已安装 ' + name + '，但加载失败：' + (applied.error || '未知错误'), 'error');
            } else {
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
            toast('已卸载 ' + name, 'success');
            await loadSkillMarket();
        } catch (error) {
            toast('卸载失败：' + error.message, 'error');
        }
    }

    async function toggleSkill(name, enabled) {
        try {
            await api('/api/skills/toggle', {
                method: 'POST',
                body: JSON.stringify({ name: name, enabled: !enabled })
            });
            toast((enabled ? '已禁用 ' : '已启用 ') + name, 'success');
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

    function bind() {
        const grid = document.getElementById('skill-grid');
        if (grid && grid.dataset.marketBound) return;
        if (grid && !grid.dataset.marketBound) {
            grid.dataset.marketBound = '1';
            grid.addEventListener('keydown', event => {
                if (event.target.matches('.skill-card') && (event.key === 'Enter' || event.key === ' ')) {
                    event.preventDefault(); openDetail(state.entries[Number(event.target.dataset.entryIndex)]);
                }
            });
            grid.addEventListener('click', (event) => {
                const button = event.target.closest('button[data-action]');
                if (button) {
                    const action = button.dataset.action;
                    if (action === 'install') installSkill(button.dataset.source);
                    else if (action === 'uninstall') uninstallSkill(button.dataset.name);
                    else if (action === 'toggle') toggleSkill(button.dataset.name, button.dataset.enabled === '1');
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

    global.SkillMarket = {
        load: loadSkillMarket,
        install: installSkill,
        uninstall: uninstallSkill,
        toggle: toggleSkill,
        doctor: runDoctor,
        refresh: refreshCatalog,
        openDetail: openDetail,
        closeDetail: closeDetail,
        bind: bind
    };

    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', bind);
    } else {
        bind();
    }
})(window);
