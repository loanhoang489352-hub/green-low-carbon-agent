/* Green Agent Codex Memory Continuity, Task Stack Bar & Live Memory Pill (v20261219.1)
 * Pure DOM, zero innerHTML injection of untrusted strings.
 * Provides:
 *   1. #task-stack-bar (38px compact sticky bar showing active + suspended tasks with 1-click resume/dismiss)
 *   2. .ga-mem-pill & .ga-mem-drawer inside .msg-slot-meta (live memory/ontology recall + inline pin/correct/forget)
 *   3. #cold-resume-banner (M2=A: non-intrusive 1-click resume banner on clean cold open)
 */
(function () {
    'use strict';

    function el(tag, cls, text) {
        const node = document.createElement(tag);
        if (cls) node.className = cls;
        if (text !== undefined && text !== null) node.textContent = String(text);
        return node;
    }

    function authHeaders() {
        try {
            if (typeof getAuthHeaders === 'function') return getAuthHeaders();
        } catch (_) {}
        return { 'Content-Type': 'application/json' };
    }

    function toast(msg, type) {
        try {
            if (typeof showFeedbackToast === 'function') showFeedbackToast(msg, type || 'info');
        } catch (_) {}
    }

    async function memApi(url, body) {
        const owner = sessionId, epoch = identityEpoch;
        const opts = {
            method: body === undefined ? 'GET' : 'POST',
            headers: authHeaders(),
            cache: 'no-store',
        };
        if (body !== undefined) {
            opts.headers = Object.assign({ 'Content-Type': 'application/json' }, opts.headers);
            opts.body = JSON.stringify(body);
        }
        const res = await fetch(url, opts);
        const data = await res.json().catch(() => ({}));
        if (owner !== sessionId || identityEpoch !== epoch) throw new Error('登录状态已变化');
        if (!res.ok || data.ok === false) {
            throw new Error(data.message || data.error?.message || ('请求失败 (' + res.status + ')'));
        }
        return data;
    }

    // ---------- 1. Sticky Task Stack Bar (#task-stack-bar) ----------
    function ensureTaskStackBar() {
        let bar = document.getElementById('task-stack-bar');
        if (bar) return bar;
        const chatContainer = document.getElementById('chat-container');
        if (!chatContainer || !chatContainer.parentNode) return null;
        bar = el('div', 'ga-task-stack-bar');
        bar.id = 'task-stack-bar';
        bar.hidden = true;
        bar.setAttribute('role', 'region');
        bar.setAttribute('aria-label', '当前与暂存任务栈');
        chatContainer.parentNode.insertBefore(bar, chatContainer);
        return bar;
    }

    function renderTaskStack(taskStack) {
        const bar = ensureTaskStackBar();
        if (!bar) return;
        bar.replaceChildren();
        const active = taskStack && taskStack.active ? taskStack.active : null;
        const suspended = Array.isArray(taskStack && taskStack.suspended) ? taskStack.suspended : [];
        if (!active && !suspended.length) {
            bar.hidden = true;
            return;
        }
        bar.hidden = false;

        if (active) {
            const chip = el('span', 'ga-ts-chip ga-ts-active');
            chip.append(
                el('span', 'ga-ts-dot'),
                el('span', 'ga-ts-label', `进行中 · ${active.domain_label || active.domain}`),
                el('span', 'ga-ts-goal', active.goal_summary || '')
            );
            if (active.kind === 'travel_intake' || active.kind === 'energy_intake') {
                chip.append(el('span', 'ga-ts-step', '待补充条件'));
            }
            bar.append(chip);
        }

        if (suspended.length) {
            const wrap = el('div', 'ga-ts-suspended-list');
            suspended.forEach((item) => {
                const chip = el('div', 'ga-ts-chip ga-ts-suspended');
                chip.append(
                    el('span', 'ga-ts-label', `暂存 · ${item.domain_label || item.domain}`),
                    el('span', 'ga-ts-goal', item.goal_summary || '')
                );
                const resumeBtn = el('button', 'ga-ts-btn ga-ts-resume', '继续');
                resumeBtn.type = 'button';
                resumeBtn.onclick = () => {
                    if (typeof submitPlanAction === 'function') {
                        submitPlanAction(item.resume_prompt || `继续${item.domain_label || item.domain}`, {
                            type: 'task_resume',
                            domain: item.domain,
                        });
                    }
                };
                const dismissBtn = el('button', 'ga-ts-btn ga-ts-dismiss', '×');
                dismissBtn.type = 'button';
                dismissBtn.title = '取消这项任务';
                dismissBtn.setAttribute('aria-label', '取消暂存的' + (item.domain_label || item.domain) + '任务');
                dismissBtn.onclick = () => {
                    if (typeof submitPlanAction === 'function') {
                        submitPlanAction(`收起暂存的${item.domain_label || item.domain}任务`, {
                            type: 'task_dismiss',
                            domain: item.domain,
                        });
                    }
                };
                chip.append(resumeBtn, dismissBtn);
                wrap.append(chip);
            });
            bar.append(wrap);
        }
    }

    function clearTaskStack() {
        const bar = document.getElementById('task-stack-bar');
        if (bar) {
            bar.replaceChildren();
            bar.hidden = true;
        }
    }

    // ---------- 2. Live Memory Recall Pill & Provenance Drawer ----------
    function mountMemoryPill(messageEl, personalization) {
        if (!messageEl || !personalization || typeof personalization !== 'object') return;
        const mr = personalization.memory_recall || null;
        const kt = personalization.knowledge_telemetry || null;
        const hasMem = mr && (mr.recalled_count || mr.tier0_active || (mr.items && mr.items.length) || (mr.newly_captured && mr.newly_captured.length));
        const hasKb = kt && (kt.rag_hits > 0 || kt.graph_hits > 0 || kt.wiki_pages > 0);
        if (!hasMem && !hasKb) return;

        const content = messageEl.querySelector('.message-content');
        if (!content) return;
        const metaSlot = content.querySelector('.msg-slot-meta') || content;
        const existing = metaSlot.querySelector('.ga-mem-wrap');
        if (existing) existing.remove();

        const wrap = el('div', 'ga-mem-wrap');
        const pill = el('button', 'ga-mem-pill');
        pill.type = 'button';
        pill.setAttribute('aria-expanded', 'false');

        const parts = [];
        if (hasMem) {
            const cnt = (mr.recalled_count || mr.items?.length || 0) + (mr.tier0_active ? 1 : 0);
            if (cnt) parts.push(`读取记忆 ${cnt}`);
        }
        if (kt && kt.graph_hits > 0) {
            const label = kt.graph_backend === 'neo4j_live' ? '图谱关系' : kt.graph_backend === 'local_ontology_fallback' ? '本地关系' : '图谱线索';
            parts.push(`${label}(${kt.graph_hits})`);
        }
        if (kt && kt.rag_hits > 0) {
            parts.push(`知识库(${kt.rag_hits})`);
        }
        if (kt && kt.wiki_pages > 0) {
            parts.push(`Wiki(${kt.wiki_pages})`);
        }
        pill.append(el('span', 'ga-mem-pill-text', parts.join(' · ')));

        const newly = (mr && Array.isArray(mr.newly_captured)) ? mr.newly_captured : [];
        if (newly.length) {
            pill.append(el('span', 'ga-mem-new-badge', `+${newly.length} 新记住`));
        }
        const chevron = el('span', 'ga-mem-chevron', '▾');
        pill.append(chevron);

        const drawer = el('div', 'ga-mem-drawer');
        drawer.hidden = true;
        if (hasKb) {
            const evidence = el('div', 'ga-mem-sec');
            evidence.append(el('div', 'ga-mem-sec-title', '这次查了什么'));
            if (kt.wiki_pages > 0) evidence.append(el('p', '', '个人资料页用于核对你的偏好，当前输入优先。'));
            if (kt.rag_hits > 0) evidence.append(el('p', '', '知识库返回了相关片段，具体结论以回答中的出处和适用时间为准。'));
            if (kt.graph_hits > 0) evidence.append(el('p', '', '图谱提供关联线索，不能单独证明当地价格或补贴仍然有效。'));
            drawer.append(evidence);
        }

        if (newly.length) {
            const sec = el('div', 'ga-mem-sec');
            sec.append(el('div', 'ga-mem-sec-title', '✨ 本轮新记住'));
            newly.forEach((item) => {
                if (item.content) sec.append(buildMemoryRow(item, true));
                else sec.append(el('div', '', item.kind === 'milestone' ? '方案确认记录' : '已保存偏好，可在记忆中核对。'));
            });
            drawer.append(sec);
        }

        const recalledItems = (mr && Array.isArray(mr.items)) ? mr.items : [];
        if (mr && mr.tier0_active) {
            const t0 = el('div', 'ga-mem-t0-note', `已读取跨会话摘要（第 ${mr.tier0_version || 1} 版）。本轮明确要求优先。`);
            drawer.append(t0);
        }
        if (recalledItems.length) {
            const sec = el('div', 'ga-mem-sec');
            sec.append(el('div', 'ga-mem-sec-title', '🔎 本轮调用的长期记忆（可置顶 / 纠正 / 遗忘）'));
            recalledItems.forEach((item) => {
                sec.append(buildMemoryRow(item, false));
            });
            drawer.append(sec);
        }

        if (hasKb) drawer.append(el('div', 'ga-mem-t0-note', '资料数量表示检索命中。政策时效、价格和路线仍需核实。'));
        const actionsBar = el('div', 'ga-mem-drawer-footer');
        const hubBtn = el('button', 'ga-mem-hub-trigger', '管理记忆');
        hubBtn.type = 'button';
        hubBtn.onclick = () => {
            if (window.MemoryHub && typeof window.MemoryHub.open === 'function') {
                window.MemoryHub.open();
            } else if (typeof openProfileWiki === 'function') {
                openProfileWiki();
            } else {
                toast('记忆大脑正在加载中，请稍候。', 'info');
            }
        };
        actionsBar.append(hubBtn);
        drawer.append(actionsBar);

        pill.onclick = () => {
            const open = drawer.hidden;
            drawer.hidden = !open;
            pill.setAttribute('aria-expanded', open ? 'true' : 'false');
            chevron.textContent = open ? '▴' : '▾';
        };

        wrap.append(pill, drawer);
        metaSlot.append(wrap);
    }

    function buildMemoryRow(item, isNew) {
        const row = el('div', 'ga-mem-row' + (isNew ? ' is-new' : ''));
        const badgeText = isNew ? '新增' : (item.partition === 'episodic' ? '情景' : item.partition === 'semantic' ? '语义' : '程序');
        const textWrap = el('div', 'ga-mem-row-main');
        textWrap.append(
            el('span', 'ga-mem-tag', badgeText),
            el('span', 'ga-mem-text', item.content || '')
        );
        row.append(textWrap);

        let mid = item.memory_id || '';
        if (mid && String(mid).startsWith('ep_')) {
            const ctrls = el('div', 'ga-mem-row-ctrls');
            const pinBtn = el('button', 'ga-mem-act', item.pinned ? '取消置顶' : '置顶');
            pinBtn.type = 'button';
            pinBtn.onclick = async () => {
                try {
                    await memApi('/api/memory/pin', { memory_id: mid, pinned: !item.pinned });
                    item.pinned = !item.pinned;
                    pinBtn.textContent = item.pinned ? '取消置顶' : '置顶';
                    refreshAfterEdit(row);
                } catch (e) { toast(e.message, 'error'); }
            };
            const editBtn = el('button', 'ga-mem-act', '✎ 纠正');
            editBtn.type = 'button';
            editBtn.onclick = () => {
                if (row.querySelector('.ga-mem-inline-edit')) return;
                const editor = el('div', 'ga-mem-inline-edit');
                const input = document.createElement('input');
                input.type = 'text';
                input.className = 'ga-mem-edit-input';
                input.value = item.content || '';
                input.setAttribute('aria-label', '更正后的记忆内容');
                const saveBtn = el('button', 'ga-mem-act ga-mem-save', '保存');
                saveBtn.type = 'button';
                const cancelBtn = el('button', 'ga-mem-act', '取消');
                cancelBtn.type = 'button';
                const closeEditor = () => editor.remove();
                const doSave = async () => {
                    const updated = (input.value || '').trim();
                    if (!updated || updated === (item.content || '').trim()) { closeEditor(); return; }
                    saveBtn.disabled = true;
                    try {
                        const saved = await memApi('/api/memory/correct', { memory_id: mid, content: updated });
                        mid = saved.memory_id;
                        item.content = saved.content;
                        textWrap.querySelector('.ga-mem-text').textContent = item.content;
                        closeEditor();
                        refreshAfterEdit(row);
                        toast('记忆已更正（旧记录已标为历史覆盖）', 'success');
                    } catch (e) {
                        saveBtn.disabled = false;
                        toast(e.message, 'error');
                    }
                };
                saveBtn.onclick = doSave;
                cancelBtn.onclick = closeEditor;
                input.onkeydown = (ev) => {
                    if (ev.key === 'Enter') { ev.preventDefault(); doSave(); }
                    else if (ev.key === 'Escape') { ev.preventDefault(); closeEditor(); }
                };
                editor.append(input, saveBtn, cancelBtn);
                row.append(editor);
                input.focus();
                input.select();
            };
            const delBtn = el('button', 'ga-mem-act ga-mem-del', '🗑 遗忘');
            delBtn.type = 'button';
            delBtn.onclick = async () => {
                try {
                    await memApi('/api/memory/forget', { memory_id: mid });
                    refreshAfterEdit(row);
                    row.remove();
                    toast('已遗忘该条记忆', 'success');
                } catch (e) { toast(e.message, 'error'); }
            };
            ctrls.append(pinBtn, editBtn, delBtn);
            row.append(ctrls);
        }
        return row;
    }

    // ---------- 3. Cold-Open "Continue Last Conversation" Banner (M2=A) ----------
    let _coldOfferChecked = false;
    async function offerLastConversation() {
        if (_coldOfferChecked) return;
        _coldOfferChecked = true;
        try {
            if (typeof sessionId === 'undefined' || !sessionId) return;
            if (typeof conversationId !== 'undefined' && conversationId) return;
            const owner = sessionId, epoch = identityEpoch, version = historyRequestVersion;
            const res = await fetch('/api/conversations?limit=1', {
                headers: authHeaders(),
                cache: 'no-store',
            });
            if (!res.ok) return;
            const data = await res.json();
            if (owner !== sessionId || epoch !== identityEpoch || version !== historyRequestVersion || conversationId || _isSending) return;
            const list = Array.isArray(data.conversations) ? data.conversations : [];
            if (!list.length) return;
            const latest = list[0];
            if (!latest || !latest.conversation_id) return;
            // Only offer if updated within last 24 hours
            const ts = Date.parse(latest.last_activity || latest.updated_at || '');
            if (Number.isFinite(ts) && (Date.now() - ts) > 24 * 3600 * 1000) return;

            const chatContainer = document.getElementById('chat-container');
            if (!chatContainer || !chatContainer.parentNode) return;
            if (document.getElementById('cold-resume-banner')) return;

            const banner = el('div', 'ga-cold-resume-banner');
            banner.id = 'cold-resume-banner';
            const preview = String(latest.preview || latest.title || '上次对话').slice(0, 36);
            banner.append(
                el('span', 'ga-cold-resume-text', `上次对话 · ${preview}`)
            );
            const btnWrap = el('div', 'ga-cold-resume-actions');
            const goBtn = el('button', 'ga-ts-btn ga-ts-resume', '继续上次对话');
            goBtn.type = 'button';
            goBtn.onclick = () => {
                banner.remove();
                if (typeof openConversation === 'function') {
                    openConversation(latest.conversation_id);
                }
            };
            const closeBtn = el('button', 'ga-ts-btn ga-ts-dismiss', '暂不');
            closeBtn.type = 'button';
            closeBtn.onclick = () => banner.remove();
            btnWrap.append(goBtn, closeBtn);
            banner.append(btnWrap);
            chatContainer.parentNode.insertBefore(banner, chatContainer);
        } catch (_) {}
    }

    function dismissColdBanner() {
        const b = document.getElementById('cold-resume-banner');
        if (b) b.remove();
    }

    let hub;
    let revision = 0;
    function reset() {
        revision++;
        hub?.close();
        hub?.remove();
        hub = null;
        clearTaskStack();
        dismissColdBanner();
        _coldOfferChecked = false;
        const launcher = document.getElementById('memory-open-btn');
        if (launcher) launcher.hidden = true;
    }

    function refreshAfterEdit(row) {
        if (hub?.contains(row)) openHub();
    }

    function action(label, fn) {
        const btn = el('button', 'ga-mem-act', label);
        btn.type = 'button';
        btn.onclick = fn;
        return btn;
    }

    async function openHub() {
        if (!sessionId) return;
        const current = ++revision;
        if (!hub) {
            hub = el('dialog', 'ga-mem-hub');
            hub.setAttribute('aria-label', '我的记忆');
            document.body.append(hub);
        }
        const head = el('div', 'ga-hub-head');
        const close = action('关闭', () => hub.close());
        const body = el('div', 'ga-hub-content', '正在读取…');
        const status = el('div', 'ga-hub-status');
        status.setAttribute('role', 'status');
        head.append(el('h2', '', '我的记忆'), close);
        hub.replaceChildren(head, status, body);
        if (!hub.open) hub.showModal();
        try {
            const data = await memApi('/api/memory/overview');
            if (current !== revision || !hub?.open) return;
            const nav = el('div', 'ga-hub-nav');
            function show(btn, render) {
                for (const b of nav.children) b.setAttribute('aria-pressed', String(b === btn));
                status.textContent = '';
                body.replaceChildren();
                render();
            }
            function tab(label, render) {
                const btn = action(label, () => show(btn, render));
                nav.append(btn);
            }
            function note(title, detail) {
                const card = el('div', 'ga-hub-card');
                card.append(el('strong', '', title), el('div', '', detail));
                body.append(card);
            }
            const episodes = data.episodes || [];
            tab('偏好与事实', () => {
                const form = el('form', 'ga-hub-add');
                const input = el('input');
                input.placeholder = '例如，我通勤优先坐地铁';
                input.setAttribute('aria-label', '新增长期记忆');
                input.maxLength = 240;
                input.minLength = 2;
                input.required = true;
                const save = el('button', 'ga-mem-hub-trigger', '记住');
                form.append(input, save);
                form.onsubmit = async event => {
                    event.preventDefault();
                    save.disabled = true;
                    try {
                        await memApi('/api/memory/remember', {fact: input.value.trim()});
                        if (current === revision) openHub();
                    } catch (e) { status.textContent = e.message; save.disabled = false; }
                };
                body.append(form);
                body.append(el('p', '', '遗忘后不再把该条作为长期记忆。原会话仍保留在历史中。'));
                if (!episodes.length) note('暂无长期记忆', '可以在这里添加，或在对话中说“请记住…”。');
                const deduped = [];
                const seenMap = new Map();
                for (const item of episodes) {
                    const key = String(item.content || '').trim();
                    if (key && !item.pinned && seenMap.has(key)) {
                        seenMap.get(key)._dupCount += 1;
                    } else {
                        const copy = Object.assign({}, item, { _dupCount: 1 });
                        if (key && !item.pinned) seenMap.set(key, copy);
                        deduped.push(copy);
                    }
                }
                for (const item of deduped) {
                    if (item._dupCount > 1) item.content = `${item.content}（共 ${item._dupCount} 次）`;
                    body.append(buildMemoryRow(item, false));
                }
                const _beliefLabel = t => ({
                    cycling: '骑行', bike: '骑行', biking: '骑行',
                    walking: '步行', walk: '步行',
                    driving: '自驾', drive: '自驾', car: '自驾', taxi: '打车',
                    transit: '公共交通', subway: '地铁', bus: '公交',
                    flight: '飞机', hsr: '高铁',
                    travel_mode_choice: '出行方式偏好',
                    ac_temp_up_1c: '空调调高1°C', ac_clean_filter: '清洗空调滤网',
                    water_bathing_shorter: '缩短淋浴时间', fridge_temp_setting: '冰箱温度设置',
                    water_heater_off_peak: '热水器谷电加热',
                    unplug_standby: '待机断电', washer_full_load: '洗衣机满载',
                }[String(t || '').trim().toLowerCase()] || String(t || ''));
                for (const belief of data.beliefs || []) note('当前限制 · ' + _beliefLabel(belief.target), belief.valid_until || '未指定期限');
            });
            tab('时间线', () => {
                const events = [...episodes, ...(data.rollouts || [])];
                events.sort((a, b) => String(b.updated_at || b.created_at).localeCompare(String(a.updated_at || a.created_at)));
                if (!events.length) note('暂无记录', '这里会列出已保存的偏好和会话纪要。');
                const seenTl = new Map(), tlRows = [];
                for (const e of events) {
                    const dt = String(e.updated_at || e.created_at || '').slice(0, 10);
                    const txt = String(e.content || e.summary_text || '').trim();
                    const k = `${dt}::${txt}`;
                    if (txt && seenTl.has(k)) { seenTl.get(k).count += 1; }
                    else { const row = { dt, txt, count: 1 }; if (txt) seenTl.set(k, row); tlRows.push(row); }
                }
                for (const row of tlRows) note(row.dt, row.count > 1 ? `${row.txt}（共 ${row.count} 次）` : row.txt);
            });
            tab('笔记', () => {
                const download = action('导出 Obsidian 笔记包', async () => {
                    download.disabled = true;
                    try {
                        const pack = await memApi('/api/memory/export-obsidian?format=zip');
                        if (current !== revision || !hub?.open) return;
                        const blob = new Blob([Uint8Array.from(atob(pack.zip_base64), c => c.charCodeAt(0))], {type:'application/zip'});
                        const a = el('a');
                        a.href = URL.createObjectURL(blob);
                        a.download = 'GreenAgent-Memory.zip';
                        a.click();
                        setTimeout(() => URL.revokeObjectURL(a.href), 30000);
                    } catch (e) { status.textContent = e.message; }
                    finally { download.disabled = false; }
                });
                body.append(download);
                for (const file of data.wiki_files || []) note(file.name, file.preview);
            });
            tab('关联', () => {
                body.append(el('p', '', '按保存时的任务和记录类型查看关联。'));
                for (const [key, name] of [['travel','出行'],['energy','家庭节能'],['general','通用']]) {
                    const rows = episodes.filter(e => e.domain === key);
                    if (!rows.length) continue;
                    const seenRel = new Map(), relDedup = [];
                    for (const item of rows) {
                        const txt = String(item.content || '').trim();
                        if (txt && seenRel.has(txt)) { seenRel.get(txt).count += 1; }
                        else { const r = { txt, count: 1 }; if (txt) seenRel.set(txt, r); relDedup.push(r); }
                    }
                    const branch = el('details', 'ga-hub-card');
                    branch.open = true;
                    branch.append(el('summary', '', name + ' · ' + rows.length));
                    for (const item of relDedup) branch.append(el('div', '', '↳ ' + item.txt + (item.count > 1 ? `（共 ${item.count} 次）` : '')));
                    body.append(branch);
                }
                if (!episodes.length) note('暂无关联', '新增记忆后可以在此查看所属任务。');
            });
            head.after(nav);
            nav.firstChild.click();
        } catch(e) {
            if (current !== revision) return;
            body.replaceChildren(el('p', '', '暂时无法读取记忆。'), action('重试', openHub));
        }
    }

    window.MemoryHub = {open: openHub};
    window.MemoryContinuity = {
        reset,
        mount(messageEl, personalization) {
            if (!personalization || typeof personalization !== 'object') return;
            dismissColdBanner();
            if (personalization.task_stack) {
                renderTaskStack(personalization.task_stack);
            }
            mountMemoryPill(messageEl, personalization);
        },
        renderTaskStack,
        clearTaskStack,
        offerLastConversation,
        dismissColdBanner,
    };
})();
