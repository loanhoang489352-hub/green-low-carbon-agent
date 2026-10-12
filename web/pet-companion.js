(function () {
    'use strict';

    const lines = [
        { text: '今天也一起少一点碳 🌱', prompt: '给我一个今天就能完成的低碳小行动' },
        { text: '想看一条适合你的绿色建议吗？', prompt: '根据我的画像推荐一个最适合我的低碳行动' },
        { text: '出门前，我可以帮你比一比路线 🚲', prompt: '帮我规划一次绿色低碳出行' },
        { text: '家里哪里最容易悄悄耗电？', prompt: '帮我检查家庭中最容易忽略的耗电问题' }
    ];

    function init() {
        const root = document.getElementById('eco-companion');
        const stage = document.getElementById('eco-companion-stage');
        const bubble = document.getElementById('eco-companion-bubble');
        const toggle = document.getElementById('eco-companion-toggle');
        const status = document.getElementById('eco-companion-status');
        if (!root || !stage || !bubble || !toggle || !status) return;

        let lineIndex = 0;
        let stateTimer = null;
        const mobileQuery = matchMedia('(max-width: 760px)');
        const compactKey = () => mobileQuery.matches
            ? 'green_pet_compact_mobile'
            : 'green_pet_compact';
        const layoutKey = () => mobileQuery.matches ? 'green_pet_layout_mobile' : 'green_pet_layout';
        let scale = 1;
        let position = null;
        let gesture = null;
        let suppressClickUntil = 0;
        const pointers = new Map();
        const tools = document.createElement('div');
        tools.className = 'eco-companion-tools';
        tools.setAttribute('aria-label', '宠物大小与位置');
        tools.innerHTML = '<button type="button" data-pet-size="smaller" title="缩小宠物" aria-label="缩小宠物">−</button>' +
            '<span class="eco-companion-scale">100%</span>' +
            '<button type="button" data-pet-size="larger" title="放大宠物" aria-label="放大宠物">+</button>' +
            '<button type="button" data-pet-size="reset" title="恢复默认大小与位置" aria-label="恢复默认大小与位置">↺</button>';
        root.appendChild(tools);
        const sizeLabel = tools.querySelector('.eco-companion-scale');
        const resize = document.createElement('button');
        resize.type = 'button';
        resize.className = 'eco-companion-resize';
        resize.title = '拖动调整大小，也可使用方向键';
        resize.setAttribute('aria-label', '拖动调整宠物大小，方向键放大或缩小');
        resize.textContent = '↘';
        root.appendChild(resize);
        stage.title = '拖动移动 · 滚轮缩放 · 手机双指缩放';
        stage.setAttribute('aria-label', '小绿：点击互动，拖动移动，滚轮或双指缩放');

        function maximumScale() {
            return Math.max(.5, Math.min(2, (innerWidth - 24) / root.offsetWidth, (innerHeight - 24) / root.offsetHeight));
        }

        function place(x, y) {
            position = {
                x: Math.max(12, Math.min(x, Math.max(12, innerWidth - root.offsetWidth * scale - 12))),
                y: Math.max(12, Math.min(y, Math.max(12, innerHeight - root.offsetHeight * scale - 12)))
            };
            root.style.left = `${position.x}px`;
            root.style.top = `${position.y}px`;
            root.style.right = 'auto';
            root.style.bottom = 'auto';
        }

        function saveLayout() {
            try { localStorage.setItem(layoutKey(), JSON.stringify({scale, position})); } catch (_) {}
        }

        function setScale(next, anchor) {
            const rect = root.getBoundingClientRect();
            const origin = anchor || {x: rect.left + rect.width / 2, y: rect.top + rect.height / 2};
            const old = scale;
            scale = Math.max(.5, Math.min(maximumScale(), next));
            root.style.setProperty('--pet-scale', scale);
            sizeLabel.textContent = `${Math.round(scale * 100)}%`;
            root.dataset.scale = scale.toFixed(3);
            place(origin.x - (origin.x - rect.left) * scale / old,
                  origin.y - (origin.y - rect.top) * scale / old);
        }

        function restoreLayout() {
            scale = 1;
            position = null;
            root.style.removeProperty('left'); root.style.removeProperty('top');
            root.style.removeProperty('right'); root.style.removeProperty('bottom');
            root.style.setProperty('--pet-scale', '1');
            root.dataset.scale = '1.000';
            sizeLabel.textContent = '100%';
            try {
                const saved = JSON.parse(localStorage.getItem(layoutKey()) || 'null');
                if (!saved || !Number.isFinite(saved.scale)) return;
                setScale(saved.scale);
                if (Number.isFinite(saved.position?.x) && Number.isFinite(saved.position?.y)) place(saved.position.x, saved.position.y);
            } catch (_) {}
        }

        function fit() {
            if (!position) return;
            scale = Math.max(.5, Math.min(scale, maximumScale()));
            root.style.setProperty('--pet-scale', scale);
            root.dataset.scale = scale.toFixed(3);
            sizeLabel.textContent = `${Math.round(scale * 100)}%`;
            place(position.x, position.y);
        }

        function beginGesture(event, kind) {
            if (event.pointerType === 'mouse' && event.button !== 0) return;
            pointers.set(event.pointerId, {x: event.clientX, y: event.clientY});
            event.currentTarget.setPointerCapture(event.pointerId);
            const rect = root.getBoundingClientRect();
            if (pointers.size === 2 && kind === 'move') {
                const [a, b] = [...pointers.values()];
                gesture = {kind: 'pinch', distance: Math.max(1, Math.hypot(b.x-a.x, b.y-a.y)), scale,
                    anchor: {x: (a.x+b.x)/2, y: (a.y+b.y)/2}};
                suppressClickUntil = Date.now() + 700;
            } else if (pointers.size === 1) {
                gesture = {kind, x: event.clientX, y: event.clientY, left: rect.left, top: rect.top,
                    scale, width: root.offsetWidth, moved: false};
            }
            root.style.setProperty('--pet-x', '0deg'); root.style.setProperty('--pet-y', '0deg');
        }

        function moveGesture(event) {
            if (!gesture || !pointers.has(event.pointerId)) return;
            event.preventDefault();
            pointers.set(event.pointerId, {x: event.clientX, y: event.clientY});
            if (gesture.kind === 'pinch' && pointers.size >= 2) {
                const [a, b] = [...pointers.values()];
                setScale(gesture.scale * Math.hypot(b.x-a.x, b.y-a.y) / gesture.distance, gesture.anchor);
            } else if (gesture.kind === 'resize') {
                setScale(gesture.scale + (event.clientX-gesture.x + event.clientY-gesture.y) / (gesture.width * 2),
                    {x: gesture.left, y: gesture.top});
                gesture.moved = true;
            } else if (gesture.kind === 'move') {
                const dx = event.clientX - gesture.x, dy = event.clientY - gesture.y;
                if (Math.hypot(dx, dy) > 5 || gesture.moved) {
                    gesture.moved = true;
                    place(gesture.left + dx, gesture.top + dy);
                }
            }
            if (gesture.kind === 'pinch' || gesture.moved) {
                root.classList.add('is-dragging');
                suppressClickUntil = Date.now() + 700;
            }
        }

        function endGesture(event) {
            if (!pointers.has(event.pointerId)) return;
            const wasMoving = gesture && (gesture.moved || gesture.kind === 'pinch');
            pointers.delete(event.pointerId);
            if (pointers.size === 1 && gesture?.kind === 'pinch') {
                const [remaining] = [...pointers.values()];
                const rect = root.getBoundingClientRect();
                gesture = {kind:'move', x:remaining.x, y:remaining.y, left:rect.left, top:rect.top, moved:true};
            } else if (!pointers.size) {
                gesture = null;
                root.classList.remove('is-dragging');
                if (wasMoving) { suppressClickUntil = Date.now() + 700; saveLayout(); }
            }
        }

        for (const [element, kind] of [[stage, 'move'], [resize, 'resize']]) {
            element.addEventListener('pointerdown', event => beginGesture(event, kind));
            element.addEventListener('pointermove', moveGesture);
            element.addEventListener('pointerup', endGesture);
            element.addEventListener('pointercancel', endGesture);
            element.addEventListener('lostpointercapture', endGesture);
            element.addEventListener('dragstart', event => event.preventDefault());
        }
        root.addEventListener('wheel', event => {
            event.preventDefault();
            setScale(scale * Math.exp(-Math.max(-120, Math.min(120, event.deltaY)) * .002),
                {x:event.clientX, y:event.clientY});
            saveLayout();
        }, {passive:false});
        tools.addEventListener('click', event => {
            const action = event.target.closest('[data-pet-size]')?.dataset.petSize;
            if (!action) return;
            if (action === 'reset') {
                try { localStorage.removeItem(layoutKey()); } catch (_) {}
                restoreLayout();
            } else { setScale(scale + (action === 'larger' ? .1 : -.1)); saveLayout(); }
        });
        resize.addEventListener('keydown', event => {
            if (['ArrowUp','ArrowRight','ArrowDown','ArrowLeft'].includes(event.key)) {
                event.preventDefault();
                setScale(scale + (['ArrowUp','ArrowRight'].includes(event.key) ? .1 : -.1));
                saveLayout();
            }
        });
        window.addEventListener('resize', fit);

        function applyCompact(compact) {
            root.classList.toggle('is-compact', compact);
            toggle.textContent = compact ? '+' : '−';
            toggle.setAttribute('aria-expanded', String(!compact));
            toggle.setAttribute('aria-label', compact ? '展开低碳陪伴宠物' : '收起低碳陪伴宠物');
            try { localStorage.setItem(compactKey(), compact ? '1' : '0'); } catch (_) {}
            requestAnimationFrame(() => { fit(); });
        }

        function showLine(index) {
            lineIndex = (index + lines.length) % lines.length;
            bubble.textContent = lines[lineIndex].text;
            bubble.dataset.prompt = lines[lineIndex].prompt;
        }

        function setState(next, text) {
            clearTimeout(stateTimer);
            root.dataset.state = next;
            const labels = { idle: '在线陪伴', thinking: '正在思考', happy: '发现新叶子' };
            status.textContent = labels[next] || labels.idle;
            if (text) bubble.textContent = text;
            if (next === 'happy') {
                stateTimer = setTimeout(() => setState('idle'), 1700);
            } else if (next === 'idle' && !text) {
                showLine(lineIndex);
            }
            requestAnimationFrame(fit);
        }

        function interact() {
            if (root.classList.contains('is-compact')) {
                applyCompact(false);
                return;
            }
            showLine(lineIndex + 1);
            setState('happy', lines[lineIndex].text);
        }

        toggle.addEventListener('click', () => applyCompact(!root.classList.contains('is-compact')));
        stage.addEventListener('click', event => {
            if (Date.now() < suppressClickUntil && event.detail !== 0) {event.preventDefault(); return;}
            interact();
        });
        stage.addEventListener('keydown', event => {
            if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); interact(); }
        });
        stage.addEventListener('pointermove', event => {
            if (gesture || event.pointerType === 'touch') return;
            if (matchMedia('(prefers-reduced-motion: reduce)').matches) return;
            const rect = stage.getBoundingClientRect();
            const x = (event.clientX - rect.left) / rect.width - .5;
            const y = (event.clientY - rect.top) / rect.height - .5;
            root.style.setProperty('--pet-y', `${x * 8}deg`);
            root.style.setProperty('--pet-x', `${y * -6}deg`);
        });
        stage.addEventListener('pointerleave', () => {
            root.style.setProperty('--pet-x', '0deg');
            root.style.setProperty('--pet-y', '0deg');
        });
        bubble.addEventListener('click', () => {
            const input = document.getElementById('message-input');
            if (!input) return;
            input.value = bubble.dataset.prompt || lines[lineIndex].prompt;
            input.dispatchEvent(new Event('input', { bubbles: true }));
            input.focus();
            setState('happy', '已经帮你放进输入框啦 ✨');
        });

        try {
            const saved = localStorage.getItem(compactKey());
            applyCompact(saved === null ? mobileQuery.matches : saved === '1');
        } catch (_) {
            applyCompact(mobileQuery.matches);
        }
        restoreLayout();
        mobileQuery.addEventListener?.('change', event => {
            pointers.clear(); gesture = null; root.classList.remove('is-dragging');
            try {
                const saved = localStorage.getItem(compactKey());
                applyCompact(saved === null ? event.matches : saved === '1');
            } catch (_) { applyCompact(event.matches); }
            restoreLayout();
        });
        showLine(0);
        window.greenPet = { setState, celebrate: text => setState('happy', text || '完成啦，长出一片新叶子！') };

        document.addEventListener('visibilitychange', () => {
            if (!document.hidden && root.dataset.state === 'idle') showLine(lineIndex + 1);
        });
    }

    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
    else init();
})();
