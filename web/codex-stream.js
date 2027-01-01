/*
 * codex-stream.js —— Codex 级自然流式渲染、智能吸底滚动与消息增强引擎
 *
 * 原则:
 *   1. 只平滑释放服务端真实返回的增量文本,绝不伪造内容或状态。
 *   2. 保留 .stream-text / .stream-caret / .turn-live-status / .trace-panel.live 等既有 DOM 契约。
 *   3. 流式期间做安全增量 Markdown 渲染(闭合未收尾围栏/加粗/行内代码),避免结束瞬间剧烈闪跳。
 *   4. 用户主动向上滚动时立即交还滚动权并呈现"回到最新"浮动按钮,绝不 60fps 劫持滚轮。
 */
(function (global) {
    'use strict';

    const REDUCED_MOTION_QUERY = '(prefers-reduced-motion: reduce)';

    function prefersReducedMotion() {
        try {
            return !!(global.matchMedia && global.matchMedia(REDUCED_MOTION_QUERY).matches);
        } catch (_) {
            return false;
        }
    }

    /* ---------------- 流式安全 Markdown 预处理 ---------------- */

    function healStreamingMarkdown(raw) {
        if (!raw) return '';
        let text = String(raw).replace(/\r\n?/g, '\n');

        // 1) 未闭合的代码围栏自动临时补全,避免整块渲染成裸反引号
        const fenceMatches = text.match(/```/g);
        const insideFence = !!(fenceMatches && fenceMatches.length % 2 === 1);
        if (insideFence) {
            return text + '\n```';
        }

        // 2) 仅处理末尾一行尚未收尾的行内语法,避免闪烁
        const lastNewline = text.lastIndexOf('\n');
        const head = lastNewline >= 0 ? text.slice(0, lastNewline + 1) : '';
        let tail = lastNewline >= 0 ? text.slice(lastNewline + 1) : text;

        // 末尾孤立的未完成标题前缀("#", "##")或半截加粗("**")暂缓外露
        if (/^#{1,6}$/.test(tail.trim())) {
            tail = '';
        } else {
            // 未闭合的行内反引号
            const ticks = (tail.match(/`/g) || []).length;
            if (ticks % 2 === 1) {
                if (tail.endsWith('`')) tail = tail.slice(0, -1);
                else tail += '`';
            }
            // 未闭合的粗体 **...
            const boldTokens = (tail.match(/\*\*/g) || []).length;
            if (boldTokens % 2 === 1) {
                if (tail.endsWith('**')) tail = tail.slice(0, -2);
                else tail += '**';
            } else if (tail.endsWith('*') && !tail.endsWith('**')) {
                tail = tail.slice(0, -1);
            }
        }
        return head + tail;
    }

    function formatStreamingMarkdown(raw, baseFormatter) {
        if (!raw) return '';
        const healed = healStreamingMarkdown(raw);
        if (typeof baseFormatter === 'function') {
            try {
                return baseFormatter(healed);
            } catch (_) {
                /* 兜底纯文本 */
            }
        }
        const div = document.createElement('div');
        div.textContent = raw;
        return '<p>' + div.innerHTML.replace(/\n/g, '<br>') + '</p>';
    }

    /* ---------------- 智能吸底防劫持滚动器 ---------------- */

    const SmartAutoScroll = (function () {
        let boundBox = null;
        let button = null;
        let detached = false;
        let scrollingToBottom = false;
        let initialized = false;
        let lastScrollTop = 0;

        function getBox() {
            return document.getElementById('chat-container');
        }

        function distanceFromBottom(box) {
            if (!box) return 0;
            return Math.max(0, box.scrollHeight - box.scrollTop - box.clientHeight);
        }

        function ensureButton() {
            if (button && document.body.contains(button)) return button;
            const chatTab = document.getElementById('chat-tab');
            const inputArea = chatTab ? chatTab.querySelector('.input-area') : null;
            if (!chatTab) return null;
            button = document.createElement('button');
            button.type = 'button';
            button.id = 'codex-scroll-bottom';
            button.className = 'codex-scroll-bottom';
            button.hidden = true;
            button.setAttribute('aria-label', '回到底部查看最新内容');
            button.innerHTML = '<span class="codex-scroll-arrow" aria-hidden="true">↓</span><span>回到最新</span>';
            button.addEventListener('click', function () {
                detached = false;
                scrollingToBottom = true;
                updateButtonVisibility();
                scrollToBottom(true, true);
            });
            if (inputArea) chatTab.insertBefore(button, inputArea);
            else chatTab.appendChild(button);
            return button;
        }

        function updateButtonVisibility() {
            const box = getBox();
            const btn = ensureButton();
            if (!btn || !box) return;
            const canScroll = box.scrollHeight > box.clientHeight + 80;
            const dist = distanceFromBottom(box);
            btn.hidden = !(canScroll && detached && dist > 64);
        }

        function onUserScroll() {
            const box = getBox();
            if (!box) return;
            const top = box.scrollTop;
            const dist = distanceFromBottom(box);
            const movedUp = top < lastScrollTop - 8;
            lastScrollTop = top;
            if (dist <= 36) {
                detached = false;
                scrollingToBottom = false;
                updateButtonVisibility();
                return;
            }
            if (movedUp && dist > 48) {
                scrollingToBottom = false;
                detached = true;
                updateButtonVisibility();
                return;
            }
            if (scrollingToBottom) return;
            updateButtonVisibility();
        }

        function bind() {
            const box = getBox();
            if (!box || (initialized && boundBox === box)) return;
            boundBox = box;
            initialized = true;
            lastScrollTop = box.scrollTop;
            box.addEventListener('scroll', onUserScroll, { passive: true });
            box.addEventListener('wheel', function (ev) {
                if (ev.deltaY < 0 && distanceFromBottom(box) > 24) {
                    scrollingToBottom = false;
                    detached = true;
                    updateButtonVisibility();
                }
            }, { passive: true });
            box.addEventListener('touchmove', function () {
                if (distanceFromBottom(box) > 48) {
                    scrollingToBottom = false;
                    detached = true;
                    updateButtonVisibility();
                }
            }, { passive: true });
            ensureButton();
        }

        function scrollToBottom(force, smooth) {
            bind();
            const box = getBox();
            if (!box) return;
            if (!force && detached) {
                updateButtonVisibility();
                return;
            }
            if (smooth && !prefersReducedMotion() && typeof box.scrollTo === 'function') {
                scrollingToBottom = true;
                lastScrollTop = box.scrollTop;
                box.scrollTo({ top: box.scrollHeight, behavior: 'smooth' });
            } else {
                scrollingToBottom = false;
                box.scrollTop = box.scrollHeight;
                lastScrollTop = box.scrollTop;
            }
            updateButtonVisibility();
        }

        function resetForNewTurn() {
            detached = false;
            updateButtonVisibility();
            scrollToBottom(true, false);
        }

        return {
            bind: bind,
            scrollToBottom: scrollToBottom,
            maybeScroll: function () { scrollToBottom(false, false); },
            resetForNewTurn: resetForNewTurn,
            isDetached: function () { return detached; },
            setDetached: function (v) { detached = !!v; updateButtonVisibility(); }
        };
    })();

    /* ---------------- 60fps 平滑流式渲染器 ---------------- */

    function attachCaretToTail(streamTextEl, caretEl) {
        if (!streamTextEl || !caretEl) return;
        // 将呼吸光标自然附着在最后一个可读块级元素末尾,避免另起一行跳动
        let host = streamTextEl;
        const blocks = streamTextEl.querySelectorAll('p, li, h3, blockquote, td');
        if (blocks.length > 0) {
            const lastBlock = blocks[blocks.length - 1];
            if (!lastBlock.closest('pre')) {
                host = lastBlock;
            }
        }
        if (caretEl.parentNode !== host) {
            host.appendChild(caretEl);
        } else if (host.lastChild !== caretEl) {
            host.appendChild(caretEl);
        }
    }

    function createRenderer(options) {
        const opts = options || {};
        const bubble = opts.bubble;
        const baseFormatter = opts.formatContent || global.formatContent;
        const streamTextEl = bubble ? bubble.querySelector('.stream-text') : null;
        const caretEl = bubble ? bubble.querySelector('.stream-caret') : null;
        const statusEl = bubble ? bubble.querySelector('.turn-live-status') : null;

        let rawText = opts.seed || '';
        let revealedLen = rawText.length;
        let rafId = 0;
        let timerId = 0;
        let lastRenderAt = 0;
        let finished = false;
        let currentLabel = statusEl ? (statusEl.textContent || '连接中…') : '连接中…';
        const stagesSeen = [];
        const startedAt = performance.now();

        // 升级状态条为 Codex 微光 + 实时耗时结构
        function renderStatusDom() {
            if (!statusEl) return;
            let dot = statusEl.querySelector('.turn-live-dot');
            let labelNode = statusEl.querySelector('.turn-live-label');
            let elapsedNode = statusEl.querySelector('.turn-live-elapsed');
            if (!dot || !labelNode || !elapsedNode) {
                statusEl.textContent = '';
                dot = document.createElement('span');
                dot.className = 'turn-live-dot';
                dot.setAttribute('aria-hidden', 'true');
                labelNode = document.createElement('span');
                labelNode.className = 'turn-live-label';
                elapsedNode = document.createElement('span');
                elapsedNode.className = 'turn-live-elapsed';
                statusEl.appendChild(dot);
                statusEl.appendChild(labelNode);
                statusEl.appendChild(elapsedNode);
            }
            labelNode.textContent = currentLabel;
            const sec = (performance.now() - startedAt) / 1000;
            elapsedNode.textContent = sec >= 0.3 ? sec.toFixed(1) + 's' : '';
            statusEl.setAttribute('data-active', finished ? 'false' : 'true');
        }

        renderStatusDom();
        if (statusEl && !finished) {
            timerId = global.setInterval(function () {
                if (finished) { global.clearInterval(timerId); timerId = 0; return; }
                renderStatusDom();
            }, 200);
        }

        function computeStep(backlog) {
            if (prefersReducedMotion()) return backlog;
            if (backlog <= 3) return backlog;
            if (backlog <= 14) return Math.max(2, Math.ceil(backlog / 5));
            if (backlog <= 48) return Math.ceil(backlog / 6);
            if (backlog <= 120) return Math.ceil(backlog / 4);
            return Math.ceil(backlog / 2.5);
        }

        function paint(forceHtml) {
            if (!streamTextEl) return;
            const visible = rawText.slice(0, revealedLen);
            if (!visible) return;
            const skel = bubble ? bubble.querySelector('.ga-stream-skeleton') : null;
            if (skel) skel.remove();
            const now = performance.now();
            const atEnd = revealedLen >= rawText.length;
            const boundary = /[\n。！？!?：:.]$/.test(visible);
            if (forceHtml || atEnd || boundary || (now - lastRenderAt) >= 48) {
                streamTextEl.innerHTML = formatStreamingMarkdown(visible, baseFormatter);
                streamTextEl.classList.add('stream-markdown');
                lastRenderAt = now;
                if (caretEl && !finished) {
                    attachCaretToTail(streamTextEl, caretEl);
                }
                SmartAutoScroll.maybeScroll();
            }
        }

        function tick() {
            rafId = 0;
            if (finished) return;
            if (revealedLen < rawText.length) {
                revealedLen = rawText.length;
                paint(true);
            }
        }

        if (rawText) {
            paint(true);
        }

        return {
            push: function (piece) {
                if (finished || !piece) return;
                rawText += String(piece);
                if (prefersReducedMotion()) {
                    revealedLen = rawText.length;
                    paint(true);
                    return;
                }
                if (!rafId) {
                    rafId = global.requestAnimationFrame(tick);
                }
            },
            setStatus: function (label) {
                if (!label) return;
                const text = String(label);
                currentLabel = text;
                if (stagesSeen[stagesSeen.length - 1] !== text) stagesSeen.push(text);
                renderStatusDom();
            },
            finish: function (finishOpts) {
                if (finished) return;
                finished = true;
                if (rafId) { global.cancelAnimationFrame(rafId); rafId = 0; }
                if (timerId) { global.clearInterval(timerId); timerId = 0; }
                revealedLen = rawText.length;
                if (rawText) paint(true);
                if (caretEl && caretEl.parentNode) caretEl.remove();
                if (statusEl) {
                    statusEl.setAttribute('data-active', 'false');
                    const sec = ((performance.now() - startedAt) / 1000).toFixed(1);
                    const summaryLabel = (finishOpts && finishOpts.cancelled)
                        ? ('已停止生成 · 用时 ' + sec + 's')
                        : ('已完成' + (stagesSeen.length ? ' · ' + stagesSeen.slice(-2).join(' → ') : '') + ' · 用时 ' + sec + 's');
                    const labelNode = statusEl.querySelector('.turn-live-label');
                    if (labelNode) labelNode.textContent = summaryLabel;
                }
                if (finishOpts && finishOpts.cancelled && bubble && !bubble.querySelector('.ga-stopped-badge')) {
                    const badge = document.createElement('div');
                    badge.className = 'ga-stopped-badge';
                    badge.textContent = '已停止生成';
                    bubble.appendChild(badge);
                }
            },
            destroy: function () {
                finished = true;
                if (rafId) { global.cancelAnimationFrame(rafId); rafId = 0; }
                if (timerId) { global.clearInterval(timerId); timerId = 0; }
            },
            hasText: function () {
                return rawText.length > 0;
            },
            getText: function () {
                return rawText;
            }
        };
    }

    /* ---------------- 代码块一键复制 & 执行意图卡 ---------------- */

    function copyTextSafely(text) {
        if (global.navigator && global.navigator.clipboard && global.navigator.clipboard.writeText) {
            return global.navigator.clipboard.writeText(text).catch(function () {
                return fallbackCopy(text);
            });
        }
        return Promise.resolve(fallbackCopy(text));
    }

    function fallbackCopy(text) {
        try {
            const ta = document.createElement('textarea');
            ta.value = text;
            ta.style.position = 'fixed';
            ta.style.opacity = '0';
            document.body.appendChild(ta);
            ta.select();
            document.execCommand('copy');
            ta.remove();
        } catch (_) {}
    }

    function enhanceCodeBlocks(rootEl) {
        if (!rootEl) return;
        const pres = rootEl.querySelectorAll('pre');
        pres.forEach(function (pre) {
            if (pre.closest('.codex-code-block')) return;
            const codeEl = pre.querySelector('code');
            if (!codeEl) return;
            const wrapper = document.createElement('div');
            wrapper.className = 'codex-code-block';

            const bar = document.createElement('div');
            bar.className = 'codex-code-bar';

            const langSpan = document.createElement('span');
            langSpan.className = 'codex-code-lang';
            const cls = (codeEl.className || '').match(/language-([A-Za-z0-9_+-]+)/);
            langSpan.textContent = cls ? cls[1] : '代码片段';

            const copyBtn = document.createElement('button');
            copyBtn.type = 'button';
            copyBtn.className = 'codex-code-copy';
            copyBtn.textContent = '复制';
            copyBtn.addEventListener('click', function () {
                copyTextSafely(codeEl.textContent || '').then(function () {
                    copyBtn.textContent = '已复制';
                    copyBtn.classList.add('copied');
                    global.setTimeout(function () {
                        copyBtn.textContent = '复制';
                        copyBtn.classList.remove('copied');
                    }, 1600);
                });
            });

            bar.appendChild(langSpan);
            bar.appendChild(copyBtn);
            pre.parentNode.insertBefore(wrapper, pre);
            wrapper.appendChild(bar);
            wrapper.appendChild(pre);
        });
    }

    function _downloadIcs(title, cue, action, fallback) {
        const now = new Date();
        const pad = n => String(n).padStart(2, '0');
        const fmt = d => d.getUTCFullYear() + pad(d.getUTCMonth() + 1) + pad(d.getUTCDate()) + 'T' + pad(d.getUTCHours()) + pad(d.getUTCMinutes()) + '00Z';
        const start = new Date(now.getTime() + 86400000);
        start.setHours(21, 30, 0, 0);
        const end = new Date(start.getTime() + 900000);
        const esc = s => String(s || '').replace(/\r?\n/g, '\\n').replace(/,/g, '\\,').replace(/;/g, '\\;');
        const lines = [
            'BEGIN:VCALENDAR', 'VERSION:2.0', 'PRODID:-//Green Agent//If-Then Action//ZH',
            'BEGIN:VEVENT', 'UID:green-' + now.getTime() + '@greenagent.top',
            'DTSTAMP:' + fmt(now), 'DTSTART:' + fmt(start), 'DTEND:' + fmt(end),
            'SUMMARY:🌿 ' + esc(title || '低碳微行动'),
            'DESCRIPTION:如果：' + esc(cue) + '\\n就：' + esc(action) + (fallback ? '\\n遇阻退路：' + esc(fallback) : ''),
            'RRULE:FREQ=DAILY;COUNT=7', 'END:VEVENT', 'END:VCALENDAR', ''
        ];
        const blob = new Blob([lines.join('\r\n')], { type: 'text/calendar;charset=utf-8' });
        const url = URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = url; a.download = 'green_if_then_reminder.ics';
        document.body.appendChild(a);
        try { a.click(); } finally { a.remove(); setTimeout(() => URL.revokeObjectURL(url), 10000); }
    }

    function mountBehaviorScaffoldCard(messageEl, personalization) {
        if (!messageEl || !personalization || typeof personalization !== 'object') return;
        const isDomainTurn = Boolean(
            personalization.plan_stage || personalization.travel_stage ||
            personalization.energy_plan || personalization.travel_harness
        );
        /* For Energy & Travel turns, TheoryShowcase v2 (Unified Studio) owns the If-Then + .ics card cleanly. */
        if (isDomainTurn && global.TheoryShowcase && global.TheoryShowcase.version === 'theory-showcase-v2') return;
        const pStage = personalization.plan_stage || personalization.travel_stage || '';
        if (pStage === 'intake' || pStage === 'draft' || pStage === 'choosing') return;
        const scaffold = personalization.behavior_scaffold;
        const rawPlan = scaffold && typeof scaffold === 'object'
            ? (scaffold.if_then_plan || scaffold.implementation_intention)
            : null;
        const plan = rawPlan && typeof rawPlan === 'object' ? {
            cue: rawPlan.cue || rawPlan.if_cue || '',
            action: rawPlan.action || rawPlan.then_action || '',
            fallback: rawPlan.fallback || rawPlan.fallback_action || '',
            anchor: rawPlan.anchor_habit || ''
        } : null;
        if (!plan || (!plan.cue && !plan.action)) return;
        const contentEl = messageEl.querySelector('.message-content');
        if (!contentEl || contentEl.querySelector('.codex-intent-card')) return;

        const card = document.createElement('div');
        card.className = 'codex-intent-card';
        card.setAttribute('role', 'region');
        card.setAttribute('aria-label', '行动执行意图卡');

        const head = document.createElement('div');
        head.className = 'codex-intent-head';
        const badge = document.createElement('span');
        badge.className = 'codex-intent-badge';
        badge.textContent = scaffold.stage ? ('行动脚手架 · ' + scaffold.stage) : '行动执行意图';
        head.appendChild(badge);

        let ladderWhy = null;
        const diff = scaffold.adaptive_difficulty;
        if (diff && diff.band) {
            const bandLabel = { step_down: '温和降幅', steady: '稳态推进', stretch: '进阶挑战' }[diff.band] || diff.band;
            const bandEl = document.createElement('span');
            bandEl.className = 'codex-intent-badge';
            bandEl.style.marginLeft = '6px';
            bandEl.style.opacity = '0.85';
            bandEl.textContent = '能力阶梯 · ' + bandLabel;
            if (diff.reason) {
                bandEl.title = String(diff.reason);
                bandEl.setAttribute('aria-label', '能力阶梯 ' + bandLabel + '：' + String(diff.reason));
            }
            head.appendChild(bandEl);
            const rated = (diff.eligible_successes || 0) + (diff.eligible_failures || 0);
            if (diff.reason && rated > 0) {
                ladderWhy = document.createElement('div');
                ladderWhy.className = 'codex-ladder-why';
                ladderWhy.style.cssText = 'font-size:12px;opacity:.78;margin-top:4px';
                ladderWhy.textContent = String(diff.reason) + (diff.recovery_message ? ' ' + String(diff.recovery_message) : '');
            }
        }

        const icsBtn = document.createElement('button');
        icsBtn.type = 'button';
        icsBtn.className = 'codex-ics-btn';
        icsBtn.style.marginLeft = 'auto';
        icsBtn.textContent = '📅 导出日历提醒 (.ics)';
        icsBtn.addEventListener('click', function () {
            _downloadIcs(scaffold.headline || '低碳执行意图', plan.cue, plan.action, plan.fallback);
            icsBtn.textContent = '✓ 已导出 .ics';
            setTimeout(() => { icsBtn.textContent = '📅 导出日历提醒 (.ics)'; }, 2200);
        });
        head.appendChild(icsBtn);
        card.appendChild(head);
        if (ladderWhy) card.appendChild(ladderWhy);

        const list = document.createElement('dl');
        list.className = 'codex-intent-grid';
        const items = [
            ['触发时机（如果）', plan.cue],
            ['微行动（那么）', plan.action],
            ['弹性替补', plan.fallback]
        ];
        items.forEach(function (pair) {
            if (!pair[1]) return;
            const dt = document.createElement('dt');
            dt.textContent = pair[0];
            const dd = document.createElement('dd');
            dd.textContent = String(pair[1]);
            list.appendChild(dt);
            list.appendChild(dd);
        });
        card.appendChild(list);

        if (personalization.html_report_url && /^\/api\/reports\/by-user\//.test(String(personalization.html_report_url))) {
            const bar = document.createElement('div');
            bar.style.cssText = 'margin-top:8px;display:flex;gap:8px;align-items:center;';
            const link = document.createElement('a');
            link.href = personalization.html_report_url;
            link.target = '_blank';
            link.rel = 'noopener noreferrer';
            link.className = 'codex-ics-btn';
            link.style.textDecoration = 'none';
            link.textContent = '📊 打开完整交互式 HTML 报告 ↗';
            bar.appendChild(link);
            card.appendChild(bar);
        }

        const studioSlot = contentEl.querySelector('.msg-slot-studio');
        const footerSlot = contentEl.querySelector('.msg-slot-footer, .message-feedback');
        if (studioSlot) studioSlot.appendChild(card);
        else if (footerSlot) contentEl.insertBefore(card, footerSlot);
        else contentEl.appendChild(card);
    }

    function enhanceDeliveredMessage(messageEl, personalization) {
        if (!messageEl) return;
        enhanceCodeBlocks(messageEl.querySelector('.answer-body'));
        mountBehaviorScaffoldCard(messageEl, personalization);
    }

    function init() {
        SmartAutoScroll.bind();
        // 自动挂载已有消息的代码块复制
        document.querySelectorAll('#chat-container .message.assistant .answer-body').forEach(enhanceCodeBlocks);
    }

    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', init);
    } else {
        init();
    }

    global.CodexStream = {
        healStreamingMarkdown: healStreamingMarkdown,
        formatStreamingMarkdown: formatStreamingMarkdown,
        createRenderer: createRenderer,
        scroll: SmartAutoScroll,
        enhanceCodeBlocks: enhanceCodeBlocks,
        downloadIcs: _downloadIcs,
        enhanceMessage: enhanceDeliveredMessage
    };
})(window);
