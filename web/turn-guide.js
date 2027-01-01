/* Drafts stay in this dialog unless explicitly saved to account notes. Only an explicitly confirmed revision enters chat. */
(() => {
    'use strict';
    const byId = id => document.getElementById(id);
    const dialog = byId('turn-review');
    const goal = byId('plan-goal'), steps = byId('plan-steps'), location = byId('plan-location');
    const kind = byId('plan-kind'), error = byId('plan-error');
    const templates = {
        travel: ['核对出发地、目的地、时间和出行限制', '比较可核验路线的时间、费用和碳排放', '推荐方案并说明需要我确认的事项'],
        energy: ['核对用电周期、设备和使用习惯', '找出优先调整的用能环节', '给出一周行动安排和核对效果的方法'],
        general: ['核对目标和已有信息', '比较可行做法并说明依据', '列出下一步和仍需确认的问题']
    };
    let draft;
    const revision = byId('plan-revision');
    function saveVersion() {
        draft.versions.push({goal:goal.value, steps:steps.value, kind:kind.value});
        revision.add(new Option('草稿 ' + draft.versions.length, String(draft.versions.length-1)));
        revision.value = '';
    }
    byId('plan-save').onclick = () => {
        if (!goal.value.trim() || !steps.value.trim()) {
            error.textContent = '请先补全目标和步骤。';
            return;
        }
        saveVersion();
        error.textContent = '';
    };
    revision.onchange = () => {
        if (!revision.value) return;
        const saved = draft.versions[Number(revision.value)];
        goal.value = saved.goal;
        steps.value = saved.steps;
        kind.value = saved.kind;
        revision.value = '';
        error.textContent = '';
    };
    dialog.addEventListener('input', () => { error.textContent = ''; });
    function setTemplate() {
        steps.value = templates[kind.value].join('\n');
        error.textContent = '';
    }
    const library = byId('plan-library'), status = byId('plan-storage-status');
    const versions = byId('plan-versions'), comparison = byId('plan-comparison');
    const save = byId('plan-store'), browse = byId('plan-browse'), more = byId('plan-more');
    const restore = byId('plan-restore'), newChat = byId('plan-new-chat');
    const names = {travel:'低碳出行',energy:'家庭节能',general:'通用计划'};
    const marker = '绿色计划 v1 · ';
    const separator = '\n\n处理步骤：\n';
    function values() {
        return {kind:kind.value,goal:goal.value.trim(),steps:steps.value.trim()};
    }
    function parseNote(note) {
        if (note.source_type !== 'manual' || typeof note.content !== 'string') return null;
        const [header,...rest] = note.content.split('\n');
        const type = Object.keys(names).find(k => header === marker + names[k]);
        const parts = rest.join('\n').split(separator);
        if (!type || parts.length !== 2 || !parts.every(v => v.trim() && v.length <= 8000)) return null;
        return {kind:type, goal:parts[0], steps:parts[1]};
    }
    function current(view) {
        return view && view === draft && dialog.open && view.session === sessionId &&
            view.epoch === identityEpoch && view.owner === commandOwner() &&
            view.cid === conversationId && view.version === historyRequestVersion;
    }
    function resetComparison() {
        comparison.replaceChildren();
        restore.hidden = true;
        if (draft) draft.selected = null;
    }
    function resetLibrary() {
        library.open = false;
        versions.replaceChildren();
        status.textContent = '';
        resetComparison();
        more.hidden = true;
        save.disabled = browse.disabled = more.disabled = false;
        newChat.checked = false;
    }
    function compare(value) {
        resetComparison();
        draft.selected = value;
        const now = values();
        for (const [label, item] of [['当前草稿',now], ['已保存版本',value]]) {
            const column = document.createElement('section');
            const heading = document.createElement('strong');
            heading.textContent = label + ' · ' + names[item.kind];
            column.appendChild(heading);
            for (const field of ['goal','steps']) {
                const block = document.createElement('p');
                block.textContent = (field === 'goal' ? '目标\n' : '步骤\n') + item[field];
                if (now[field] !== value[field]) block.className = 'plan-changed';
                column.appendChild(block);
            }
            comparison.appendChild(column);
        }
        restore.hidden = false;
        comparison.scrollIntoView({block:'nearest'});
    }
    for (const field of [kind,goal,steps]) field.addEventListener('input',resetComparison);
    revision.addEventListener('change',resetComparison);
    restore.onclick = () => {
        if (!current(draft) || !draft.selected || draft.busy) return;
        saveVersion();
        const item = draft.selected;
        kind.value = item.kind;
        goal.value = item.goal;
        steps.value = item.steps;
        location.checked = newChat.checked = false;
        resetComparison();
        library.open = false;
        error.textContent = '';
        goal.focus();
    };
    async function notesRequest(mode) {
        const view = draft;
        if (!current(view) || !sessionId || !accountId || !isRegistered) {
            status.textContent = '请登录后重新打开计划。';
            return;
        }
        if (view.busy) return;
        const writing = mode === 'save';
        const item = values();
        if (writing && (!item.goal || !item.steps || item.goal.length + item.steps.length > 7800 ||
                item.goal.includes(separator) || item.steps.includes(separator))) {
            status.textContent = '请补全目标和步骤，合计不超过 7800 字，避免单独一行写“处理步骤：”。';
            return;
        }
        if (mode === 'list') {
            view.offset = 0;
            versions.replaceChildren();
            more.hidden = true;
            resetComparison();
        }
        view.busy = save.disabled = browse.disabled = more.disabled = true;
        status.textContent = writing ? '正在保存…' : '正在读取…';
        const controller = new AbortController();
        view.request = controller;
        const timer = setTimeout(()=>controller.abort(),12000);
        try {
            const url = writing ? '/api/notes' : '/api/notes?limit=100&offset='+view.offset;
            const response = await fetch(url, {
                method:writing?'POST':'GET', cache:'no-store', signal:controller.signal,
                headers:{'Content-Type':'application/json',...getAuthHeaders()},
                body:writing ? JSON.stringify({source_type:'manual',title:'计划 · '+names[item.kind],
                    content:marker+names[item.kind]+'\n'+item.goal+separator+item.steps}) : undefined
            });
            const data = await response.json();
            if (!current(view)) return;
            if (!response.ok || data.ok !== true) throw new Error('notes');
            if (writing) {
                if (!data.note?.id) throw new Error('missing note');
                status.textContent = data.created ? '已保存到我的笔记。' : '相同版本已保存，无需重复添加。';
                versions.replaceChildren();
                more.hidden = true;
                resetComparison();
                return;
            }
            for (const note of data.notes) {
                const value = parseNote(note);
                if (!value) continue;
                const button = document.createElement('button');
                button.type = 'button';
                button.textContent = new Date(note.created_at).toLocaleString('zh-CN') + ' · ' + value.goal.slice(0,45);
                button.onclick = () => { if (current(view)) compare(value); };
                versions.appendChild(button);
            }
            view.offset += data.notes.length;
            more.hidden = !data.notes.length || view.offset >= data.total;
            status.textContent = versions.childElementCount ? '选择版本比较，标色处有变化。' :
                more.hidden ? '还没有保存的计划。' : '本页没有计划，可以继续加载。';
        } catch (_) {
            if (current(view)) status.textContent = writing ? '保存未确认，请先查看已存版本。' : '读取失败，请稍后重试。';
        } finally {
            clearTimeout(timer);
            if (view === draft) {
                view.request = null;
                view.busy = save.disabled = browse.disabled = more.disabled = false;
                if (!current(view)) status.textContent = '对话已变化，请重新打开计划。';
            }
        }
    }
    save.onclick = () => notesRequest('save');
    browse.onclick = () => notesRequest('list');
    more.onclick = () => notesRequest('more');
    function clearDraft() {
        draft?.request?.abort();
        resetLibrary();
        draft = null;
        revision.replaceChildren();
        goal.value = steps.value = error.textContent = '';
        location.checked = false;
    }
    function close() {
        if (dialog.open) dialog.close();
        clearDraft();
    }
    dialog.addEventListener('cancel', clearDraft);
    byId('plan-close').onclick = close;
    kind.onchange = setTemplate;
    byId('turn-plan').onclick = () => {
        if (_isSending || _commandRecovering) return;
        const currentLocation = readBrowserLocation();
        draft = {versions:[], epoch:identityEpoch, session:sessionId, version:historyRequestVersion,
            cid:conversationId, owner:commandOwner(), currentLocation};
        goal.value = byId('message-input').value.trim();
        kind.value = /用电|空调|热水|节能|电费|用水|燃气|节电/.test(goal.value) ? 'energy'
            : /出行|路线|公交|地铁|通勤|去哪|旅行|行程/.test(goal.value) ? 'travel' : 'general';
        setTemplate();
        revision.replaceChildren(new Option('恢复草稿', ''));
        saveVersion();
        byId('plan-new-option').hidden = !conversationId;
        byId('plan-context').textContent = (conversationId ? '继续当前对话' : '开始新对话') +
            '。发送后可能使用账号画像和历史记忆，明确提供的新资料可能保存到画像。';
        location.disabled = !currentLocation;
        location.checked = false;
        byId('plan-location-note').textContent = currentLocation
            ? '本次附带浏览器近期定位' : '没有可用的浏览器定位';
        dialog.showModal();
        goal.focus();
    };
    byId('plan-send').onclick = () => {
        if (!draft || _isSending || _commandRecovering) return;
        if (draft.busy) { error.textContent = '请等笔记操作完成后再发送。'; return; }
        if (!sessionId || !accountId || !isRegistered) {
            close();
            showAuthModal('login');
            return;
        }
        const lines = steps.value.split('\n').map(s => s.trim()).filter(Boolean);
        if (!goal.value.trim() || !lines.length) {
            error.textContent = '请填写目标，并至少保留一个步骤。';
            return;
        }
        const loc = location.checked ? readBrowserLocation() : null;
        if (draft.epoch !== identityEpoch || draft.version !== historyRequestVersion ||
                draft.session !== sessionId || draft.cid !== conversationId || draft.owner !== commandOwner() ||
                (location.checked && (!loc || JSON.stringify(loc) !== JSON.stringify(draft.currentLocation)))) {
            error.textContent = '对话或定位已变化，请返回重新核对。';
            return;
        }
        const text = goal.value.trim() + '\n\n请按以下计划处理，缺少必要信息时先问我。\n' +
            lines.map((line,i) => (i+1)+'. '+line).join('\n');
        if (text.length > 8000) { error.textContent = '计划过长，请精简后再发送。'; return; }
        const fresh = newChat.checked && !!conversationId;
        close();
        if (fresh) startNewConversation();
        const input = byId('message-input');
        input.value = text;
        void sendMessage(null, null, null, null, {location:loc});
    };

    function detail(entry) {
        const time = value => {
            const date = new Date(value);
            return value && Number.isFinite(+date) ? date.toLocaleTimeString('zh-CN',{hour12:false}) : '';
        };
        const fields = [];
        const start = time(entry.ts), end = time(entry.finished_at);
        if (start) fields.push((entry.timing_kind === 'event' ? '记录 ' : '开始 ') + start);
        if (end) fields.push('结束 ' + end);
        const d = entry.detail || {};
        if (Number.isInteger(d.action_count)) fields.push('保留行动 ' + d.action_count + ' 项');
        if (Number.isInteger(d.hits)) fields.push('检索命中 ' + d.hits + ' 条');
        if (d.answer_use === 'background_only') fields.push('仅作背景');
        if (d.answer_use === 'not_used') fields.push('未用于回答');
        if (d.evidence_status === 'unverified_lexical') fields.push('关联尚未核实');
        if (typeof d.source === 'string' && d.source) fields.push('来源 ' + d.source.slice(0,80));
        return fields.length ? '<p class="step-time">' + escapeHtml(fields.join(' · ')) + '</p>' : '';
    }

    function arrange(body, entries, rows) {
        const children = new Map();
        for (const [key,entry] of entries) {
            const parent = entry.parent_id;
            const row = rows.get(key), owner = rows.get(parent);
            if (parent == null || !body.contains(row) || !owner || row === owner || row.contains(owner)) continue;
            if (!children.has(parent)) children.set(parent, []);
            children.get(parent).push(entry);
            let group = owner.querySelector(':scope > .trace-children');
            if (!group) {
                group = document.createElement('div');
                group.className = 'trace-children';
                owner.appendChild(group);
            }
            if (row.parentNode !== group) group.appendChild(row);
        }
        for (const [key,items] of children) {
            const heading = rows.get(key).querySelector(':scope > .trace-step > summary');
            if (!heading) continue;
            let badge = heading.querySelector('.child-count');
            if (!badge) {
                badge = document.createElement('span');
                badge.className = 'child-count';
                heading.appendChild(badge);
            }
            const n = state => items.filter(s => s.status === state).length;
            badge.textContent = '子步骤完成 ' + n('done') + '/' + items.length +
                (n('error') ? ' · 失败 '+n('error') : '') + (n('cancelled') ? ' · 取消 '+n('cancelled') : '');
        }
    }
    function history(panel, trace) {
        if (!panel || !Array.isArray(trace)) return;
        const entries = new Map(), rows = new Map();
        const elements = panel.querySelectorAll(':scope > .trace-row');
        trace.forEach((item,i) => {
            const key = item.step_id ?? item.id ?? 'legacy-'+i;
            entries.set(key,item);
            rows.set(key,elements[i]);
        });
        arrange(panel, entries, rows);
    }
    window.TurnGuide = {close, detail, arrange, history};
})();
