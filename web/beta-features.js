/* Account settings, progressive profile intake and accessible input controls. */
(function () {
    'use strict';
    const byId = id => document.getElementById(id);
    const esc = value => escapeHtml(String(value == null ? '' : value));
    const notify = (message, type = 'info') => showFeedbackToast(message, type);
    let modelSettings = null;
    let intake = { questions: [], answers: {}, index: 0 };

    async function requestJson(url, options = {}) {
        const expectedSession = sessionId;
        const response = await fetch(url, { cache: 'no-store', ...options,
            headers: { 'Content-Type': 'application/json', ...getAuthHeaders(), ...(options.headers || {}) } });
        const data = await response.json();
        if (sessionId !== expectedSession) throw new Error('账号已切换，请重新打开此页面。');
        if (!response.ok) throw new Error(data.message || `请求失败 (${response.status})`);
        return data;
    }

    function createDialog(id, contents) {
        const previous = byId(id);
        if (previous) previous.remove();
        const dialog = document.createElement('div');
        dialog.id = id;
        dialog.className = 'beta-dialog';
        dialog.setAttribute('role', 'dialog');
        dialog.setAttribute('aria-modal', 'true');
        dialog.innerHTML = `<div class="beta-dialog-panel">${contents}</div>`;
        document.body.appendChild(dialog);
        return dialog;
    }

    window.onProviderChange = function () {
        const provider = byId('api-provider-select').value;
        const saved = (modelSettings?.profiles || []).find(p => p.provider === provider);
        byId('api-key-input').value = '';
        byId('api-key-input').placeholder = saved ? '已加密保存；只切换模型可留空' : '首次使用此提供商需填写 API Key';
        byId('api-model-input').value = saved?.model || modelSettings?.defaults?.[provider] || '';
        byId('model-recommend').textContent = saved ? '此提供商的密钥已保存。输入该账号有权限使用的模型 ID 即可切换。'
            : '首次配置请填写密钥和模型 ID。模型可用性由提供商及你的账号权限决定。';
    };

    window.showApiKeyModal = async function () {
        if (!sessionId) { showAuthModal('login'); return; }
        // Remove legacy plaintext browser credentials; the server stores encrypted per-account keys.
        try { localStorage.removeItem('api_key'); } catch (_) {}
        byId('api-key-modal').classList.remove('hidden');
        byId('api-key-input').value = '';
        byId('model-recommend').textContent = '正在读取本账号的模型设置…';
        try {
            modelSettings = await requestJson('/api/settings/model');
            byId('api-provider-select').value = modelSettings.provider || 'deepseek';
            window.onProviderChange();
        } catch (error) { byId('model-recommend').textContent = error.message; }
    };

    window.saveApiKey = async function () {
        if (!sessionId) { showAuthModal('login'); return; }
        const provider = byId('api-provider-select').value;
        const model = byId('api-model-input').value.trim();
        const apiKey = byId('api-key-input').value.trim();
        const button = document.querySelector('#api-key-modal .btn-save');
        button.disabled = true;
        try {
            await requestJson(apiKey ? '/api/settings/api-key' : '/api/settings/model', {
                method: 'POST', body: JSON.stringify({ provider, model: model || null,
                    ...(apiKey ? { api_key: apiKey } : {}) })
            });
            byId('api-key-input').value = '';
            hideApiKeyModal();
            notify(`已切换到 ${provider} / ${model || '默认模型'}，下一轮回答生效。`, 'success');
        } catch (error) { notify(error.message, 'error'); }
        finally { button.disabled = false; }
    };

    window.openProfileIntake = async function () {
        if (!sessionId) { showAuthModal('login'); return; }
        hideOnboardingModal();
        try {
            const data = await requestJson('/api/onboarding/questions?version=2');
            intake = { questions: data.questions || [], answers: {}, index: 0 };
            if (!intake.questions.length) throw new Error('个性化设置暂时不可用');
            createDialog('profile-intake-dialog', `
                <div class="beta-step-label" id="intake-progress"></div>
                <h2 id="intake-title"></h2><p id="intake-why"></p>
                <div id="intake-options" class="beta-options"></div>
                <div id="intake-error" class="beta-error" aria-live="polite"></div>
                <div class="beta-actions">
                    <button type="button" id="intake-prev">上一步</button>
                    <button type="button" id="intake-next" class="primary">下一步</button>
                    <button type="button" id="intake-skip">跳过这题</button>
                    <button type="button" id="intake-close">稍后完善</button>
                </div>`);
            byId('intake-prev').onclick = () => { readIntakeValue(); intake.index = Math.max(0, intake.index - 1); renderIntake(); };
            byId('intake-next').onclick = () => advanceIntake(false);
            byId('intake-skip').onclick = () => advanceIntake(true);
            byId('intake-close').onclick = () => byId('profile-intake-dialog').remove();
            renderIntake();
        } catch (error) { notify(error.message, 'error'); }
    };
    window.startOnboarding = window.openProfileIntake;
    window.openOnboardingSettings = window.openProfileIntake;

    function readIntakeValue() {
        const q = intake.questions[intake.index], input = byId('intake-value');
        if (input && input.value.trim()) intake.answers[q.field] = ['number', 'number_input'].includes(q.type) ? Number(input.value) : input.value.trim();
        else if (input) delete intake.answers[q.field];
    }

    function renderIntake() {
        const q = intake.questions[intake.index];
        byId('intake-progress').textContent = `个性化设置 · ${intake.index + 1} / ${intake.questions.length} · 可跳过`;
        byId('intake-title').textContent = q.question;
        byId('intake-why').textContent = q.why || '用于提供更合适的建议。未填写的内容会在需要时再询问。';
        byId('intake-error').textContent = '';
        const options = byId('intake-options');
        options.innerHTML = '';
        if (!q.options?.length || ['text', 'number', 'text_input', 'number_input'].includes(q.type)) {
            options.innerHTML = `<input id="intake-value" aria-label="${esc(q.question)}" type="${['number', 'number_input'].includes(q.type) ? 'number' : 'text'}"
                placeholder="${esc(q.placeholder || '可留空')}" value="${esc(intake.answers[q.field] ?? '')}">`;
        } else {
            for (const opt of q.options) {
                const button = document.createElement('button');
                button.type = 'button'; button.className = 'beta-option';
                button.textContent = opt.label;
                const multi = ['multi', 'multi_choice'].includes(q.type);
                const selected = multi ? (intake.answers[q.field] || []).includes(opt.value) : intake.answers[q.field] === opt.value;
                button.setAttribute('aria-pressed', String(selected));
                button.onclick = () => {
                    if (multi) {
                        const values = new Set(intake.answers[q.field] || []);
                        if (values.has(opt.value)) values.delete(opt.value); else values.add(opt.value);
                        intake.answers[q.field] = [...values];
                    } else intake.answers[q.field] = opt.value;
                    renderIntake();
                };
                options.appendChild(button);
            }
        }
        byId('intake-prev').disabled = intake.index === 0;
        byId('intake-next').textContent = intake.index === intake.questions.length - 1 ? '保存设置' : '下一步';
    }

    async function advanceIntake(skip) {
        const q = intake.questions[intake.index];
        if (skip) delete intake.answers[q.field]; else readIntakeValue();
        if (intake.index < intake.questions.length - 1) { intake.index += 1; renderIntake(); return; }
        byId('intake-next').disabled = true;
        byId('intake-skip').disabled = true;
        try {
            await requestJson('/api/onboarding/submit', { method: 'POST', body: JSON.stringify({ version: 2,
                answers: intake.answers, skipped_fields: intake.questions.map(item => item.field).filter(field => !(field in intake.answers)) }) });
            byId('profile-intake-dialog').remove();
            await loadProfile();
            notify('设置已保存。以后也可以在对话中补充或更正。', 'success');
        } catch (error) {
            byId('intake-error').textContent = error.message;
            byId('intake-next').disabled = false; byId('intake-skip').disabled = false;
        }
    }

    function safeSource(url) {
        try { const parsed = new URL(url); return ['https:', 'http:'].includes(parsed.protocol) ? parsed.href : null; }
        catch (_) { return null; }
    }

    const previousLoadProfile = window.loadProfile;
    window.loadProfile = async function () {
        await previousLoadProfile();
        if (!sessionId) return;
        try {
            const result = await requestJson(`/api/profile/${encodeURIComponent(userId || 'me')}`);
            const profile = result.profile || result;
            const domains = result.domain_summary?.domains || profile.domain_summary?.domains || profile.domains || {};
            const target = byId('profile-container');
            const old = byId('profile-domain-overview'); if (old) old.remove();
            const panel = document.createElement('section'); panel.id = 'profile-domain-overview';
            panel.className = 'beta-profile-intro';
            const sourceLabels = { user_form: '你填写的', chat_explicit: '对话中明确提供', topic_learning: '根据对话推测', inferred: '待确认' };
            const valueLabels = {subway:'地铁',bus:'公交',bike:'骑行',walk:'步行',drive:'开车',mixed:'多种方式',none:'无需通勤',
                ac:'空调',fridge:'冰箱',washer:'洗衣机',electric_water_heater:'电热水器',gas_water_heater:'燃气热水器',
                water_heater:'热水器',dishwasher:'洗碗机',led_lights:'LED灯',easy:'方便省心',money:'省钱',eco:'尽量减碳',comfort:'舒适',
                low_carbon_travel:'低碳出行',energy_saving:'家庭节能',diet_eco:'低碳饮食',green_consumption:'绿色消费',waste_classification:'垃圾分类',
                vegetarian:'素食',secondhand:'优先二手',short:'简短直接',medium:'重点加步骤',long:'详细解释'};
            let html = '<h2>我了解你的哪些方面</h2><p>按领域查看已保存的信息。推测与明确事实分开显示，你可以随时补充或更正。</p><div class="beta-domain-grid">';
            for (const [key, domain] of Object.entries(domains)) {
                const fields = domain.fields || domain.facts || {};
                const entries = Array.isArray(fields) ? fields.map((f, i) => [f.field || String(i), f]) : Object.entries(fields);
                html += `<div class="beta-domain"><h3>${esc(domain.label || key)}</h3>`;
                let visibleFacts = 0;
                for (const [name, value] of entries) {
                    const fact = value && typeof value === 'object' && !Array.isArray(value) ? value : { value };
                    if (fact.value == null || fact.value === '' || Array.isArray(fact.value) && !fact.value.length) continue;
                    visibleFacts++;
                    const displayValue = v => valueLabels[v] || (typeof v === 'boolean' ? (v ? '是' : '否') : String(v));
                    const shown = fact.display || (Array.isArray(fact.value) ? fact.value.map(displayValue).join('、') : displayValue(fact.value));
                    const inferred = ['inferred', 'pending', 'unconfirmed'].includes(fact.status);
                    html += `<div class="beta-fact"><span>${esc(fact.label || name)}</span><span class="beta-fact-value">${esc(shown)}
                        <small>${inferred ? '待确认 · ' : ''}${esc(sourceLabels[fact.source] || fact.source || '已保存')}${fact.updated_at ? ' · ' + esc(String(fact.updated_at).slice(0, 10)) : ''}</small></span></div>`;
                }
                if (!visibleFacts) html += '<p>尚未确认此领域的信息，可在需要时补充。</p>';
                html += '</div>';
            }
            const learned = profile.preference_learning || {};
            const inferred = (learned.inferred_interests || []).map(v => valueLabels[v] || v);
            html += '</div>';
            if (inferred.length) html += `<p>对话中推测的兴趣（待确认）：${esc(inferred.join('、'))}</p>`;
            html += '<p>未填写的信息会在相关问题中按需询问；你可以在对话中直接更正已保存的信息。</p>';
            html += `<div class="beta-domain"><h3>互动记录</h3><p>已记录 ${Number(profile.statistics?.total_conversations) || 0} 次对话；
                ${Number((profile.eco_profile?.feedback_preferences?.events || []).length)} 次回答反馈。
                ${profile.updated_at ? '画像最近更新：' + esc(String(profile.updated_at).slice(0,19).replace('T',' ')) : ''}</p></div>`;
            panel.innerHTML = html;
            target.replaceChildren(panel);
        } catch (_) { /* Existing profile view remains usable if domain metadata is unavailable. */ }
    };

    window.loadPolicies = async function () {
        const container = byId('policy-container');
        container.innerHTML = '<p>正在读取绿色低碳动态…</p>';
        try {
            const [latest, freshness] = await Promise.all([
                requestJson('/api/policy/latest?limit=50'), requestJson('/api/policy/freshness').catch(() => ({}))
            ]);
            const policies = Array.isArray(latest) ? latest : latest.policies || [];
            function render(type = 'all') {
                const checked = freshness.last_success || freshness.last_success_at || freshness.last_checked_at;
                const error = freshness.last_error;
                container.innerHTML = `<div class="beta-policy-intro"><h2>绿色低碳动态</h2>
                    <p>每日检查各来源是否有新内容，常识类低频检查，每周校验全量知识。${checked ? '最近成功检查：' + esc(checked) : '尚无成功联网检查记录'}${error ? '；部分来源最近检查失败，内容可能有延迟。' : ''}</p>
                    <p>这里的「检查」只说明我们同步过该来源，不代表内容是新的——请以卡片上的「发布」日期为准。历史发布的内容不代表已失效。</p>
                    <select class="beta-policy-filter" id="policy-type-filter" aria-label="动态类型"><option value="all">全部动态</option><option value="policy">政策法规</option><option value="news">低碳新闻</option></select></div>`;
                byId('policy-type-filter').value = type;
                byId('policy-type-filter').onchange = event => render(event.target.value);
                const visible = policies.filter(p => type === 'all' || (p.content_type || p.article_type || p.kind || 'policy') === type);
                if (!visible.length) container.insertAdjacentHTML('beforeend', '<p>当前没有已保存的此类动态。成功检查后会更新。</p>');
                for (const p of visible) {
                    const source = safeSource(p.source_url || p.url);
                    const published = p.publish_date || null;
                    const historical = published && Number.isFinite(Date.parse(published)) && Date.now() - Date.parse(published) > 180 * 86400000;
                    container.insertAdjacentHTML('beforeend', `<article class="policy-card"><h3>${esc(p.title)}</h3>
                        <div class="policy-meta"><span class="beta-date">${p.date_verified ? '发布' : '存档日期（待核验）'}：${esc(published || '来源未注明')}</span><span>${esc(p.source || '来源待核验')}</span>
                        ${historical ? '<span class="beta-historical">历史发布</span>' : ''}</div>
                        <p class="policy-summary">${esc(p.summary || '请查看原文。')}</p>
                        ${p.fetched_at || p.updated_at ? '<p class="beta-input-note">同步于：' + esc(p.fetched_at || p.updated_at) + '（本条内容的发布时间见上方「发布」）</p>' : ''}
                        ${source ? '<a class="beta-policy-source" target="_blank" rel="noopener noreferrer" href="' + esc(source) + '">查看来源原文</a>' : ''}</article>`);
                }
            }
            render();
        } catch (error) { container.innerHTML = `<p>${esc(error.message)}</p>`; }
    };

    function initVoice() {
        const button = byId('voice-input-button'), status = byId('voice-input-status'), input = byId('message-input');
        const Recognition = window.SpeechRecognition || window.webkitSpeechRecognition;
        if (!Recognition) {
            button.disabled = true; button.title = '当前浏览器不支持网页语音识别，可使用系统键盘的语音输入。';
            status.textContent = '当前浏览器不支持网页语音，可使用系统键盘语音输入。'; return;
        }
        let recognition = null, finalText = '', prefix = '';
        button.onclick = () => {
            if (recognition) { recognition.stop(); return; }
            if (typeof isLoading !== 'undefined' && isLoading) return;
            recognition = new Recognition(); recognition.lang = 'zh-CN'; recognition.interimResults = true;
            recognition.continuous = false; prefix = input.value; finalText = '';
            const current = recognition;
            current.onstart = () => { button.setAttribute('aria-pressed', 'true'); button.textContent = '停止'; input.disabled = true; status.textContent = '正在听你说话…'; };
            current.onresult = event => {
                let interim = '';
                for (let i = event.resultIndex; i < event.results.length; i++) {
                    if (event.results[i].isFinal) finalText += event.results[i][0].transcript;
                    else interim += event.results[i][0].transcript;
                }
                input.value = prefix + (prefix && finalText ? ' ' : '') + finalText;
                status.textContent = interim || '文字已填入，结束后确认再发送。';
            };
            current.onerror = event => { status.textContent = event.error === 'not-allowed' ? '麦克风权限未开启，请在浏览器设置中允许。' : '语音服务暂不可用，可使用系统键盘语音或文字输入。'; };
            current.onend = () => {
                recognition = null; input.disabled = false; button.setAttribute('aria-pressed', 'false'); button.textContent = '语音';
                if (finalText) status.textContent = '转写完成，请确认文字后发送。';
                input.dispatchEvent(new Event('input', { bubbles: true })); input.focus();
            };
            try { current.start(); } catch (_) { recognition = null; input.disabled = false; status.textContent = '语音服务无法启动，请使用文字输入。'; }
        };
    }

    document.addEventListener('DOMContentLoaded', () => {
        const header = document.querySelector('.api-key-content h3'); if (header) header.textContent = '模型与 API Key';
        const info = document.querySelector('.api-key-content p'); if (info) info.textContent = '每个账号独立保存配置。同一提供商可直接切换模型，新增提供商需保存对应密钥。';
        document.querySelectorAll('.message.assistant .message-avatar').forEach(el => { el.innerHTML = '<img src="/agent-avatar.jpg" alt="智能体">'; });
        initVoice();
    });
}());
