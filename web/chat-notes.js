(function () {
    'use strict';
    let draft = null, owner = null, loadVersion = 0, editorVersion = 0;
    const pendingSaves = new Set();
    const dialog = document.createElement('dialog');
    dialog.className = 'notes-dialog';
    dialog.setAttribute('aria-labelledby', 'notes-title');
    dialog.innerHTML = `<div class="notes-heading"><h2 id="notes-title">我的笔记</h2><button type="button" data-close aria-label="关闭笔记">关闭</button></div>
        <p class="notes-status">选中回答中的文字，右键可保存摘录；也可保存整条回答。</p>
        <form id="notes-editor" hidden><label for="note-title">标题（可选）</label><input id="note-title" maxlength="120" placeholder="为这条笔记起个名字">
        <label for="note-content">笔记内容</label><textarea id="note-content" maxlength="12000" required></textarea>
        <button type="submit" class="notes-save">保存笔记</button><button type="button" data-cancel>取消编辑</button></form>
        <button type="button" data-new>＋ 新建笔记</button><p class="notes-status" id="notes-status" role="status"></p><div id="notes-list"></div>
        <button type="button" data-more hidden>加载更多</button>`;
    document.body.appendChild(dialog);
    const form = dialog.querySelector('form'), content = dialog.querySelector('#note-content');
    const title = dialog.querySelector('#note-title'), status = dialog.querySelector('#notes-status');
    const list = dialog.querySelector('#notes-list'), more = dialog.querySelector('[data-more]');
    const saveButton = form.querySelector('[type="submit"]');
    let offset = 0;

    function updateSaveButton() {
        saveButton.disabled = pendingSaves.has(editorVersion);
    }
    function clearDraft() {
        ++editorVersion;
        draft = null; form.hidden = true; content.value = ''; title.value = '';
        updateSaveButton();
    }
    function beginDraft(value) {
        ++editorVersion;
        draft = value;
        form.hidden = false;
        content.value = value.content || '';
        title.value = value.title || '';
        updateSaveButton();
        content.focus();
    }
    function isCurrentOwner(value) {
        return Boolean(value && value === owner && value === sessionId);
    }
    async function request(url, data, expectedOwner = owner) {
        const token = sessionId;
        if (!isCurrentOwner(expectedOwner)) throw new Error('请重新登录后打开笔记');
        const result = await fetch(url, {method: data === undefined ? 'GET' : 'POST',
            headers: {'Content-Type':'application/json', ...getAuthHeaders()},
            ...(data === undefined ? {} : {body: JSON.stringify(data)})});
        const payload = await result.json();
        if (!isCurrentOwner(expectedOwner) || token !== sessionId) throw new Error('登录状态已变更');
        if (!result.ok || payload.ok === false) {
            const message = typeof payload.error?.message === 'string' ? payload.error.message
                : typeof payload.message === 'string' ? payload.message
                : typeof payload.error === 'string' ? payload.error : '笔记暂时无法保存，请重试';
            throw new Error(message);
        }
        return payload;
    }
    async function load(append = false) {
        const version = ++loadVersion;
        if (!append) { offset = 0; list.replaceChildren(); }
        status.textContent = '正在读取笔记…'; more.hidden = true;
        try {
            const data = await request('/api/notes?limit=50&offset=' + offset);
            if (version !== loadVersion || !dialog.open) return;
            for (const note of data.notes || []) {
                const cardOwner = owner;
                const card = document.createElement('article'); card.className = 'note-item';
                const heading = document.createElement('h3'); heading.textContent = note.title || '对话摘录';
                const time = document.createElement('time');
                time.textContent = new Date(note.created_at).toLocaleString('zh-CN');
                const text = document.createElement('pre'); text.textContent = note.content;
                const footer = document.createElement('footer');
                const copy = document.createElement('button'); copy.type = 'button'; copy.textContent = '复制';
                copy.addEventListener('click', async () => {
                    try { await navigator.clipboard.writeText(note.content); showFeedbackToast('已复制笔记'); }
                    catch (_) { showFeedbackToast('复制失败，请选择内容后复制', 'error'); }
                });
                const remove = document.createElement('button'); remove.type = 'button'; remove.textContent = '删除';
                let armed = false;
                remove.addEventListener('click', async () => {
                    if (!armed) { armed = true; remove.textContent = '确认删除'; return; }
                    const deletionVersion = loadVersion;
                    remove.disabled = true;
                    try {
                        await request('/api/notes/delete', {id:note.id}, cardOwner);
                        if (isCurrentOwner(cardOwner) && deletionVersion === loadVersion && dialog.open) await load();
                    } catch (error) {
                        if (isCurrentOwner(cardOwner) && deletionVersion === loadVersion && dialog.open) {
                            status.textContent = error.message; remove.disabled = false;
                        }
                    }
                });
                footer.append(copy, remove); card.append(heading, time, text, footer); list.append(card);
            }
            offset += (data.notes || []).length;
            status.textContent = data.total ? `共 ${data.total} 条笔记` : '还没有笔记，试试选中文字后保存。';
            more.hidden = offset >= (data.total || 0);
        } catch (error) { if (version === loadVersion) status.textContent = error.message; }
    }
    window.openChatNotes = function (value) {
        if (!sessionId) { showFeedbackToast('请登录后保存和查看笔记', 'info'); showAuthModal('login'); return; }
        owner = sessionId;
        if (!dialog.open) dialog.showModal();
        if (value) beginDraft(value);
        else clearDraft();
        load();
    };
    window.clearChatNotes = function () {
        ++loadVersion; owner = null; draft = null; list.replaceChildren();
        clearDraft(); dialog.close(); menu.hidden = true; selectionDraft = null;
    };
    dialog.querySelector('[data-close]').addEventListener('click', () => dialog.close());
    dialog.querySelector('[data-new]').addEventListener('click', () => beginDraft({source_type:'manual'}));
    dialog.querySelector('[data-cancel]').addEventListener('click', clearDraft);
    more.addEventListener('click', () => load(true));
    form.addEventListener('submit', async event => {
        event.preventDefault();
        if (!content.value.trim()) return;
        const version = editorVersion, savingOwner = owner;
        if (pendingSaves.has(version)) return;
        const savedContent = content.value.trim(), savedTitle = title.value.trim();
        pendingSaves.add(version); updateSaveButton();
        try {
            const data = await request('/api/notes', {...draft, content:savedContent, title:savedTitle}, savingOwner);
            // A save can finish after the user opens another excerpt, starts a
            // new note, or edits this note. Never clear that newer unsaved work.
            if (version === editorVersion && content.value.trim() === savedContent && title.value.trim() === savedTitle) clearDraft();
            showFeedbackToast(data.created === false ? '这段内容已在笔记中' : '已保存到笔记');
            if (dialog.open) await load();
        } catch (error) {
            if (version === editorVersion && owner === savingOwner && sessionId === savingOwner) status.textContent = error.message;
        } finally {
            pendingSaves.delete(version); updateSaveButton();
        }
    });

    // A web page can add its own selection menu; untouched areas keep the browser menu.
    const menu = document.createElement('div'); menu.className = 'selection-menu'; menu.hidden = true;
    menu.setAttribute('role', 'menu'); menu.setAttribute('aria-label', '选中文字');
    menu.innerHTML = '<button type="button" role="menuitem" data-copy>复制</button><button type="button" role="menuitem" data-note>保存到笔记</button>';
    document.body.appendChild(menu);
    let selectionDraft = null;
    document.querySelector('#chat-container').addEventListener('contextmenu', event => {
        if (event.shiftKey) return;
        const selection = window.getSelection();
        const text = selection?.toString().trim();
        const message = event.target.closest('.message.assistant');
        if (!text || !message || !selection.rangeCount) return;
        const range = selection.getRangeAt(0);
        if (!message.contains(range.startContainer) || !message.contains(range.endContainer)) return;
        event.preventDefault();
        selectionDraft = {content:text, source_type:'selection', conversation_id:message.dataset.conversationId || '', message_id:message.dataset.messageId || ''};
        menu.hidden = false;
        menu.style.left = Math.max(8, Math.min(event.clientX, innerWidth - menu.offsetWidth - 8)) + 'px';
        menu.style.top = Math.max(8, Math.min(event.clientY, innerHeight - menu.offsetHeight - 8)) + 'px';
        menu.querySelector('button').focus({preventScroll:true});
    });
    menu.querySelector('[data-note]').addEventListener('click', () => { menu.hidden = true; openChatNotes(selectionDraft); });
    menu.querySelector('[data-copy]').addEventListener('click', async () => {
        menu.hidden = true;
        try { await navigator.clipboard.writeText(selectionDraft?.content || ''); showFeedbackToast('已复制'); }
        catch (_) { showFeedbackToast('复制失败，请按 Ctrl+C 复制', 'error'); }
    });
    document.addEventListener('pointerdown', event => { if (!menu.contains(event.target)) menu.hidden = true; });
    document.addEventListener('keydown', event => { if (event.key === 'Escape') menu.hidden = true; });
    document.addEventListener('scroll', () => { menu.hidden = true; }, true);
})();
