/* Account settings, progressive profile intake and accessible input controls. */
(function () {
    'use strict';
    const byId = id => document.getElementById(id);
    const esc = value => escapeHtml(String(value == null ? '' : value));
    const notify = (message, type = 'info') => showFeedbackToast(message, type);
    let modelSettings = null;
    let intake = { questions: [], answers: {}, regions: {}, index: 0 };

    async function requestJson(url, options = {}) {
        const expectedSession = sessionId;
        const response = await fetch(url, { cache: 'no-store', ...options,
            headers: { 'Content-Type': 'application/json', ...getAuthHeaders(), ...(options.headers || {}) } });
        const data = await response.json();
        if (sessionId !== expectedSession) throw new Error('账号已切换，请重新打开此页面。');
        if (!response.ok) throw new Error(data.error?.message || data.message || `请求失败 (${response.status})`);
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
        const legacyOwner = localStorage.getItem('api_key_owner');
        const legacy = modelSettings && !saved && (!legacyOwner || legacyOwner === userId)
            && localStorage.getItem('api_provider') === provider ? localStorage.getItem('api_key') : null;
        byId('api-key-input').value = '';
        byId('api-key-input').placeholder = saved ? '已加密保存；只切换模型可留空' : '首次使用此提供商需填写 API Key';
        byId('api-model-input').value = saved?.model || modelSettings?.defaults?.[provider] || '';
        byId('model-recommend').textContent = saved ? '此提供商的密钥已保存。输入该账号有权限使用的模型 ID 即可切换。'
            : '首次配置请填写密钥和模型 ID。模型可用性由提供商及你的账号权限决定。';
        if (legacy) {
            byId('api-key-input').value = legacy;
            byId('api-model-input').value = localStorage.getItem('api_model') || modelSettings.defaults?.[provider] || '';
            byId('model-recommend').textContent = '检测到本机旧配置，尚未绑定当前账号。点击保存后才会加密迁入；取消或失败会保留旧配置。';
        }
    };

    window.showApiKeyModal = async function () {
        if (!sessionId) { showAuthModal('login'); return; }
        // Keep the only legacy copy until this account explicitly saves it.
        modelSettings = null;
        byId('api-key-modal').classList.remove('hidden');
        byId('api-key-input').value = '';
        byId('model-recommend').textContent = '正在读取本账号的模型设置…';
        try {
            modelSettings = await requestJson('/api/settings/model');
            byId('api-provider-select').value = modelSettings.provider || localStorage.getItem('api_provider') || 'deepseek';
            window.onProviderChange();
        } catch (error) { byId('model-recommend').textContent = error.message; }
    };

    window.saveApiKey = async function () {
        if (!sessionId) { showAuthModal('login'); return; }
        const provider = byId('api-provider-select').value;
        const model = byId('api-model-input').value.trim();
        const apiKey = byId('api-key-input').value.trim();
        const owner = userId, ownerSession = sessionId;
        const button = document.querySelector('#api-key-modal .btn-save');
        button.disabled = true;
        try {
            await requestJson(apiKey ? '/api/settings/api-key' : '/api/settings/model', {
                method: 'POST', body: JSON.stringify({ provider, model: model || null,
                    ...(apiKey ? { api_key: apiKey } : {}) })
            });
            if (sessionId !== ownerSession || userId !== owner) throw new Error('账号已切换，请重新打开此页面。');
            const legacyOwner = localStorage.getItem('api_key_owner');
            if (apiKey && (!legacyOwner || legacyOwner === owner)
                    && localStorage.getItem('api_key') === apiKey && localStorage.getItem('api_provider') === provider) {
                localStorage.removeItem('api_key');
                localStorage.removeItem('api_model');
                localStorage.removeItem('api_key_owner');
            }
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
            intake = { questions: data.questions || [], answers: {}, regions: {}, index: 0 };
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
        if (q.type === 'region_select') return;
        const other = byId('intake-other-value');
        if (other) { intake.answers[q.field] = { choice: 'other', text: other.value.trim() }; return; }
        if (input && input.value.trim()) intake.answers[q.field] = ['number', 'number_input'].includes(q.type) ? Number(input.value) : input.value.trim();
        else if (input) delete intake.answers[q.field];
    }

    function renderRegion(q, container) {
        container.classList.add('beta-region-options');
        const selected = intake.regions[q.field] || (intake.regions[q.field] = ['', '', '']);
        const provinces = q.options || [];
        const province = provinces.find(item => item.code === selected[0]);
        const cities = province?.children || [];
        const city = cities.find(item => item.code === selected[1]);
        const districts = city?.children || [];
        const groups = [provinces, cities, districts];
        ['省 / 自治区 / 直辖市', '城市', '区县（可选）'].forEach((label, level) => {
            const wrapper = document.createElement('label');
            wrapper.textContent = label;
            const select = document.createElement('select');
            select.id = `intake-region-${level}`;
            select.setAttribute('aria-label', label);
            const placeholder = document.createElement('option');
            placeholder.value = '';
            placeholder.textContent = level === 2 ? '暂不细分区县' : `请选择${level === 0 ? '省级地区' : '城市'}`;
            select.appendChild(placeholder);
            for (const item of groups[level]) {
                const option = document.createElement('option');
                option.value = item.code; option.textContent = item.name; select.appendChild(option);
            }
            select.value = selected[level];
            select.disabled = level > 0 && !groups[level].length;
            select.onchange = () => {
                selected[level] = select.value;
                for (let i = level + 1; i < 3; i++) selected[i] = '';
                const p = provinces.find(item => item.code === selected[0]);
                const c = p?.children?.find(item => item.code === selected[1]);
                const d = c?.children?.find(item => item.code === selected[2]);
                if (p && (p.leaf === true || c)) {
                    intake.answers[q.field] = [...new Set([p.name, c?.name, d?.name].filter(Boolean))].join('');
                } else delete intake.answers[q.field];
                renderIntake();
                byId(`intake-region-${level}`).focus();
            };
            wrapper.appendChild(select); container.appendChild(wrapper);
        });
        const note = document.createElement('small');
        note.textContent = '区县可不选；列表未覆盖的地区可先选到城市，或跳过这题。';
        container.appendChild(note);
    }

    function renderIntake() {
        const q = intake.questions[intake.index];
        byId('intake-progress').textContent = `个性化设置 · ${intake.index + 1} / ${intake.questions.length} · 可跳过`;
        byId('intake-title').textContent = q.question;
        byId('intake-why').textContent = q.why || '用于提供更合适的建议。未填写的内容会在需要时再询问。';
        byId('intake-error').textContent = '';
        const options = byId('intake-options');
        options.innerHTML = '';
        options.classList.remove('beta-region-options');
        if (q.type === 'region_select') renderRegion(q, options);
        else if (!q.options?.length || ['text', 'number', 'text_input', 'number_input'].includes(q.type)) {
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
            if (q.allow_other) {
                const value = intake.answers[q.field];
                const selected = value?.choice === 'other';
                const button = document.createElement('button');
                button.type = 'button'; button.className = 'beta-option'; button.textContent = '其他';
                button.setAttribute('aria-pressed', String(selected));
                button.onclick = () => { if (!selected) intake.answers[q.field] = { choice: 'other', text: '' }; renderIntake(); byId('intake-other-value').focus(); };
                options.appendChild(button);
                if (selected) {
                    const label = document.createElement('label'); label.className = 'beta-other-input';
                    label.textContent = '请填写你的其他优先目标';
                    const input = document.createElement('input'); input.id = 'intake-other-value';
                    input.type = 'text'; input.maxLength = (q.other_max_length || 120) * 2;
                    input.setAttribute('aria-describedby', 'intake-error');
                    input.placeholder = '例如：照顾老人，避免长时间步行'; input.value = value.text || '';
                    input.oninput = () => { intake.answers[q.field] = { choice: 'other', text: input.value }; };
                    input.onkeydown = event => { if (event.key === 'Enter' && !event.isComposing) { event.preventDefault(); advanceIntake(false); } };
                    label.appendChild(input); options.appendChild(label);
                }
            }
        }
        byId('intake-prev').disabled = intake.index === 0;
        byId('intake-next').textContent = intake.index === intake.questions.length - 1 ? '保存设置' : '下一步';
    }

    async function advanceIntake(skip) {
        const q = intake.questions[intake.index];
        if (skip) delete intake.answers[q.field]; else readIntakeValue();
        if (skip && q.type === 'region_select') delete intake.regions[q.field];
        if (!skip && q.type === 'region_select' && intake.regions[q.field]?.[0] && !(q.field in intake.answers)) {
            byId('intake-error').textContent = '请选择城市，或跳过这题。'; return;
        }
        if (!skip && intake.answers[q.field]?.choice === 'other' && (!intake.answers[q.field].text.trim()
            || Array.from(intake.answers[q.field].text).length > (q.other_max_length || 120)
            || /[\u0000-\u001f\u007f-\u009f\u2028\u2029]/.test(intake.answers[q.field].text))) {
            byId('intake-error').textContent = '请填写其他优先目标（1至120字的单行内容），或选择已有选项、跳过这题。';
            byId('intake-other-value').setAttribute('aria-invalid','true');
            byId('intake-other-value').focus(); return;
        }
        if (intake.index < intake.questions.length - 1) { intake.index += 1; renderIntake(); return; }
        byId('intake-next').disabled = true;
        byId('intake-skip').disabled = true;
        try {
            const token = sessionId, dialog = byId('profile-intake-dialog');
            const body = JSON.stringify({version:2, answers:intake.answers,
                skipped_fields:intake.questions.map(item => item.field).filter(field => !(field in intake.answers))});
            const submit = () => requestJson('/api/onboarding/submit', {method:'POST', body});
            if (window.UtilityMixer?.enqueue) await window.UtilityMixer.enqueue(token, submit);
            else await submit();
            if (sessionId !== token || dialog !== byId('profile-intake-dialog')) return;
            window.UtilityMixer?.notifyChange?.();
            dialog?.remove();
            await loadProfile();
            notify('设置已保存。以后也可以在对话中补充或更正。', 'success');
        } catch (error) {
            if (!byId('intake-error')) return;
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
        const owner = sessionId, identity = identityEpoch;
        const base = await previousLoadProfile();
        if (!base?.rendered || !owner || owner !== sessionId || identity !== identityEpoch) return base;
        const generation = profileRequestVersion;
        try {
            const result = await requestJson(`/api/profile/${encodeURIComponent(userId || 'me')}`);
            if (owner !== sessionId || identity !== identityEpoch || generation !== profileRequestVersion) return;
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
                water_conservation:'家庭节水',carbon_offset:'碳抵消与碳普惠',renewable_energy:'可再生能源',green_travel:'绿色出行',energy_efficiency:'高效节能',
                vegetarian:'素食',secondhand:'优先二手',short:'简短直接',medium:'重点加步骤',long:'详细解释'};
            let html = '<h2>我的生活资料</h2><p>按领域查看已保存的信息。推测与明确事实分开显示，你可以随时补充或更正。</p><div class="profile-domain-tabs" role="tablist" aria-label="资料领域"></div><div class="beta-domain-grid">';
            const domainKeys=Object.keys(domains), initial=domains.home_energy?'home_energy':domainKeys[0];
            for (const [key, domain] of Object.entries(domains)) {
                const fields = domain.fields || domain.facts || {};
                const entries = Array.isArray(fields) ? fields.map((f, i) => [f.field || String(i), f]) : Object.entries(fields);
                html += `<section class="beta-domain" data-domain="${esc(key)}" role="tabpanel" aria-label="${esc(domain.label || key)}" ${key!==initial?'hidden':''}><h3>${esc(domain.label || key)}</h3><div class="profile-facts-grid">`;
                let visibleFacts = 0;
                for (const [name, value] of entries) {
                    const fact = value && typeof value === 'object' && !Array.isArray(value) ? value : { value };
                    if (fact.value == null || fact.value === '' || Array.isArray(fact.value) && !fact.value.length) continue;
                    visibleFacts++;
                    const cityNames={beijing:'北京',shanghai:'上海',chongqing:'重庆',guangzhou:'广州',shenzhen:'深圳',chengdu:'成都',hangzhou:'杭州',nanjing:'南京',tianjin:'天津',wuhan:'武汉'};
                    const displayValue = v => cityNames[v] || valueLabels[v] || (typeof v === 'boolean' ? (v ? '是' : '否') : String(v));
                    let shown = fact.display || (Array.isArray(fact.value) ? fact.value.map(displayValue).join('、') : displayValue(fact.value));
                    const fieldName=name.split('.').pop(), units={family_size:'人',home_size_sqm:'m²',home_area:'m²',area:'m²',monthly_electricity_bill:'元/月',monthly_water_bill:'元/月',monthly_gas_bill:'元/月',ac_temp_setting:'°C',ac_temperature:'°C',shower_minutes:'分钟',water_price_per_m3:'元/m³'};
                    if(!fact.display && typeof fact.value==='number' && units[fieldName])shown+=' '+units[fieldName];
                    const inferred = ['inferred', 'pending', 'unconfirmed'].includes(fact.status);
                    const estimated = fact.estimated === true || fact.status === 'estimated';
                    const period = {month:'每月',per_shower:'每次淋浴',week_per_person:'每人每周',year:'每年'}[fact.period] || fact.period;
                    const time = fact.observed_at || fact.confirmed_at || fact.updated_at;
                    const metadata = [estimated ? '用户估计' : inferred ? '待确认' : '已提供',
                        fact.source_label || sourceLabels[fact.source] || '已有资料', period,
                        time ? String(time).slice(0,19).replace('T',' ') : ''].filter(Boolean).join(' · ');
                    html += `<div class="beta-fact"><span class="profile-fact-label">${esc(fact.label || name)}</span><div class="beta-fact-value"><strong>${esc(estimated && !String(shown).startsWith('约') ? '约 ' + shown : shown)}</strong><span class="profile-fact-status">${estimated?'估计':inferred?'待确认':'已提供'}</span>
                        <details><summary>来源与时间</summary><small>${esc(metadata)}</small></details></div></div>`;
                }
                if (!visibleFacts) html += '<p>尚未确认此领域的信息，可在需要时补充。</p>';
                html += '</div></section>';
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
            const tabs=panel.querySelector('.profile-domain-tabs');
            for(const key of domainKeys){const button=document.createElement('button');button.type='button';button.role='tab';
                button.id='profile-domain-tab-'+key;button.textContent=domains[key].label||key;
                button.setAttribute('aria-controls','profile-domain-panel-'+key);
                button.setAttribute('aria-selected',String(key===initial));button.tabIndex=key===initial?0:-1;
                button.addEventListener('click',()=>{tabs.querySelectorAll('button').forEach(b=>{b.setAttribute('aria-selected',String(b===button));b.tabIndex=b===button?0:-1;});
                    panel.querySelectorAll('[data-domain]').forEach(section=>section.hidden=section.dataset.domain!==key);});
                tabs.append(button);
                const section=Array.from(panel.querySelectorAll('[data-domain]')).find(n=>n.dataset.domain===key);
                section.id='profile-domain-panel-'+key;section.setAttribute('aria-labelledby',button.id);
            }
            tabs.addEventListener('keydown',event=>{if(!['ArrowLeft','ArrowRight','Home','End'].includes(event.key))return;
                const buttons=Array.from(tabs.querySelectorAll('button')),index=buttons.indexOf(document.activeElement);if(index<0)return;
                event.preventDefault();const next=event.key==='Home'?0:event.key==='End'?buttons.length-1:(index+(event.key==='ArrowRight'?1:-1)+buttons.length)%buttons.length;
                buttons[next].click();buttons[next].focus();});
            // Keep the current commit/revision and complete household fields
            // rendered by the base view. Domain overview augments that view and deduplicates the redundant 12-field household block.
            target.querySelectorAll('.profile-card').forEach(card => {
                const h3 = card.querySelector('h3');
                if (h3 && h3.textContent.includes('家庭节能画像')) card.hidden = true;
            });
            target.prepend(panel);
        } catch (_) { /* Existing profile view remains usable if domain metadata is unavailable. */ }
        return base;
    };

    window.loadPolicies = async function () {
        const container = byId('policy-container');
        container.innerHTML = '<p>正在读取绿色低碳动态…</p>';
        const fmtChecked = raw => {
            if (!raw) return '';
            const s = String(raw).trim();
            const d = new Date(s);
            if (!Number.isNaN(d.getTime())) {
                const pad = n => String(n).padStart(2, '0');
                return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
            }
            return s.slice(0, 16).replace('T', ' ');
        };
        try {
            const [latest, freshness] = await Promise.all([
                requestJson('/api/policy/latest?limit=50'), requestJson('/api/policy/freshness').catch(() => ({}))
            ]);
            const policies = Array.isArray(latest) ? latest : latest.policies || [];
            let curType = 'all', curQuery = '', curLimit = 12;
            function render() {
                const checked = fmtChecked(freshness.last_success || freshness.last_success_at || freshness.last_checked_at);
                const error = freshness.last_error;
                const q = curQuery.trim().toLowerCase();
                const visible = policies.filter(p => {
                    const typeOk = curType === 'all' || (p.content_type || p.article_type || p.kind || 'policy') === curType;
                    if (!typeOk) return false;
                    if (!q) return true;
                    return `${p.title || ''} ${p.summary || ''} ${p.source || ''}`.toLowerCase().includes(q);
                });
                const shown = visible.slice(0, curLimit);
                container.innerHTML = `<div class="beta-policy-intro"><h2>绿色低碳动态</h2>
                    <p>每日同步权威环保与能源动态，请以卡片上的发布日期为准。${checked ? '最近检查：' + esc(checked) : '尚无成功联网检查记录'}${error ? '；部分来源近期检查受限。' : ''}</p>
                    <div class="policy-toolbar">
                        <input type="search" id="policy-search-input" class="policy-search" placeholder="搜索政策标题、关键词或来源…" aria-label="搜索绿色低碳动态" value="${esc(curQuery)}" />
                        <select class="beta-policy-filter" id="policy-type-filter" aria-label="动态类型"><option value="all">全部动态（${policies.length}）</option><option value="policy">政策法规</option><option value="news">低碳新闻</option></select>
                    </div></div>`;
                const filterEl = byId('policy-type-filter');
                if (filterEl) {
                    filterEl.value = curType;
                    filterEl.onchange = event => { curType = event.target.value; curLimit = 12; render(); };
                }
                const searchEl = byId('policy-search-input');
                if (searchEl) {
                    searchEl.oninput = event => { curQuery = event.target.value; curLimit = 12; render(); const el = byId('policy-search-input'); if (el) { el.focus(); el.setSelectionRange(curQuery.length, curQuery.length); } };
                }
                if (!shown.length) container.insertAdjacentHTML('beforeend', '<p class="market-empty">没有匹配的绿色低碳动态。</p>');
                for (const p of shown) {
                    const source = safeSource(p.source_url || p.url);
                    const published = p.publish_date || null;
                    const historical = published && Number.isFinite(Date.parse(published)) && Date.now() - Date.parse(published) > 180 * 86400000;
                    const askPrompt = `请结合我家情况，帮我解读这条绿色低碳政策/动态：《${p.title || ''}》`;
                    container.insertAdjacentHTML('beforeend', `<article class="policy-card"><h3>${esc(p.title)}</h3>
                        <div class="policy-meta"><span class="beta-date">${p.date_verified ? '发布' : '存档日期'}：${esc(published || '来源未注明')}</span><span>${esc(p.source || '来源待核验')}</span>
                        ${historical ? '<span class="beta-historical">历史发布</span>' : ''}</div>
                        <p class="policy-summary policy-summary-clamp">${esc(p.summary || '请查看原文。')}</p>
                        <div class="policy-card-actions">
                            <button type="button" class="policy-ask-btn" data-ask-policy="${esc(askPrompt)}">▶ 问智能体解读</button>
                            ${source ? '<a class="beta-policy-source" target="_blank" rel="noopener noreferrer" href="' + esc(source) + '">查看来源原文 ↗</a>' : ''}
                        </div></article>`);
                }
                if (visible.length > shown.length) {
                    container.insertAdjacentHTML('beforeend', `<div class="policy-load-more-wrap"><button type="button" class="policy-load-more" id="policy-load-more">加载更多动态（还剩 ${visible.length - shown.length} 条）</button></div>`);
                    const moreBtn = byId('policy-load-more');
                    if (moreBtn) moreBtn.onclick = () => { curLimit += 12; render(); };
                }
                container.querySelectorAll('[data-ask-policy]').forEach(btn => {
                    btn.onclick = () => window.launchSkillPack?.(
                        btn.getAttribute('data-ask-policy') || '',
                        { source: 'policy', closeLabel: '返回资讯' }
                    );
                });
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
