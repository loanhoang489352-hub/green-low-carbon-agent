/* In-chat preference mixer v2: real-time utility_v2 re-ranking, 1-click presets,
 * live top-1 shift diff banner, comfort soft-penalty transparent pool badges, and
 * authenticated backend preference persistence (/api/utility-weights).
 * Pure DOM (textContent only, zero raw innerHTML), same-origin. */
(function (root, factory) {
    'use strict';
    var api = factory();
    if (typeof module === 'object' && module.exports) module.exports = api;
    else root.UtilityMixer = api;
})(typeof globalThis !== 'undefined' ? globalThis : this, function () {
    'use strict';
    // Serialize explicit writes per signed-in page. No credential or preference is broadcast.
    const queues = new Map(), snapshots = new Map();
    function readSnapshot(token, domain, read) {
        const key = token + '/' + domain;
        if (!snapshots.has(key)) {
            const active = read().finally(() => snapshots.delete(key));
            snapshots.set(key, active);
        }
        return snapshots.get(key);
    }
    let generation = 0, channel, refresh, sessionReader;
    function enqueue(token, task) {
        const previous = queues.get(token);
        generation++;
        const work = (previous || Promise.resolve(true)).then(() => {
            if (sessionReader && sessionReader() !== token) throw Error('identity_changed');
            return task();
        });
        const settled = work.then(() => true, () => false);
        queues.set(token, settled);
        settled.then(() => { if (queues.get(token) === settled) queues.delete(token); });
        return work;
    }
    async function flush(token) {
        while (queues.has(token)) {
            if (!(await queues.get(token))) return false;
        }
        return true;
    }
    function notifyChange() {
        generation++;
        try { channel?.postMessage('invalidate'); } catch (_) {}
    }
    function applySaved(domain, weights, except, version) {
        document.querySelectorAll('.umx[data-domain="' + domain + '"]').forEach(box => {
            if (box !== except) box._applySaved?.(weights, version);
        });
    }
    function observe(opts) {
        sessionReader = opts.session;
        let active = false, lastToken, state, retry = 0, invalidated = false;
        refresh = async () => {
            const token = opts.session();
            if (token !== lastToken) { lastToken = token; state = null; retry = 0; }
            if (!token || document.hidden || active || queues.has(token) || Date.now() < retry ||
                (!opts.profileVisible() && !document.querySelector('.umx'))) return;
            active = true;
            const before = generation;
            try {
                const res = await fetch('/api/live-state', {cache:'no-store', signal:AbortSignal.timeout(8000),
                    headers:{Authorization:'Bearer '+token}});
                if (!res.ok) { retry = Date.now() + 30000; return; }
                const next = await res.json();
                if (before !== generation || token !== opts.session() || !next.ok || !next.preferences) return;
                Object.keys(AXES).forEach(domain => {
                    const change = next.preferences[domain];
                    if (change && (state || invalidated) && state?.preferences[domain]?.revision !== change.revision)
                        applySaved(domain, change.weights, null, change.revision);
                });
                opts.changed(Boolean(invalidated || (state && next.profile !== state.profile)), next.projecting);
                invalidated = false;
                state = next;
            } catch (_) { retry = Date.now() + 15000; }
            finally { active = false; }
        };
        try {
            channel = new BroadcastChannel('green-profile-refresh');
            channel.onmessage = () => { generation++; invalidated = true; refresh(); };
        } catch (_) {}
        window.addEventListener('focus', refresh);
        document.addEventListener('visibilitychange', refresh);
        window.setInterval(refresh, 20000);
    }

    var AXES = {
        energy: [
            { key: 'cost', label: '省钱', color: '#d97706' },
            { key: 'carbon', label: '减碳', color: '#059669' },
            { key: 'comfort', label: '舒适', color: '#7c3aed' },
            { key: 'effort', label: '少折腾', color: '#0284c7' }
        ],
        travel: [
            { key: 'cost', label: '省钱', color: '#d97706' },
            { key: 'carbon', label: '减碳', color: '#059669' },
            { key: 'time', label: '省时', color: '#0284c7' },
            { key: 'comfort', label: '舒适', color: '#7c3aed' }
        ]
    };
    var PRESETS = {
        energy: [
            { label: '均衡', weights: { cost: 25, carbon: 25, comfort: 25, effort: 25 } },
            { label: '极客减碳', weights: { cost: 10, carbon: 70, comfort: 10, effort: 10 } },
            { label: '精打细算', weights: { cost: 70, carbon: 10, comfort: 10, effort: 10 } },
            { label: '极致舒适', weights: { cost: 10, carbon: 10, comfort: 65, effort: 15 } },
            { label: '少折腾微步', weights: { cost: 10, carbon: 10, comfort: 20, effort: 60 } }
        ],
        travel: [
            { label: '均衡', weights: { cost: 25, carbon: 25, time: 25, comfort: 25 } },
            { label: '减碳优先', weights: { cost: 10, carbon: 70, time: 10, comfort: 10 } },
            { label: '赶时间省时', weights: { cost: 10, carbon: 10, time: 65, comfort: 15 } },
            { label: '省钱优先', weights: { cost: 65, carbon: 15, time: 10, comfort: 10 } },
            { label: '舒适少折腾', weights: { cost: 10, carbon: 10, time: 20, comfort: 60 } }
        ]
    };
    var TITLE = {
        energy: '家庭节能 · 你更看重什么？',
        travel: '出行 · 你更看重什么？'
    };
    var CSS = '.umx{margin:14px 0;border:1px solid #c7ddd0;border-radius:15px;background:linear-gradient(180deg,#f8fbf7 0%,#f2f8f3 100%);padding:14px 16px;color:#18352e;box-shadow:0 2px 10px rgba(23,75,57,.04)}' +
        '.umx-head{display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:6px;margin-bottom:4px}' +
        '.umx h4{margin:0;font-size:14px;color:#144937;font-weight:700}.umx-formula{font-size:11px;color:#3d6b57;background:#e4f1e8;padding:2px 8px;border-radius:999px;font-family:ui-monospace,Consolas,monospace}' +
        '.umx .umx-sub{margin:0 0 9px;font-size:12px;color:#556f62;line-height:1.5}' +
        '.umx-presets{display:flex;flex-wrap:wrap;gap:6px;margin-bottom:10px}' +
        '.umx-preset{cursor:pointer;padding:4px 10px;border:1px solid #c2d9cb;border-radius:999px;background:#fff;color:#1b523e;font-size:11.5px;font-weight:600}' +
        '.umx-preset:hover,.umx-preset.active{background:#174b39 !important;color:#fff !important;border-color:#174b39 !important;opacity:1 !important}' +
        '.umx-sliders{display:grid;grid-template-columns:repeat(auto-fit,minmax(140px,1fr));gap:8px 16px;margin-bottom:10px}' +
        '.umx-slider label{display:flex;justify-content:space-between;font-size:12px;font-weight:600;margin-bottom:2px}' +
        '.umx-slider input{width:100%;accent-color:#174b39;cursor:pointer}' +
        '.umx-diff{display:none;margin:0 0 10px;padding:7px 11px;border-radius:10px;background:#ecfdf5;border:1px solid #6ee7b7;color:#065f46;font-size:12px;font-weight:600}' +
        '.umx-diff.show{display:block}' +
        '.umx-list{display:flex;flex-direction:column;gap:8px}.umx-row{border:1px solid #dce7dc;border-radius:11px;padding:9px 11px;background:#fff;transition:transform .2s,border-color .2s,box-shadow .2s}' +
        '.umx-row.top{border-color:#10b981;background:#f0fdf6;box-shadow:0 2px 8px rgba(16,185,129,.12)}' +
        '.umx-row-head{display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:6px;font-size:13px;font-weight:600}' +
        '.umx-badges{display:inline-flex;align-items:center;gap:5px;flex-wrap:wrap}' +
        '.umx-score{font-size:11px;color:#065f46;background:#d1fae5;border-radius:999px;padding:1px 8px;white-space:nowrap;font-weight:700}' +
        '.umx-soft-pill{font-size:10.5px;color:#5b21b6;background:#ede9fe;border:1px solid #ddd6fe;border-radius:999px;padding:1px 7px;white-space:nowrap;font-weight:600}' +
        '.umx-shift-pill{font-size:10.5px;color:#92400e;background:#fef3c7;border-radius:999px;padding:1px 7px;white-space:nowrap;font-weight:600}' +
        '.umx-bar{display:flex;height:9px;border-radius:999px;overflow:hidden;background:#eef2ee;margin-top:6px}' +
        '.umx-detail{font-size:11.5px;color:#5e7568;margin-top:4px;overflow-wrap:anywhere}' +
        '.umx-actions{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin-top:11px}' +
        '.umx-actions button{cursor:pointer;min-height:34px;padding:5px 12px;border:1px solid #bbd3c2;border-radius:9px;background:#fff;color:#14624c;font-size:12px;font-weight:600}' +
        '.umx-actions button.primary{background:#174b39;border-color:#174b39;color:#fff}.umx-status{font-size:11.5px;color:#556f62}' +
        '@media(max-width:520px){.umx{padding:12px}.umx-sliders{grid-template-columns:repeat(2,minmax(0,1fr))}}' +
        '@media(prefers-reduced-motion:reduce){.umx-row{transition:none}}';

    function num(v) { return typeof v === 'number' && isFinite(v) ? v : null; }
    function clamp(v, lo, hi) { return Math.max(lo, Math.min(hi, v)); }

    function comfortForMode(type, weatherNote) {
        var t = String(type || ''), w = String(weatherNote || '');
        if (/地铁|高铁|动车/.test(t)) return 0.85;
        if (/网约|打车|自驾|私家车/.test(t)) return 0.88;
        if (/公交/.test(t)) return 0.70;
        if (/骑行|单车|步行/.test(t)) return /雨|雪|高温|大风/.test(w) ? 0.35 : 0.72;
        return 0.65;
    }

    function extractInitialWeights(domain, toolResult) {
        if (!toolResult || typeof toolResult !== 'object') return null;
        if (domain === 'energy') {
            var ew = toolResult.energy && toolResult.energy.weights;
            if (ew && typeof ew === 'object') {
                return { cost: ew.cost, carbon: ew.carbon, comfort: ew.comfort, effort: ew.effort };
            }
            return null;
        }
        var tw = toolResult.weights;
        if (tw && typeof tw === 'object') {
            return {
                cost: tw.cost,
                carbon: tw.carbon,
                time: tw.time != null ? tw.time : tw.duration,
                comfort: tw.comfort != null ? tw.comfort : tw.weather
            };
        }
        return null;
    }

    function fromEnergy(toolResult) {
        var rows = toolResult && toolResult.energy && Array.isArray(toolResult.energy.utility_rows) ? toolResult.energy.utility_rows : [];
        var cnys = rows.map(function (r) { return num(r.cny) || 0; });
        var cos = rows.map(function (r) { return num(r.co2) || 0; });
        var maxC = Math.max.apply(null, cnys.concat([100])), maxG = Math.max.apply(null, cos.concat([50]));
        return rows.map(function (r) {
            var cny = num(r.cny), co2 = num(r.co2);
            var comfort = num(r.comfort_norm) != null ? clamp(r.comfort_norm, 0, 1) : 0.55;
            return {
                id: String(r.id || r.title),
                title: String(r.title || '节能行动'),
                softPenalized: Boolean(r.soft_penalized || comfort < 0.55),
                attrs: {
                    cost: cny != null ? Math.min(1, cny / maxC) : 0.35,
                    carbon: co2 != null ? Math.min(1, co2 / maxG) : 0.35,
                    comfort: comfort,
                    effort: num(r.effort_norm) != null ? clamp(r.effort_norm, 0, 1) : 0.55
                },
                detail: (cny != null ? '年省约 ¥' + Math.round(cny) : '节省金额待核实') + ' · ' + (co2 != null ? '约 ' + Math.round(co2) + ' kgCO₂/年' : '减碳量待核实')
            };
        });
    }

    function fromTravel(toolResult) {
        var routes = toolResult && Array.isArray(toolResult.routes)
            ? toolResult.routes.filter(function (r, i) {
                return r && typeof r === 'object' && !r.composition && r.recommendation_eligible !== false &&
                    (!Array.isArray(toolResult.preview_indexes) || toolResult.preview_indexes.includes(i));
            }).slice(0, 8)
            : [];
        if (routes.length < 2 && toolResult && toolResult.itinerary && Array.isArray(toolResult.itinerary.strategies)) {
            routes = toolResult.itinerary.strategies
                .filter(function (s) { return s && typeof s === 'object'; })
                .slice(0, 6)
                .map(function (s, idx) {
                    var title = String(s.title || ('行程组合 ' + (idx + 1)));
                    var desc = String(s.description || '');
                    var cMatch = desc.match(/([\d.]+)\s*kg/i);
                    var tMatch = desc.match(/([\d.]+)\s*(?:分钟|min)/i);
                    var mMatch = desc.match(/[¥￥]\s*([\d.]+)/);
                    return {
                        type: title,
                        mode: title,
                        carbon_kg: num(s.carbon_kg) != null ? num(s.carbon_kg) : (cMatch ? Number(cMatch[1]) : null),
                        duration_min: num(s.duration_min) != null ? num(s.duration_min) : (tMatch ? Number(tMatch[1]) : null),
                        cost_yuan: num(s.cost_yuan) != null ? num(s.cost_yuan) : (mMatch ? Number(mMatch[1]) : null),
                        weather_note: desc,
                        _strategy: true
                    };
                });
        }
        var maxC = Math.max.apply(null, routes.map(function (r) { return num(r.carbon_kg) || 0; }).concat([0.1]));
        var maxT = Math.max.apply(null, routes.map(function (r) { return num(r.duration_min) || 0; }).concat([1]));
        var maxM = Math.max.apply(null, routes.map(function (r) { return num(r.cost_yuan) || 0; }).concat([1]));
        return routes.map(function (r, i) {
            var c = num(r.carbon_kg), t = num(r.duration_min), m = num(r.cost_yuan);
            var comfort = comfortForMode(r.type || r.mode, r.weather_note);
            var same = routes.filter(function (other) { return other.type === r.type; });
            var label = String(r.type || r.mode || '备选路线') + (same.length > 1 ? ' · 方案' + (same.indexOf(r) + 1) : '');
            return {
                id: label,
                routeIndex: r._strategy ? i : toolResult.routes.indexOf(r),
                isStrategy: Boolean(r._strategy),
                title: label,
                softPenalized: comfort < 0.5,
                attrs: {
                    carbon: c == null ? 0.45 : Math.max(0.05, 1 - c / (maxC * 1.15)),
                    time: Math.max(0.05, 1 - (t == null ? maxT : t) / (maxT * 1.15)),
                    cost: Math.max(0.05, 1 - (m == null ? maxM : m) / (maxM * 1.15)),
                    comfort: comfort
                },
                detail: (t != null ? Math.round(t) + ' 分钟' : '用时待核实') + ' · ' + (m != null ? '¥' + m.toFixed(1) : '费用待核实') + ' · ' + (c != null ? c.toFixed(2) + ' kgCO₂' : '碳排暂不可量化')
            };
        });
    }

    function normalise(raw, axes) {
        var sum = 0, out = {};
        axes.forEach(function (a) { var v = Number(raw[a.key]); out[a.key] = isFinite(v) && v > 0 ? v : 0; sum += out[a.key]; });
        if (sum <= 0) { axes.forEach(function (a) { out[a.key] = 1 / axes.length; }); return out; }
        axes.forEach(function (a) { out[a.key] = out[a.key] / sum; });
        return out;
    }

    function rank(items, weights, axes) {
        return items.map(function (it) {
            var parts = {}, total = 0;
            axes.forEach(function (a) { parts[a.key] = weights[a.key] * (it.attrs[a.key] || 0); total += parts[a.key]; });
            return { item: it, parts: parts, score: total };
        }).sort(function (x, y) { return y.score - x.score; });
    }

    function authHeaders(doc) {
        try {
            var token = (doc.defaultView || window).localStorage.getItem('green_agent_session_id');
            return token ? { 'Authorization': 'Bearer ' + token } : null;
        } catch (_) { return null; }
    }

    function mount(host, domain, items, opts) {
        opts = opts || {};
        var axes = AXES[domain];
        if (!host || !axes || !items || items.length < 2) return null;
        if (host.querySelector('.umx[data-domain="' + domain + '"]')) return null;
        var doc = host.ownerDocument;
        if (!doc.getElementById('umx-style')) {
            var st = doc.createElement('style'); st.id = 'umx-style'; st.textContent = CSS; doc.head.appendChild(st);
        }
        var box = doc.createElement('section'); box.className = 'umx'; box.setAttribute('data-domain', domain);
        box.setAttribute('aria-label', TITLE[domain]);

        var head = doc.createElement('div'); head.className = 'umx-head';
        var h = doc.createElement('h4'); h.textContent = TITLE[domain];
        var formula = doc.createElement('span'); formula.className = 'umx-formula';
        formula.textContent = 'S(a|W) = ∑ wⱼ · x̃ⱼ(a)';
        head.append(h);
        h.title = formula.textContent;
        box.appendChild(head);

        var softCount = items.filter(function (it) { return it.softPenalized; }).length;
        var sub = doc.createElement('p'); sub.className = 'umx-sub';
        sub.textContent = '拖动滑块或点选预设，方案排名立即动态重排；仅调节偏好权重，不修改事实依据。' +
            (softCount > 0 ? (' 含 ' + softCount + ' 项舒适敏感方案，采用软降权保留在可行池（不硬删除）。') : '');
        box.appendChild(sub);

        var presetBar = doc.createElement('div'); presetBar.className = 'umx-presets';
        var sliderBox = doc.createElement('div'); sliderBox.className = 'umx-sliders';
        var diffBanner = doc.createElement('div'); diffBanner.className = 'umx-diff'; diffBanner.setAttribute('role', 'status');
        var list = doc.createElement('div'); list.className = 'umx-list';
        if (opts && opts.compact) list.hidden = true;
        var actions = doc.createElement('div'); actions.className = 'umx-actions';
        var status = doc.createElement('span'); status.className = 'umx-status'; status.setAttribute('role', 'status');
        box.append(presetBar, sliderBox, diffBanner, list, actions);

        var raw = {}, inputs = {}, outs = {}, presetBtns = [];
        var initW = opts.initialWeights;
        if (initW) {
            var nw = normalise(initW, axes);
            axes.forEach(function (a) { raw[a.key] = Math.round(nw[a.key] * 100); });
        } else {
            axes.forEach(function (a) { raw[a.key] = 25; });
        }

        var baselineOrder = {};
        var baselineTop = null;

        function clearPresetActive() {
            presetBtns.forEach(function (b) { b.classList.remove('active'); });
        }

        (PRESETS[domain] || []).forEach(function (preset) {
            var btn = doc.createElement('button');
            btn.type = 'button';
            btn.className = 'umx-preset';
            btn.textContent = preset.label;
            btn.addEventListener('click', function () {
                clearPresetActive();
                btn.classList.add('active');
                axes.forEach(function (a) {
                    raw[a.key] = Number(preset.weights[a.key] || 0);
                    inputs[a.key].value = String(raw[a.key]);
                });
                render(true);
            });
            presetBtns.push(btn);
            presetBar.appendChild(btn);
        });

        axes.forEach(function (a) {
            var wrap = doc.createElement('div'); wrap.className = 'umx-slider';
            var label = doc.createElement('label'); var name = doc.createElement('span'); name.textContent = a.label;
            var out = doc.createElement('span'); label.append(name, out);
            var input = doc.createElement('input'); input.type = 'range'; input.min = '0'; input.max = '100'; input.step = '1';
            input.value = String(raw[a.key]); input.setAttribute('aria-label', a.label + '权重');
            input.addEventListener('input', function () {
                clearPresetActive();
                raw[a.key] = Number(input.value);
                render(true);
            });
            wrap.append(label, input); sliderBox.appendChild(wrap); inputs[a.key] = input; outs[a.key] = out;
        });

        var revision = 0, dirty = false;
        function render(isInteractive) {
            if (isInteractive) { dirty = true; revision++; status.textContent = '正在预览，修改尚未保存。'; }
            var w = normalise(raw, axes);
            axes.forEach(function (a) { outs[a.key].textContent = Math.round(w[a.key] * 100) + '%'; });
            var ranked = rank(items, w, axes);
            if (!baselineTop && ranked.length) {
                baselineTop = { id: ranked[0].item.id, title: ranked[0].item.title };
                ranked.forEach(function (r, idx) { baselineOrder[r.item.id] = idx; });
            }
            if (isInteractive && baselineTop && ranked.length && ranked[0].item.id !== baselineTop.id) {
                diffBanner.textContent = '⚡ 权重实时重排生效：首位由「' + baselineTop.title + '」切换为「' + ranked[0].item.title + '」（效用 ' + (ranked[0].score * 100).toFixed(1) + ' 分）';
                diffBanner.classList.add('show');
            } else {
                diffBanner.classList.remove('show');
            }

            list.replaceChildren();
            ranked.slice(0, 5).forEach(function (r, idx) {
                var row = doc.createElement('div'); row.className = 'umx-row' + (idx === 0 ? ' top' : '');
                var headRow = doc.createElement('div'); headRow.className = 'umx-row-head';
                var t = doc.createElement('span'); t.textContent = (idx === 0 ? '🏆 ' : (idx + 1) + '. ') + r.item.title;
                var badges = doc.createElement('span'); badges.className = 'umx-badges';

                if (r.item.softPenalized) {
                    var sp = doc.createElement('span'); sp.className = 'umx-soft-pill';
                    sp.textContent = '舒适软降权 · 保留可行池';
                    badges.appendChild(sp);
                }
                if (isInteractive && typeof baselineOrder[r.item.id] === 'number' && baselineOrder[r.item.id] !== idx) {
                    var delta = baselineOrder[r.item.id] - idx;
                    var sh = doc.createElement('span'); sh.className = 'umx-shift-pill';
                    sh.textContent = delta > 0 ? ('↑ 升 ' + delta + ' 位') : ('↓ 降 ' + Math.abs(delta) + ' 位');
                    badges.appendChild(sh);
                }
                var s = doc.createElement('span'); s.className = 'umx-score'; s.textContent = '效用 ' + (r.score * 100).toFixed(1);
                badges.appendChild(s);

                headRow.append(t, badges); row.appendChild(headRow);
                var bar = doc.createElement('div'); bar.className = 'umx-bar';
                axes.forEach(function (a) {
                    var seg = doc.createElement('div'); seg.style.width = Math.max(2, Math.round(r.parts[a.key] * 100)) + '%';
                    seg.style.background = a.color; seg.title = a.label; bar.appendChild(seg);
                });
                row.appendChild(bar);
                var d = doc.createElement('div'); d.className = 'umx-detail'; d.textContent = r.item.detail; row.appendChild(d);
                list.appendChild(row);
            });
            box.setAttribute('data-top', ranked[0].item.id);
            if (isInteractive && typeof opts.onRankChange === 'function') {
                try { opts.onRankChange(ranked, w, baselineOrder); } catch (_) {}
            }
        }

        function setWeights(wt, interactive) {
            var nw = normalise(wt, axes);
            axes.forEach(function (a) { raw[a.key] = Math.round(nw[a.key] * 100); inputs[a.key].value = String(raw[a.key]); });
            render(Boolean(interactive));
        }

        var headers = authHeaders(doc);
        const token = headers?.Authorization.slice(7);
        const owns = () => token && authHeaders(doc)?.Authorization === headers.Authorization;
        let baseVersion;
        box._applySaved = (weights, version) => {
            if (!owns() || !weights || dirty || save.disabled) return;
            if (baseVersion != null && version <= baseVersion) return;
            baseVersion = version;
            revision++;
            clearPresetActive();
            setWeights(weights, false);
            status.textContent = '已同步保存的偏好。原方案保持不变，调整后可预览。';
        };
        var save = doc.createElement('button'); save.type = 'button'; save.className = 'primary'; save.textContent = '保存为我的偏好';
        var reset = doc.createElement('button'); reset.type = 'button'; reset.textContent = '恢复均衡';
        reset.addEventListener('click', function () {
            clearPresetActive();
            axes.forEach(function (a) { raw[a.key] = 25; inputs[a.key].value = '25'; });
            render(true);
            status.textContent = '已重置为均衡权重（25%×4）。';
        });
        function call(method, body, query) {
            return (opts.fetch || fetch)('/api/utility-weights' + (query || ''), {
                method: method,
                signal: AbortSignal.timeout(15000),
                headers: Object.assign({ 'Content-Type': 'application/json' }, headers || {}),
                body: body ? JSON.stringify(body) : undefined
            }).then(function (res) { return res.json().then(function (j) { if (!res.ok) throw new Error(res.status === 409 ? 'conflict' : 'save_failed'); return j; }); });
        }
        save.addEventListener('click', function () {
            if (!headers) { status.textContent = '登录后才能持久化保存偏好（当前已即时预览重排）。'; return; }
            var submitted = ++revision;
            save.disabled = true; status.textContent = '正在写回画像偏好…';
            const weights = normalise(raw, axes);
            enqueue(token, async () => {
                if (!owns()) throw Error('identity_changed');
                await initial;
                if (baseVersion === undefined) {
                    const snapshot = await call('GET', null, '?domain=' + domain);
                    if (!snapshot.ok) throw Error('save_failed');
                    baseVersion = snapshot.revision ?? null;
                }
                if (!owns() || (sessionReader && sessionReader() !== token)) throw Error('identity_changed');
                const result = await call('POST', {domain, weights, expected_revision:baseVersion});
                baseVersion = result.revision ?? null;
                if (!result.ok || !result.weights || !owns()) throw Error('save_failed');
                if (revision === submitted) dirty = false;
                applySaved(domain, result.weights, box, baseVersion);
                notifyChange();
            }).then(function () {
                status.textContent = revision !== submitted ? '之前的设置已保存，当前调整尚未保存。' : '✓ 已保存至偏好库，下轮规划将直接按此权重排序（本轮明确说的偏好优先）。';
            }).catch(function (error) {
                if (error.message === 'conflict') {
                    baseVersion = undefined;
                    status.textContent = '其他页面已修改偏好。当前调整未保存，再次保存将以此处为准。';
                } else status.textContent = '保存未完成，请稍后重试。';
            }).then(function () { save.disabled = false; });
        });
        actions.append(save, reset, status);
        var target = opts.targetContainer || host.querySelector('.msg-slot-studio');
        var fbBar = host.querySelector('.msg-slot-footer, .message-feedback');
        if (target) target.appendChild(box);
        else if (fbBar) host.insertBefore(box, fbBar);
        else host.appendChild(box);
        render(false);
        if (initW) {
            status.textContent = '已载入本次规划使用的偏好。';
        }
        let initial = Promise.resolve();
        if (headers) {
            initial = readSnapshot(token, domain, () => call('GET', null, '?domain=' + domain)).then(function (j) {
                if (owns() && j.ok && baseVersion === undefined) baseVersion = j.revision ?? null;
                if (!initW && owns() && revision === 0 && j && j.weights) {
                    setWeights(j.weights, false);
                    status.textContent = '已载入你保存的偏好权重。';
                }
            }).catch(function () { /* optional */ });
        }
        return box;
    }

    return {
        enqueue, flush, pending: token => queues.has(token), observe, notifyChange,
        AXES: AXES,
        PRESETS: PRESETS,
        fromEnergy: fromEnergy,
        fromTravel: fromTravel,
        extractInitialWeights: extractInitialWeights,
        normalise: normalise,
        rank: rank,
        mount: mount,
        mountEnergy: function (host, toolResult, opts) {
            return mount(host, 'energy', fromEnergy(toolResult), Object.assign({ initialWeights: extractInitialWeights('energy', toolResult) }, opts || {}));
        },
        mountTravel: function (host, toolResult, opts) {
            return mount(host, 'travel', fromTravel(toolResult), Object.assign({ initialWeights: extractInitialWeights('travel', toolResult) }, opts || {}));
        },
        version: 'utility-mixer-v3'
    };
});
