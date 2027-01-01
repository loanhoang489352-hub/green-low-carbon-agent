/*
 * chat-composer-v2.js
 * Modern 2-row Composer, 3-Column Welcome Cards, Dual-Pane `/` Command Palette,
 * `@` Context Mentions, Dynamic SVG Context Usage Ring & Streaming Stage/Cursor Visibility
 */
(function (global) {
    'use strict';

    const CIRCUMFERENCE = 2 * Math.PI * 8.5; // r = 8.5 -> ~53.4

    const WELCOME_SCENARIOS = [
        {
            icon: '🚲',
            title: '低碳出行规划',
            prompts: [
                '从北京西站到天安门怎么去最环保？',
                '上海虹桥站到陆家嘴地铁和打车碳排差多少？',
                '周末从杭州去千岛湖 2 天低碳出行怎么规划？'
            ]
        },
        {
            icon: '⚡',
            title: '家庭节能改造',
            prompts: [
                '夏季空调和冰箱怎么设置既舒适又最省电？',
                '居民峰谷电价下怎么错峰使用洗衣机和热水器？',
                '家里想换一级能效家电，怎么评估省电回本周期？'
            ]
        },
        {
            icon: '📜',
            title: '低碳政策与碳排解读',
            prompts: [
                '居民阶梯电价一般按什么档位划分？',
                '地铁、公交、新能源车和燃油车碳排系数差多少？',
                '个人碳普惠减排量一般如何核算与参与？'
            ]
        }
    ];

    const AT_CONTEXT_GROUPS = [
        {
            group: '画像分域',
            items: [
                { id: 'ctx:profile_travel', label: '@出行画像偏好', desc: '仅注入通勤方式与出行约束' },
                { id: 'ctx:profile_energy', label: '@家庭节能画像', desc: '仅注入家电与电价相关事实' }
            ]
        },
        {
            group: '政策与知识库',
            items: [
                { id: 'ctx:kb_tariff', label: '@阶梯与峰谷电价政策', desc: '检索现行省市居民电价文档' },
                { id: 'ctx:kb_carbon', label: '@碳排放核算因子库', desc: '引用官方交通与电力排放因子' }
            ]
        },
        {
            group: '历史与笔记',
            items: [
                { id: 'ctx:history_recent', label: '@最近历史对话', desc: '关联同主题历史方案上下文' },
                { id: 'ctx:notes_saved', label: '@已保存笔记', desc: '引用当前会话收藏要点' }
            ]
        }
    ];

    const ROUTING_MODES = [
        { id: 'smart', label: '智能路由', desc: '按意图自动选择技能与工具' },
        { id: 'plan', label: '先规划再确认', desc: '先生成可执行计划，确认后再调用工具' },
        { id: 'pack', label: '指定编排包', desc: '按多阶段技能包流程与人工卡点执行' }
    ];

    const COMMAND_ITEMS = [
        { id: 'cmd:new', name: '开启新对话', slug: '/new', badge: '指令', cat: '常用指令', action: () => global.startNewConversation?.() },
        { id: 'cmd:memory', name: '查看记忆与画像', slug: '/memory', badge: '指令', cat: '常用指令', action: () => global.MemoryHub?.open?.() },
        { id: 'cmd:notes', name: '打开会话笔记', slug: '/notes', badge: '指令', cat: '常用指令', action: () => global.openChatNotes?.() }
    ];

    const CTX_SOURCE_DEFAULTS = [
        { id: 'kb_policy', group: 'knowledge', label_zh: '绿色政策与阶梯电价知识库', label_en: 'Green Policy & Tariff KB', enabled: true },
        { id: 'kb_carbon', group: 'knowledge', label_zh: '权威交通与电力碳排因子库', label_en: 'Official Carbon Factor DB', enabled: false },
        { id: 'profile_domain', group: 'profile', label_zh: '当前领域用户画像分域', label_en: 'Domain-Scoped User Profile', enabled: true },
        { id: 'memory_recent', group: 'profile', label_zh: '跨会话近期行为与偏好记忆', label_en: 'Recent Cross-Session Memory', enabled: false }
    ];

    const state = {
        locale: (function () { try { return global.localStorage.getItem('green_agent_locale') || 'zh'; } catch (_) { return 'zh'; } })(),
        routingMode: 'smart',
        attached: [], // [{id, label, kind: 'context'|'skill'|'pack'}]
        ctxSources: CTX_SOURCE_DEFAULTS.map(x => Object.assign({}, x)),
        ctxDrawerOpen: false,
        modelName: '默认模型',
        ctxUsage: { used_tokens: 1200, max_tokens: 32768, percent: 4, used_k: 1.2, max_k: 32.8 },
        slashOpen: false,
        slashTab: 'skills',
        slashCat: 'all',
        slashIdx: 0,
        atOpen: false,
        catalogSkills: [],
        catalogPacks: []
    };

    function escapeHtml(value) {
        return String(value == null ? '' : value)
            .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
            .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
    }

    function authHeaders() {
        const token = global.localStorage.getItem('green_agent_session_id');
        return token ? { 'Authorization': 'Bearer ' + token } : {};
    }

    function renderWelcomeCards() {
        const welcome = document.getElementById('welcome');
        if (!welcome || welcome.dataset.v2Rendered) return;
        welcome.dataset.v2Rendered = '1';
        welcome.innerHTML =
            '<span class="welcome-eyebrow">GREEN AGENT · 低碳生活助手</span>' +
            '<h2>今天，想先改善哪一件事？</h2>' +
            '<p>低碳出行规划、家庭节能改造与政策解读，实时取证并流式作答。</p>' +
            '<div class="welcome-scenarios" role="list" aria-label="低碳场景快捷入口">' +
            WELCOME_SCENARIOS.map(sc =>
                '<section class="welcome-scenario-card" role="listitem">' +
                '<div class="welcome-scenario-head"><span class="welcome-scenario-icon" aria-hidden="true">' + sc.icon + '</span>' +
                '<h3>' + escapeHtml(sc.title) + '</h3></div>' +
                sc.prompts.map(p =>
                    '<button type="button" class="welcome-prompt-btn" data-welcome-prompt="' + escapeHtml(p) + '">' + escapeHtml(p) + '</button>'
                ).join('') +
                '</section>'
            ).join('') +
            '</div>';

        welcome.addEventListener('click', ev => {
            const btn = ev.target.closest('[data-welcome-prompt]');
            if (!btn) return;
            const input = document.getElementById('message-input');
            if (!input) return;
            input.value = btn.dataset.welcomePrompt;
            input.dispatchEvent(new Event('input', { bubbles: true }));
            input.focus();
        });
    }

    function upgradeComposer() {
        const inputArea = document.querySelector('#chat-tab .input-area');
        const wrapper = inputArea && inputArea.querySelector('.input-wrapper');
        const textarea = document.getElementById('message-input');
        if (!inputArea || !wrapper || !textarea || inputArea.dataset.v2Composer) return;
        inputArea.dataset.v2Composer = '1';

        textarea.placeholder = '输入 @ 引用画像、历史对话、政策/知识等上下文；输入 / 触发技能或编排包';
        textarea.rows = 2;

        // Hide voice button cleanly if browser lacks SpeechRecognition
        const voiceBtn = document.getElementById('voice-input-button');
        const hasSpeech = Boolean(global.SpeechRecognition || global.webkitSpeechRecognition);
        if (voiceBtn && !hasSpeech) {
            voiceBtn.hidden = true;
            voiceBtn.style.display = 'none';
        }

        const card = document.createElement('div');
        card.className = 'composer-card';
        card.id = 'composer-card';

        const attachedBar = document.createElement('div');
        attachedBar.className = 'composer-attached-chips';
        attachedBar.id = 'composer-attached-chips';
        attachedBar.setAttribute('aria-label', '已挂载上下文与技能');

        const slashPopover = document.createElement('div');
        slashPopover.className = 'composer-popover';
        slashPopover.id = 'composer-slash-panel';
        slashPopover.hidden = true;
        slashPopover.setAttribute('role', 'dialog');
        slashPopover.setAttribute('aria-label', '快捷命令与技能面板');

        const atPopover = document.createElement('div');
        atPopover.className = 'composer-popover at-popover';
        atPopover.id = 'composer-at-menu';
        atPopover.hidden = true;
        atPopover.setAttribute('role', 'dialog');
        atPopover.setAttribute('aria-label', '引用上下文菜单');

        const ctxDrawer = document.createElement('div');
        ctxDrawer.className = 'composer-popover ctx-drawer';
        ctxDrawer.id = 'composer-ctx-drawer';
        ctxDrawer.hidden = true;
        ctxDrawer.setAttribute('role', 'dialog');
        ctxDrawer.setAttribute('aria-label', '知识与画像上下文开关');

        const bottomBar = document.createElement('div');
        bottomBar.className = 'composer-bottom-bar';
        bottomBar.innerHTML =
            '<div class="composer-left-pills">' +
            '<button type="button" class="composer-pill" id="composer-mode-pill" title="切换路由模式">⚡ <span data-role="mode-label">智能路由</span></button>' +
            '<button type="button" class="composer-pill" id="composer-ctx-pill" title="查看或挂载知识与画像来源">📚 <span data-role="ctx-count">2 项知识/画像</span></button>' +
            '<span class="composer-pill is-model" id="composer-model-pill" title="当前后端配置模型">🤖 <span data-role="model-name">默认模型</span></span>' +
            '</div>' +
            '<div class="composer-right-actions" id="composer-right-actions">' +
            '<div class="composer-ctx-ring-wrap">' +
            '<button type="button" class="composer-ctx-ring-btn" id="composer-ctx-ring" aria-label="上下文占用进度" aria-describedby="composer-ctx-tooltip">' +
            '<svg class="composer-ctx-ring-svg" viewBox="0 0 22 22" aria-hidden="true">' +
            '<circle class="composer-ctx-ring-track" cx="11" cy="11" r="8.5"></circle>' +
            '<circle class="composer-ctx-ring-fill" id="composer-ctx-ring-fill" cx="11" cy="11" r="8.5" stroke-dasharray="' + CIRCUMFERENCE.toFixed(2) + '" stroke-dashoffset="' + (CIRCUMFERENCE * 0.96).toFixed(2) + '"></circle>' +
            '</svg></button>' +
            '<div class="composer-ctx-tooltip" id="composer-ctx-tooltip" role="tooltip">截止当前会话消息，上下文已使用 4% (1.2k / 32.8k)</div>' +
            '</div>' +
            '<button type="button" class="composer-icon-btn" id="composer-at-btn" title="引用画像、历史或知识 (@)" aria-label="引用上下文">@</button>' +
            '<button type="button" class="composer-icon-btn" id="composer-slash-btn" title="触发技能或编排包 (/)" aria-label="触发技能或命令">/</button>' +
            '</div>';

        const sendBtn = wrapper.querySelector('.send-btn');
        const stopBtn = document.getElementById('stop-btn');
        wrapper.parentNode.insertBefore(card, wrapper);
        card.appendChild(slashPopover);
        card.appendChild(atPopover);
        card.appendChild(ctxDrawer);
        card.appendChild(attachedBar);
        card.appendChild(wrapper);
        card.appendChild(bottomBar);

        const rightActions = bottomBar.querySelector('#composer-right-actions');
        if (voiceBtn && hasSpeech) rightActions.appendChild(voiceBtn);
        if (stopBtn) rightActions.appendChild(stopBtn);
        if (sendBtn) rightActions.appendChild(sendBtn);

        // Bind Mode Pill
        const modePill = document.getElementById('composer-mode-pill');
        modePill.addEventListener('click', () => {
            const idx = ROUTING_MODES.findIndex(m => m.id === state.routingMode);
            const next = ROUTING_MODES[(idx + 1) % ROUTING_MODES.length];
            setRoutingMode(next.id);
        });

        // Bind Context Pill (`N 项知识/画像`) -> dedicated interactive checklist drawer
        document.getElementById('composer-ctx-pill').addEventListener('click', () => toggleCtxDrawer());
        document.getElementById('composer-at-btn').addEventListener('click', () => toggleAtMenu());
        document.getElementById('composer-slash-btn').addEventListener('click', () => toggleSlashMenu());

        // Trigger `/` or `@` from textarea
        textarea.addEventListener('input', () => {
            const val = textarea.value;
            if (val === '/') {
                openSlashMenu();
            } else if (val.endsWith('@')) {
                openAtMenu();
            } else if (!val.startsWith('/') && state.slashOpen) {
                closeSlashMenu();
            }
            // Refresh baseline local estimate as user types
            const estTokens = Math.max(state.ctxUsage.used_tokens, 1200 + Math.ceil(val.length * 1.4));
            updateContextUsage({
                used_tokens: estTokens,
                max_tokens: state.ctxUsage.max_tokens
            });
        });

        // Keyboard navigation for `/` dual-pane palette
        textarea.addEventListener('keydown', ev => {
            if (!state.slashOpen) {
                if (state.atOpen && ev.key === 'Escape') {
                    ev.preventDefault();
                    closeAtMenu();
                }
                return;
            }
            const items = currentSlashItems();
            if (ev.key === 'Escape') {
                ev.preventDefault();
                ev.stopPropagation();
                closeSlashMenu();
            } else if (ev.key === 'Tab') {
                ev.preventDefault();
                ev.stopPropagation();
                const tabs = ['skills', 'packs', 'commands', 'modes'];
                const next = tabs[(tabs.indexOf(state.slashTab) + 1) % tabs.length];
                state.slashTab = next;
                state.slashCat = 'all';
                state.slashIdx = 0;
                renderSlashPanel();
            } else if (ev.key === 'ArrowDown') {
                ev.preventDefault();
                ev.stopPropagation();
                if (items.length) {
                    state.slashIdx = (state.slashIdx + 1) % items.length;
                    renderSlashPanel();
                }
            } else if (ev.key === 'ArrowUp') {
                ev.preventDefault();
                ev.stopPropagation();
                if (items.length) {
                    state.slashIdx = (state.slashIdx - 1 + items.length) % items.length;
                    renderSlashPanel();
                }
            } else if (ev.key === 'Enter' && !ev.shiftKey) {
                ev.preventDefault();
                ev.stopPropagation();
                if (items[state.slashIdx]) selectSlashItem(items[state.slashIdx]);
            }
        }, true);

        document.addEventListener('click', ev => {
            if (state.slashOpen && !slashPopover.contains(ev.target) && ev.target.id !== 'composer-slash-btn' && ev.target.id !== 'message-input') {
                closeSlashMenu();
            }
            if (state.atOpen && !atPopover.contains(ev.target) && ev.target.id !== 'composer-at-btn') {
                closeAtMenu();
            }
            if (state.ctxDrawerOpen && !ctxDrawer.contains(ev.target) && !ev.target.closest('#composer-ctx-pill')) {
                closeCtxDrawer();
            }
        });
        document.addEventListener('keydown', ev => {
            if (ev.key === 'Escape' && state.ctxDrawerOpen) {
                ev.preventDefault();
                closeCtxDrawer();
                document.getElementById('composer-ctx-pill')?.focus();
            }
        });

        renderAttachedChips();
        hydrateBackendMetadata();
    }

    function setRoutingMode(modeId) {
        const found = ROUTING_MODES.find(m => m.id === modeId) || ROUTING_MODES[0];
        state.routingMode = found.id;
        const label = document.querySelector('#composer-mode-pill [data-role="mode-label"]');
        if (label) label.textContent = found.label;
        global.__composerRoutingMode = found.id;
    }

    function renderAttachedChips() {
        const bar = document.getElementById('composer-attached-chips');
        const countEl = document.querySelector('#composer-ctx-pill [data-role="ctx-count"]');
        const enabledSources = state.ctxSources.filter(s => s.enabled).length;
        const ctxCount = enabledSources + state.attached.filter(x => x.kind === 'context').length;
        if (countEl) {
            countEl.textContent = state.locale === 'en'
                ? (ctxCount + ' Knowledge/Profile')
                : (ctxCount + ' 项知识/画像');
        }
        if (!bar) return;
        bar.innerHTML = state.attached.map((item, idx) =>
            '<span class="composer-chip' + (item.kind !== 'context' ? ' is-skill' : '') + '" data-attached-id="' + escapeHtml(item.id) + '">' +
            escapeHtml(item.label) +
            '<button type="button" class="composer-chip-remove" data-remove-idx="' + idx + '" aria-label="移除 ' + escapeHtml(item.label) + '">×</button></span>'
        ).join('');
        bar.querySelectorAll('.composer-chip-remove').forEach(btn => {
            btn.addEventListener('click', () => {
                state.attached.splice(Number(btn.dataset.removeIdx), 1);
                renderAttachedChips();
            });
        });
    }

    function renderCtxDrawer() {
        const drawer = document.getElementById('composer-ctx-drawer');
        if (!drawer) return;
        const isEn = state.locale === 'en';
        const kbItems = state.ctxSources.filter(s => s.group === 'knowledge');
        const profItems = state.ctxSources.filter(s => s.group === 'profile');
        const rowHtml = it =>
            '<label class="ctx-toggle-row">' +
            '<span>' + escapeHtml(isEn ? it.label_en : it.label_zh) + '</span>' +
            '<input type="checkbox" data-ctx-src="' + escapeHtml(it.id) + '"' + (it.enabled ? ' checked' : '') + ' /></label>';
        drawer.innerHTML =
            '<div class="ctx-drawer-head"><span>' + (isEn ? 'Mounted Knowledge & Profile' : '本轮挂载的知识与画像') + '</span></div>' +
            '<div class="at-group-title">' + (isEn ? 'Knowledge' : '知识') + '</div>' +
            kbItems.map(rowHtml).join('') +
            '<div class="at-group-title">' + (isEn ? 'Profile' : '画像') + '</div>' +
            profItems.map(rowHtml).join('') +
            '<div class="ctx-drawer-footer">' +
            '<button type="button" class="ctx-drawer-btn" data-action="ctx-disable-all">' + (isEn ? 'Turn Off All' : '全部关闭') + '</button>' +
            '<button type="button" class="ctx-drawer-btn is-primary" data-action="ctx-done">' + (isEn ? 'Done' : '完成') + '</button>' +
            '</div>';
        drawer.querySelectorAll('input[data-ctx-src]').forEach(box => {
            box.addEventListener('change', () => {
                const item = state.ctxSources.find(s => s.id === box.dataset.ctxSrc);
                if (item) item.enabled = box.checked;
                renderAttachedChips();
            });
        });
        drawer.querySelector('[data-action="ctx-disable-all"]')?.addEventListener('click', ev => {
            ev.stopPropagation();
            state.ctxSources.forEach(s => { s.enabled = false; });
            renderCtxDrawer();
            renderAttachedChips();
        });
        drawer.querySelector('[data-action="ctx-done"]')?.addEventListener('click', ev => {
            ev.stopPropagation();
            closeCtxDrawer();
        });
    }

    function openCtxDrawer() {
        closeSlashMenu();
        closeAtMenu();
        state.ctxDrawerOpen = true;
        const drawer = document.getElementById('composer-ctx-drawer');
        if (drawer) {
            drawer.hidden = false;
            renderCtxDrawer();
            drawer.querySelector('input[type="checkbox"]')?.focus();
        }
    }
    function closeCtxDrawer() {
        state.ctxDrawerOpen = false;
        const drawer = document.getElementById('composer-ctx-drawer');
        if (drawer) drawer.hidden = true;
    }
    function toggleCtxDrawer() {
        if (state.ctxDrawerOpen) closeCtxDrawer();
        else openCtxDrawer();
    }

    function renderStructuredTrace(container, traceData) {
        if (!container || !traceData || !Array.isArray(traceData.steps)) return;
        const isEn = state.locale === 'en';
        const hSum = traceData.harness_summary || { passed: 0, total: 0 };
        const lSum = traceData.loop_summary || { attempts: 1, max_loops: 2, repaired: false };
        const allOk = hSum.passed === hSum.total;
        const wrap = document.createElement('div');
        wrap.className = 'ga-trace-v2';
        wrap.dataset.packId = traceData.pack_id || '';
        const stepsHtml = traceData.steps.map(st => {
            const skillBtns = (st.skills || []).map(sk =>
                '<button type="button" class="ga-tv2-skill-btn" data-open-skill="' + escapeHtml(sk.slug) + '">' +
                escapeHtml(sk.label) + ' <span style="opacity:.75;">' + escapeHtml(sk.slug) + '</span></button>'
            ).join('');
            const checksHtml = (st.harness_checks || []).map(c =>
                '<span class="ga-tv2-pill ' + (c.passed ? 'is-harness-ok' : 'is-harness-fail') + '">' +
                (c.passed ? '✓ ' : '✕ ') + escapeHtml(c.name) + '</span>'
            ).join('');
            const loopHtml = st.loop
                ? '<span class="ga-tv2-pill is-loop">Loop ' + escapeHtml(st.loop.attempts) + '/' + escapeHtml(st.loop.max_loops) + ' · ' + escapeHtml(st.loop.note || st.loop.status) + '</span>'
                : '';
            const rsiHtml = st.rsi
                ? '<span class="ga-tv2-pill is-rsi">RSI · ' + escapeHtml(st.rsi.summary || '已记录') + '</span>'
                : '';
            return '<div class="ga-tv2-step" data-step="' + escapeHtml(st.step) + '">' +
                '<div class="ga-tv2-step-top"><strong>Step ' + escapeHtml(st.step) + ' · ' + escapeHtml(st.step_name) + '</strong>' +
                '<div class="ga-trace-v2-badges">' + skillBtns + '</div></div>' +
                '<div class="ga-trace-v2-badges">' + checksHtml + loopHtml + rsiHtml + '</div></div>';
        }).join('');
        wrap.innerHTML =
            '<button type="button" class="ga-trace-v2-head" aria-expanded="true">' +
            '<span>🧩 ' + escapeHtml(traceData.pack_name || traceData.pack_id) + ' · ' + traceData.steps.length + (isEn ? ' Steps' : ' 阶段') + '</span>' +
            '<span class="ga-trace-v2-badges">' +
            '<span class="ga-tv2-pill ' + (allOk ? 'is-harness-ok' : 'is-harness-fail') + '">Harness ' + hSum.passed + '/' + hSum.total + '</span>' +
            '<span class="ga-tv2-pill is-loop">Loop ' + lSum.attempts + '/' + lSum.max_loops + '</span>' +
            '<span class="ga-tv2-pill is-rsi">RSI</span></span></button>' +
            '<div class="ga-trace-v2-body">' + stepsHtml + '</div>';
        const headBtn = wrap.querySelector('.ga-trace-v2-head');
        const bodyEl = wrap.querySelector('.ga-trace-v2-body');
        headBtn.addEventListener('click', () => {
            const next = headBtn.getAttribute('aria-expanded') !== 'true';
            headBtn.setAttribute('aria-expanded', String(next));
            bodyEl.hidden = !next;
        });
        wrap.querySelectorAll('[data-open-skill]').forEach(btn => {
            btn.addEventListener('click', () => {
                const slug = btn.dataset.openSkill;
                document.querySelector('.tab[data-tab="skills"]')?.click();
                setTimeout(() => {
                    const card = document.querySelector('#skill-grid .skill-card[data-name="' + slug + '"] button[data-action="detail"]');
                    if (card) card.click();
                }, 150);
            });
        });
        container.prepend(wrap);
    }

    function applyComposerLocale(loc) {
        state.locale = loc === 'en' ? 'en' : 'zh';
        const isEn = state.locale === 'en';
        const textarea = document.getElementById('message-input');
        if (textarea) {
            textarea.placeholder = isEn
                ? 'Type @ to cite profile, history, or policy KB; type / for skills or workflow packs'
                : '输入 @ 引用画像、历史对话、政策/知识等上下文；输入 / 触发技能或编排包';
        }
        const modeLabel = document.querySelector('#composer-mode-pill [data-role="mode-label"]');
        if (modeLabel && state.routingMode === 'smart') {
            modeLabel.textContent = isEn ? 'Smart Routing' : '智能路由';
        }
        const welcomeH2 = document.querySelector('#welcome h2');
        const welcomeP = document.querySelector('#welcome > p');
        if (welcomeH2) welcomeH2.textContent = isEn ? 'What would you like to improve today?' : '今天，想先改善哪一件事？';
        if (welcomeP) welcomeP.textContent = isEn ? 'Low-carbon travel, home energy savings, and policy guidance with live streaming.' : '低碳出行规划、家庭节能改造与政策解读，实时取证并流式作答。';
        renderAttachedChips();
        if (state.ctxDrawerOpen) renderCtxDrawer();
    }

    function attachChip(item) {
        if (state.attached.some(x => x.id === item.id)) return;
        state.attached.push(item);
        renderAttachedChips();
    }

    function updateContextUsage(data) {
        if (!data || typeof data !== 'object') return;
        const maxT = Number(data.max_tokens) || state.ctxUsage.max_tokens || 32768;
        const usedT = Number(data.used_tokens) || state.ctxUsage.used_tokens || 1200;
        const pct = Math.min(100, Math.max(1, Number(data.percent) || Math.round((usedT / maxT) * 100)));
        const usedK = data.used_k != null ? data.used_k : (usedT / 1000).toFixed(1);
        const maxK = data.max_k != null ? data.max_k : (maxT / 1000).toFixed(1);
        state.ctxUsage = { used_tokens: usedT, max_tokens: maxT, percent: pct, used_k: usedK, max_k: maxK };

        const fill = document.getElementById('composer-ctx-ring-fill');
        const tip = document.getElementById('composer-ctx-tooltip');
        if (fill) {
            const offset = CIRCUMFERENCE * (1 - pct / 100);
            fill.setAttribute('stroke-dashoffset', offset.toFixed(2));
            fill.classList.toggle('is-warn', pct >= 65 && pct < 85);
            fill.classList.toggle('is-high', pct >= 85);
        }
        if (tip) {
            tip.textContent = '截止当前会话消息，上下文已使用 ' + pct + '% (' + usedK + 'k / ' + maxK + 'k)';
        }
    }

    function buildSlashCatalog() {
        const skills = state.catalogSkills.length ? state.catalogSkills : [
            { id: 'skill:low_carbon_travel', name: '低碳出行规划', slug: 'low_carbon_travel', badge: '内置', cat: '内置技能', kind: 'skill' },
            { id: 'skill:energy_planning', name: '家庭节能规划', slug: 'energy_planning', badge: '内置', cat: '内置技能', kind: 'skill' },
            { id: 'skill:policy_query', name: '双碳政策检索', slug: 'policy_query', badge: '内置', cat: '内置技能', kind: 'skill' },
            { id: 'skill:low-carbon-travel', name: '低碳出行扩展包', slug: 'low-carbon-travel', badge: '扩展', cat: '市场已安装', kind: 'skill' }
        ];
        const packs = state.catalogPacks.length ? state.catalogPacks : [
            { id: 'pack:low-carbon-travel-pack', name: '绿色低碳出行全能包', slug: 'low-carbon-travel-pack', badge: '编排包', cat: '编排技能包', kind: 'pack' },
            { id: 'pack:household-energy-pack', name: '个性化家庭节能全能包', slug: 'household-energy-pack', badge: '编排包', cat: '编排技能包', kind: 'pack' }
        ];
        const modes = ROUTING_MODES.map(m => ({
            id: 'mode:' + m.id, name: m.label, slug: m.desc, badge: '模式', cat: '路由模式', kind: 'mode', modeId: m.id
        }));
        return { skills, packs, commands: COMMAND_ITEMS, modes };
    }

    function currentSlashItems() {
        const cat = buildSlashCatalog();
        const list = cat[state.slashTab] || [];
        if (state.slashCat === 'all') return list;
        return list.filter(x => x.cat === state.slashCat);
    }

    function renderSlashPanel() {
        const panel = document.getElementById('composer-slash-panel');
        if (!panel) return;
        const catalog = buildSlashCatalog();
        const fullList = catalog[state.slashTab] || [];
        const cats = {};
        fullList.forEach(item => { cats[item.cat] = (cats[item.cat] || 0) + 1; });
        const items = currentSlashItems();
        if (state.slashIdx >= items.length) state.slashIdx = 0;

        panel.innerHTML =
            '<div class="slash-tabs" role="tablist">' +
            [['skills', '技能'], ['packs', '编排包'], ['commands', '指令'], ['modes', '模式']].map(([id, label]) =>
                '<button type="button" class="slash-tab' + (state.slashTab === id ? ' active' : '') + '" role="tab" data-slash-tab="' + id + '" aria-selected="' + String(state.slashTab === id) + '">' + label + '</button>'
            ).join('') +
            '</div>' +
            '<div class="slash-body">' +
            '<div class="slash-sidebar">' +
            '<button type="button" class="slash-cat-btn' + (state.slashCat === 'all' ? ' active' : '') + '" data-slash-cat="all"><span>全部</span><span class="slash-cat-count">' + fullList.length + '</span></button>' +
            Object.keys(cats).map(c =>
                '<button type="button" class="slash-cat-btn' + (state.slashCat === c ? ' active' : '') + '" data-slash-cat="' + escapeHtml(c) + '"><span>' + escapeHtml(c) + '</span><span class="slash-cat-count">' + cats[c] + '</span></button>'
            ).join('') +
            '</div>' +
            '<div class="slash-items" role="listbox">' +
            items.map((item, idx) => {
                const badgeCls = item.badge === '扩展' ? 'is-ext' : (item.badge === '编排包' ? 'is-pack' : '');
                return '<button type="button" class="slash-item' + (idx === state.slashIdx ? ' is-selected' : '') + '" role="option" aria-selected="' + String(idx === state.slashIdx) + '" data-slash-idx="' + idx + '">' +
                    '<div class="slash-item-main"><div class="slash-item-title">' + escapeHtml(item.name) + '</div>' +
                    '<div class="slash-item-slug">' + escapeHtml(item.slug) + '</div></div>' +
                    '<span class="slash-badge ' + badgeCls + '">' + escapeHtml(item.badge) + '</span></button>';
            }).join('') +
            '</div></div>' +
            '<div class="slash-footer"><span>Tab 切类型 · ↑↓ 选项目 · Enter 确认 · Esc 关闭</span>' +
            '<button type="button" class="slash-manage-link" data-action="manage-skills">管理已安装技能 →</button></div>';

        panel.querySelectorAll('[data-slash-tab]').forEach(btn => {
            btn.addEventListener('click', () => {
                state.slashTab = btn.dataset.slashTab;
                state.slashCat = 'all';
                state.slashIdx = 0;
                renderSlashPanel();
            });
        });
        panel.querySelectorAll('[data-slash-cat]').forEach(btn => {
            btn.addEventListener('click', () => {
                state.slashCat = btn.dataset.slashCat;
                state.slashIdx = 0;
                renderSlashPanel();
            });
        });
        panel.querySelectorAll('[data-slash-idx]').forEach(btn => {
            btn.addEventListener('click', () => {
                const item = items[Number(btn.dataset.slashIdx)];
                if (item) selectSlashItem(item);
            });
        });
        const manageBtn = panel.querySelector('[data-action="manage-skills"]');
        if (manageBtn) {
            manageBtn.addEventListener('click', () => {
                closeSlashMenu();
                document.querySelector('.tab[data-tab="skills"]')?.click();
            });
        }
    }

    function selectSlashItem(item) {
        const input = document.getElementById('message-input');
        if (input && input.value === '/') input.value = '';
        if (item.kind === 'mode') {
            setRoutingMode(item.modeId);
        } else if (typeof item.action === 'function') {
            item.action();
        } else {
            attachChip({ id: item.id, label: '/' + item.name, kind: item.kind || 'skill' });
        }
        closeSlashMenu();
        input?.focus();
    }

    function openSlashMenu() {
        closeAtMenu();
        state.slashOpen = true;
        const panel = document.getElementById('composer-slash-panel');
        if (panel) {
            panel.hidden = false;
            renderSlashPanel();
        }
    }
    function closeSlashMenu() {
        state.slashOpen = false;
        const panel = document.getElementById('composer-slash-panel');
        if (panel) panel.hidden = true;
    }
    function toggleSlashMenu() {
        if (state.slashOpen) closeSlashMenu();
        else openSlashMenu();
    }

    function renderAtMenu() {
        const menu = document.getElementById('composer-at-menu');
        if (!menu) return;
        menu.innerHTML = AT_CONTEXT_GROUPS.map(g =>
            '<div class="at-group-title">' + escapeHtml(g.group) + '</div>' +
            g.items.map(it =>
                '<button type="button" class="at-item-btn" data-at-id="' + escapeHtml(it.id) + '" data-at-label="' + escapeHtml(it.label) + '">' +
                '<span><strong>' + escapeHtml(it.label) + '</strong></span><span style="font-size:11px;color:#64748b;">' + escapeHtml(it.desc) + '</span></button>'
            ).join('')
        ).join('');
        menu.querySelectorAll('.at-item-btn').forEach(btn => {
            btn.addEventListener('click', () => {
                const input = document.getElementById('message-input');
                if (input && input.value.endsWith('@')) input.value = input.value.slice(0, -1);
                attachChip({ id: btn.dataset.atId, label: btn.dataset.atLabel, kind: 'context' });
                closeAtMenu();
                input?.focus();
            });
        });
    }
    function openAtMenu() {
        closeSlashMenu();
        state.atOpen = true;
        const menu = document.getElementById('composer-at-menu');
        if (menu) {
            menu.hidden = false;
            renderAtMenu();
        }
    }
    function closeAtMenu() {
        state.atOpen = false;
        const menu = document.getElementById('composer-at-menu');
        if (menu) menu.hidden = true;
    }
    function toggleAtMenu() {
        if (state.atOpen) closeAtMenu();
        else openAtMenu();
    }

    async function hydrateBackendMetadata() {
        try {
            const res = await fetch('/api/models', { headers: authHeaders(), cache: 'no-store' });
            if (res.ok) {
                const data = await res.json();
                const current = data.current || data.default_model || (Array.isArray(data.models) && data.models[0] && (data.models[0].name || data.models[0].id));
                if (current) {
                    state.modelName = String(current);
                    const el = document.querySelector('#composer-model-pill [data-role="model-name"]');
                    if (el) el.textContent = state.modelName;
                }
            }
        } catch (_) {}
        try {
            const res = await fetch('/api/skills', { headers: authHeaders(), cache: 'no-store' });
            if (res.ok) {
                const data = await res.json();
                if (Array.isArray(data.skills)) {
                    state.catalogSkills = data.skills.map(s => ({
                        id: 'skill:' + s.name,
                        name: s.name_cn || s.name,
                        slug: s.name,
                        badge: s.scope === 'builtin' ? '内置' : (s.scope === 'system' ? '只读' : '扩展'),
                        cat: s.scope === 'builtin' ? '内置技能' : (s.scope === 'installed' ? '市场已安装' : '可用技能'),
                        kind: 'skill'
                    }));
                }
                if (Array.isArray(data.packs)) {
                    state.catalogPacks = data.packs.map(p => ({
                        id: 'pack:' + p.pack_id,
                        name: p.name_cn || p.pack_id,
                        slug: p.pack_id,
                        badge: '编排包',
                        cat: '编排技能包',
                        kind: 'pack'
                    }));
                }
            }
        } catch (_) {}
    }

    /* ---------------- Streaming Visibility Hooks ---------------- */

    function bindStreamingEvents() {
        global.addEventListener('ga:context_usage', ev => {
            if (ev && ev.detail) updateContextUsage(ev.detail);
        });
        global.addEventListener('ga:locale_changed', ev => {
            if (ev && ev.detail && ev.detail.locale) applyComposerLocale(ev.detail.locale);
        });
        global.addEventListener('ga:stream_stage', ev => {
            const detail = (ev && ev.detail) || {};
            const liveBar = document.querySelector('.message.assistant:last-of-type .ga-live-stage-bar');
            if (liveBar && (detail.label || detail.phase)) {
                const textEl = liveBar.querySelector('[data-role="stage-text"]');
                if (textEl) textEl.textContent = detail.label || detail.phase;
            }
        });
    }

    function init() {
        renderWelcomeCards();
        upgradeComposer();
        bindStreamingEvents();
        if (state.locale === 'en') applyComposerLocale('en');
    }

    global.ChatComposerV2 = {
        init,
        updateContextUsage,
        openSlashMenu,
        closeSlashMenu,
        openAtMenu,
        closeAtMenu,
        openCtxDrawer,
        closeCtxDrawer,
        renderStructuredTrace,
        applyComposerLocale,
        setRoutingMode,
        getPayloadExtras: () => ({
            routing_mode: state.routingMode,
            context_sources: state.ctxSources.filter(s => s.enabled).map(s => s.id),
            attached_refs: state.attached.slice()
        })
    };

    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', init);
    } else {
        init();
    }
})(window);
