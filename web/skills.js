/*
 * skills.js —— 技能市场前端 v2
 *
 * 目录来源: builtin(进程内已注册) / system(只读指导) / local(仓库内技能包) / installed(已安装) / remote(远程目录) / pack(技能包)
 * 详情支持: IDE 级可折叠目录树 + Markdown 渲染预览 + 版本/来源切换器 + 技能包四 Tab（执行流程/全局要求/阶段规范/技能）
 */
(function (global) {
    'use strict';

    const state = {
        view: 'discover',
        layout: 'grid',
        scope: 'all',
        query: '',
        category: 'all',
        kind: 'all',
        devMode: false,
        loading: false,
        lastLoadKey: '',
        entries: [],
        packs: [],
        faulty: {},
        permissionGrants: {},
        sequence: 0
    };
    const INTERNAL_DEV_SKILLS = new Set(['skill-creator', 'jev-decision', 'jev_decision']);
    const PACK_DEMO_PROMPTS = {
        travel: '从北京西站到天安门怎么去最环保',
        energy: '家里3口人，北京，有空调和冰箱，帮我制定一个家庭节能方案',
        policy: '北京居民阶梯电价标准是什么？'
    };
    let detailTrigger = null;
    const strings = value => Array.isArray(value) ? value.filter(item => typeof item === 'string') : [];
    const normSlug = value => String(value || '').trim().toLowerCase().replace(/_/g, '-');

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

    function copyPlainText(text, button, defaultLabel) {
        const raw = String(text == null ? '' : text);
        const done = () => {
            if (!button) return;
            const prev = defaultLabel || button.dataset.defaultLabel || button.textContent;
            button.dataset.defaultLabel = prev;
            button.textContent = '已复制';
            button.setAttribute('data-copied', 'true');
            setTimeout(() => {
                if (button.isConnected) {
                    button.textContent = prev;
                    button.removeAttribute('data-copied');
                }
            }, 1800);
        };
        if (navigator.clipboard && typeof navigator.clipboard.writeText === 'function') {
            navigator.clipboard.writeText(raw).then(done).catch(() => fallbackCopy(raw, done));
        } else {
            fallbackCopy(raw, done);
        }
    }

    function fallbackCopy(raw, onDone) {
        try {
            const ta = document.createElement('textarea');
            ta.value = raw;
            ta.style.position = 'fixed';
            ta.style.opacity = '0';
            document.body.appendChild(ta);
            ta.select();
            document.execCommand('copy');
            ta.remove();
        } catch (_) {}
        onDone();
    }

    function scopeLabel(scope) {
        return { pack: '编排技能包', builtin: '内置', system: '系统指导', local: '仓库内', installed: '已安装', remote: '远程' }[scope] || scope;
    }

    function categoryLabel(category) {
        return {
            travel: '低碳出行', energy: '家庭节能', policy: '双碳政策', carbon: '碳管理',
            behavior: '行为复盘', consumption: '绿色消费', diet: '低碳饮食',
            knowledge: '知识检索', lifestyle: '绿色生活', profile: '用户画像', reasoning: '智能推理',
            research: '研究', writing: '写作', report: '报告', general: '通用'
        }[category] || category || '综合';
    }

    function categoryIcon(category, isPack, readonly) {
        if (isPack) return { emoji: '🧩', cls: 'is-pack' };
        if (readonly) return { emoji: '📘', cls: 'is-readonly' };
        const map = {
            travel: { emoji: '🚲', cls: '' },
            energy: { emoji: '⚡', cls: 'is-energy' },
            policy: { emoji: '📜', cls: 'is-policy' },
            carbon: { emoji: '🌿', cls: '' },
            profile: { emoji: '👤', cls: 'is-policy' }
        };
        return map[category] || { emoji: '🌱', cls: '' };
    }

    function isInternalDevEntry(entry) {
        if (!entry || entry.kind === 'domain_pack') return false;
        const name = String(entry.name || '').toLowerCase();
        return INTERNAL_DEV_SKILLS.has(name) || String(entry.name_cn || '').includes('Jev');
    }

    function entryKey(entry) {
        if (!entry) return '';
        return entry.entry_id || (String(entry.scope || '') + ':' + String(entry.name || '') + ':' + String(entry.version || ''));
    }

    function isReadonlyGuidance(entry) {
        if (!entry || entry.kind === 'domain_pack') return false;
        return entry.execution_mode === 'readonly_guidance'
            || entry.scope === 'system'
            || entry.status === 'guidance'
            || entry.status === 'documentation';
    }

    function effectiveEntry(entry) {
        if (!entry || entry.kind === 'domain_pack') return entry;
        const override = entry.scope !== 'builtin' && entry.scope !== 'system' ? state.faulty[entry.name] : null;
        if (!override) return entry;
        return Object.assign({}, entry, {
            enabled: false,
            effective_active: false,
            admission_status: override.admission_status,
            status: override.admission_status,
            error_reason: override.error_reason
        });
    }

    function isFaultyEntry(entry) {
        const eff = effectiveEntry(entry);
        if (!eff || eff.kind === 'domain_pack' || eff.scope === 'builtin' || eff.scope === 'system') return false;
        const adm = String(eff.admission_status || '');
        const st = String(eff.status || '');
        if (adm === 'admission_rejected' || adm === 'error' || st === 'admission_rejected' || st === 'error') return true;
        if (eff.scope === 'installed' && eff.enabled && eff.effective_active === false) return true;
        return false;
    }

    function getErrorReasons(entry) {
        const eff = effectiveEntry(entry);
        const reasons = [];
        if (Array.isArray(eff && eff.error_reason)) {
            eff.error_reason.forEach(r => { if (r) reasons.push(String(r)); });
        } else if (eff && typeof eff.error_reason === 'string' && eff.error_reason.trim()) {
            reasons.push(eff.error_reason.trim());
        }
        if (!reasons.length && isFaultyEntry(eff)) {
            reasons.push(eff.admission_status || eff.status || 'admission_rejected');
        }
        return reasons;
    }

    function getPermissionMap(entry) {
        const perms = strings(entry && entry.permissions);
        const key = entryKey(entry);
        if (!state.permissionGrants[key]) {
            const map = {};
            perms.forEach(p => { map[p] = true; });
            state.permissionGrants[key] = map;
        }
        return state.permissionGrants[key];
    }

    function getDeniedPermissions(entry) {
        if (!entry || isReadonlyGuidance(entry)) return [];
        const perms = strings(entry.permissions);
        if (!perms.length) return [];
        const key = entryKey(entry);
        const map = state.permissionGrants[key];
        if (!map) return [];
        return perms.filter(p => map[p] === false);
    }

    function isRestrictedEntry(entry) {
        return getDeniedPermissions(entry).length > 0;
    }

    function matchesView(entry) {
        if (!entry) return false;
        if (state.view === 'packs') return entry.kind === 'domain_pack';
        if (state.view === 'installed') {
            return entry.kind !== 'domain_pack' && (entry.scope === 'installed' || isFaultyEntry(entry));
        }
        if (state.view === 'mine') {
            if (entry.kind === 'domain_pack') return Boolean(entry.user_owned);
            return entry.scope === 'user' || entry.user_owned || entry.scope === 'installed' || entry.scope === 'builtin' || entry.scope === 'system' || isFaultyEntry(entry);
        }
        return true;
    }

    function visibleEntries() {
        const filtered = state.entries.filter(entry => (state.devMode || !isInternalDevEntry(entry)) && matchesView(entry));
        // Unify first-party low_carbon_travel (builtin) & low-carbon-travel (local/installed)
        // into one authoritative card in user-facing views (both remain switchable inside Detail modal).
        const seenUnified = new Set();
        return filtered.filter(entry => {
            if (!entry || entry.kind === 'domain_pack') return true;
            const slug = normSlug(entry.name);
            if (slug === 'low-carbon-travel' && !state.devMode) {
                if (seenUnified.has(slug)) return false;
                seenUnified.add(slug);
            }
            return true;
        });
    }

    function evaluateMutationResponse(payload, fallbackName) {
        if (!payload || typeof payload !== 'object' || Object.keys(payload).length === 0) {
            return {
                ok: false,
                name: fallbackName || '',
                status: 'admission_rejected',
                reasons: ['服务端返回空响应，操作未生效']
            };
        }
        const skill = (payload.skill && typeof payload.skill === 'object') ? payload.skill : payload;
        const name = skill.name || payload.name || fallbackName || '';
        const applied = (skill && skill.applied) || payload.applied || null;
        const appliedStatus = applied && typeof applied.status === 'string' ? applied.status : '';
        const admissionStatus = String(payload.admission_status || skill.admission_status || appliedStatus || '');
        const failureStatuses = new Set(['admission_rejected', 'error', 'bad_manifest', 'missing_entry', 'missing_files']);

        const reasons = [];
        const pushReason = value => {
            if (Array.isArray(value)) value.forEach(item => { if (item && !reasons.includes(String(item))) reasons.push(String(item)); });
            else if (typeof value === 'string' && value.trim() && !reasons.includes(value.trim())) reasons.push(value.trim());
        };
        pushReason(payload.error_reason);
        pushReason(skill.error_reason);
        if (applied) {
            pushReason(applied.errors);
            pushReason(applied.reason);
            pushReason(applied.error);
        }

        if (failureStatuses.has(admissionStatus) || failureStatuses.has(appliedStatus)) {
            return {
                ok: false,
                name: name,
                status: admissionStatus === 'error' || appliedStatus === 'error' ? 'error' : 'admission_rejected',
                reasons: reasons.length ? reasons : [admissionStatus || appliedStatus || 'admission_rejected']
            };
        }
        if (applied && applied.registration_empty) {
            return {
                ok: false,
                name: name,
                status: applied.host_first_shadowed ? 'shadowed' : 'empty_registration',
                reasons: reasons.length ? reasons : [applied.host_first_shadowed ? 'host_first_shadowed' : 'empty_registration']
            };
        }
        return { ok: true, name: name, status: admissionStatus || 'ok', reasons: reasons };
    }

    function packDemoPrompt(pack) {
        if (pack && Array.isArray(pack.sample_prompts) && pack.sample_prompts[0]) return String(pack.sample_prompts[0]);
        return PACK_DEMO_PROMPTS[(pack && pack.domain) || ''] || ('帮我体验' + ((pack && pack.name_cn) || '绿色低碳助手'));
    }

    /* ---------------- Markdown & JSON 安全渲染器 ---------------- */

    function renderInlineMd(escaped) {
        return escaped
            .replace(/`([^`]+)`/g, '<code>$1</code>')
            .replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>')
            .replace(/\*([^*]+)\*/g, '<em>$1</em>');
    }

    function renderMarkdown(rawText) {
        const text = String(rawText || '').replace(/\r\n/g, '\n');
        let body = text;
        let frontmatterHtml = '';

        const fmMatch = text.match(/^---\n([\s\S]*?)\n---\n?/);
        if (fmMatch) {
            body = text.slice(fmMatch[0].length);
            const fmLines = fmMatch[1].split('\n').filter(l => l.trim() && !l.trim().startsWith('#'));
            const items = fmLines.map(line => {
                const idx = line.indexOf(':');
                if (idx < 0) return '<div class="md-frontmatter-item">' + escapeHtml(line.trim()) + '</div>';
                const k = line.slice(0, idx).trim();
                const v = line.slice(idx + 1).trim();
                return '<div class="md-frontmatter-item"><strong>' + escapeHtml(k) + '</strong>: ' + escapeHtml(v) + '</div>';
            }).join('');
            if (items) {
                frontmatterHtml = '<div class="md-frontmatter-card"><div class="md-frontmatter-card-title">Frontmatter 元数据</div><div class="md-frontmatter-grid">' + items + '</div></div>';
            }
        }

        const lines = body.split('\n');
        const out = [];
        let i = 0;
        while (i < lines.length) {
            const line = lines[i];
            if (line.trim().startsWith('```')) {
                const codeLines = [];
                i++;
                while (i < lines.length && !lines[i].trim().startsWith('```')) {
                    codeLines.push(lines[i]);
                    i++;
                }
                i++;
                out.push('<pre class="md-code-block"><code>' + escapeHtml(codeLines.join('\n')) + '</code></pre>');
                continue;
            }
            if (/^\s*\|/.test(line) && i + 1 < lines.length && /^\s*\|[\s\-:|]+\|/.test(lines[i + 1])) {
                const parseRow = row => row.trim().replace(/^\||\|$/g, '').split('|').map(c => renderInlineMd(escapeHtml(c.trim())));
                const headers = parseRow(line);
                i += 2;
                const rows = [];
                while (i < lines.length && /^\s*\|/.test(lines[i])) {
                    rows.push(parseRow(lines[i]));
                    i++;
                }
                out.push('<table><thead><tr>' + headers.map(h => '<th>' + h + '</th>').join('') + '</tr></thead><tbody>' +
                    rows.map(r => '<tr>' + r.map(c => '<td>' + c + '</td>').join('') + '</tr>').join('') + '</tbody></table>');
                continue;
            }
            const hMatch = line.match(/^(#{1,4})\s+(.*)$/);
            if (hMatch) {
                const level = hMatch[1].length;
                out.push('<h' + level + '>' + renderInlineMd(escapeHtml(hMatch[2])) + '</h' + level + '>');
                i++;
                continue;
            }
            if (/^\s*[-*]\s+/.test(line)) {
                const items = [];
                while (i < lines.length && /^\s*[-*]\s+/.test(lines[i])) {
                    items.push('<li>' + renderInlineMd(escapeHtml(lines[i].replace(/^\s*[-*]\s+/, ''))) + '</li>');
                    i++;
                }
                out.push('<ul>' + items.join('') + '</ul>');
                continue;
            }
            if (/^\s*\d+\.\s+/.test(line)) {
                const items = [];
                while (i < lines.length && /^\s*\d+\.\s+/.test(lines[i])) {
                    items.push('<li>' + renderInlineMd(escapeHtml(lines[i].replace(/^\s*\d+\.\s+/, ''))) + '</li>');
                    i++;
                }
                out.push('<ol>' + items.join('') + '</ol>');
                continue;
            }
            if (!line.trim()) {
                i++;
                continue;
            }
            const para = [];
            while (i < lines.length && lines[i].trim() && !/^(#{1,4}\s|```|\s*[-*]\s+|\s*\d+\.\s+|\s*\|)/.test(lines[i])) {
                para.push(renderInlineMd(escapeHtml(lines[i])));
                i++;
            }
            out.push('<p>' + para.join('<br/>') + '</p>');
        }
        return frontmatterHtml + '<div class="md-rendered">' + out.join('') + '</div>';
    }

    function highlightJsonLine(rawLine) {
        const escaped = escapeHtml(rawLine);
        return escaped
            .replace(/(&quot;[^&]*?&quot;)(\s*:)/g, '<span class="json-k">$1</span>$2')
            .replace(/:\s*(&quot;[^&]*?&quot;)/g, ': <span class="json-s">$1</span>')
            .replace(/:\s*(true|false|null)\b/g, ': <span class="json-b">$1</span>')
            .replace(/:\s*(-?\d+(?:\.\d+)?)\b/g, ': <span class="json-n">$1</span>');
    }

    function renderHighlightedJson(obj, activeStepNum) {
        const pretty = JSON.stringify(obj || {}, null, 2);
        const lines = pretty.split('\n');
        let inTargetStep = false;
        return lines.map((line, idx) => {
            if (activeStepNum != null) {
                if (new RegExp('"step"\\s*:\\s*' + activeStepNum + '\\b').test(line)) inTargetStep = true;
                else if (inTargetStep && /"step"\s*:\s*\d+/.test(line)) inTargetStep = false;
            }
            return '<div class="json-line' + (inTargetStep ? ' is-hl' : '') + '" data-ln="' + (idx + 1) + '">' +
                '<span class="json-ln">' + (idx + 1) + '</span>' +
                '<span>' + highlightJsonLine(line) + '</span></div>';
        }).join('');
    }

    /* ---------------- IDE 可折叠目录树 ---------------- */

    function fileIconMeta(filename) {
        const lower = String(filename || '').toLowerCase();
        if (lower.endsWith('.md')) return { icon: '📄', cls: 'ext-md' };
        if (lower.endsWith('.py')) return { icon: '🐍', cls: 'ext-py' };
        if (lower.endsWith('.json')) return { icon: '{}', cls: 'ext-json' };
        if (lower.endsWith('.sh') || lower.endsWith('.js') || lower.endsWith('.cjs')) return { icon: '⚙', cls: 'ext-py' };
        return { icon: '📃', cls: '' };
    }

    function buildFileTree(files) {
        const root = { name: '', path: '', folders: new Map(), files: [] };
        (Array.isArray(files) ? files : []).forEach(file => {
            const parts = String(file.path || '').split('/').filter(Boolean);
            if (!parts.length) return;
            let node = root;
            for (let i = 0; i < parts.length - 1; i++) {
                const seg = parts[i];
                if (!node.folders.has(seg)) {
                    node.folders.set(seg, { name: seg, path: parts.slice(0, i + 1).join('/'), folders: new Map(), files: [] });
                }
                node = node.folders.get(seg);
            }
            node.files.push(Object.assign({}, file, { name: parts[parts.length - 1] }));
        });
        return root;
    }

    function countFilesInNode(node) {
        let total = node.files.length;
        node.folders.forEach(sub => { total += countFilesInNode(sub); });
        return total;
    }

    function renderIdeTree(container, rootNode, onSelectFile, queryText) {
        container.replaceChildren();
        const q = String(queryText || '').trim().toLowerCase();
        const fileButtons = new Map();

        function renderNode(node, parentEl, depth) {
            const sortedFiles = node.files.slice().sort((a, b) => {
                if (a.name === 'SKILL.md') return -1;
                if (b.name === 'SKILL.md') return 1;
                return a.name.localeCompare(b.name);
            });
            const sortedFolders = Array.from(node.folders.values()).sort((a, b) => a.name.localeCompare(b.name));

            sortedFiles.forEach(file => {
                if (q && !String(file.path || file.name).toLowerCase().includes(q)) return;
                const icon = fileIconMeta(file.name);
                const btn = document.createElement('button');
                btn.type = 'button';
                btn.className = 'ide-tree-row ide-tree-file';
                btn.setAttribute('role', 'treeitem');
                btn.setAttribute('aria-selected', 'false');
                btn.dataset.filePath = file.path;
                btn.style.setProperty('--depth', String(depth));
                btn.innerHTML = '<span class="ide-tree-arrow" aria-hidden="true"></span>' +
                    '<span class="ide-tree-icon ' + icon.cls + '" aria-hidden="true">' + icon.icon + '</span>' +
                    '<span class="ide-tree-name">' + escapeHtml(file.name) + '</span>';
                btn.title = file.path + (file.size ? (' · ' + file.size + ' 字节') : '');
                btn.addEventListener('click', () => onSelectFile(file, btn));
                parentEl.appendChild(btn);
                fileButtons.set(file.path, btn);
            });

            sortedFolders.forEach(folder => {
                const wrap = document.createElement('div');
                wrap.className = 'ide-tree-folder';
                const childrenBox = document.createElement('div');
                childrenBox.className = 'ide-tree-children';
                childrenBox.setAttribute('role', 'group');

                renderNode(folder, childrenBox, depth + 1);
                if (q && childrenBox.children.length === 0) return;

                const expanded = depth === 0 || Boolean(q);
                childrenBox.hidden = !expanded;

                const folderBtn = document.createElement('button');
                folderBtn.type = 'button';
                folderBtn.className = 'ide-tree-row ide-tree-folder-btn';
                folderBtn.setAttribute('role', 'treeitem');
                folderBtn.setAttribute('aria-expanded', String(expanded));
                folderBtn.dataset.folderPath = folder.path;
                folderBtn.style.setProperty('--depth', String(depth));
                folderBtn.innerHTML = '<span class="ide-tree-arrow" aria-hidden="true">' + (expanded ? '▾' : '▸') + '</span>' +
                    '<span class="ide-tree-icon ext-folder" aria-hidden="true">📁</span>' +
                    '<span class="ide-tree-name">' + escapeHtml(folder.name) + '</span>' +
                    '<span class="ide-tree-count">' + countFilesInNode(folder) + '</span>';
                folderBtn.addEventListener('click', () => {
                    const next = folderBtn.getAttribute('aria-expanded') !== 'true';
                    folderBtn.setAttribute('aria-expanded', String(next));
                    const arrow = folderBtn.querySelector('.ide-tree-arrow');
                    if (arrow) arrow.textContent = next ? '▾' : '▸';
                    childrenBox.hidden = !next;
                });
                wrap.appendChild(folderBtn);
                wrap.appendChild(childrenBox);
                parentEl.appendChild(wrap);
            });
        }

        renderNode(rootNode, container, 0);
        return fileButtons;
    }

    /* ---------------- 列表与卡片渲染 ---------------- */

    function renderPackCard(pack, index) {
        const isPlanned = pack.release_status === 'planned' || pack.status === 'planned';
        const icon = categoryIcon(pack.domain, true, false);
        if (isPlanned) {
            const milestone = pack.planned_milestone || 'M3';
            const badgeText = pack.planned_badge || ('建设中 · 预计 ' + milestone);
            return '<div class="skill-card domain-pack-card is-planned-pack" role="group" aria-disabled="true" aria-label="' +
                escapeHtml(pack.name_cn || pack.pack_id) + '" data-entry-index="' + index +
                '" data-name="' + escapeHtml(pack.pack_id) + '" data-kind="domain_pack" data-release-status="planned" data-planned-milestone="' + escapeHtml(milestone) + '">' +
                '<div class="skill-card-top"><div class="skill-card-icon ' + icon.cls + '" aria-hidden="true">' + icon.emoji + '</div>' +
                '<div class="skill-card-title-wrap"><div class="skill-card-head"><span class="skill-category">' + escapeHtml(categoryLabel(pack.domain)) +
                '</span><span class="skill-badge skill-badge-muted" data-role="planned-badge">' + escapeHtml(badgeText) + '</span></div>' +
                '<h3>' + escapeHtml(pack.name_cn || pack.pack_id) + '</h3>' +
                '<div class="skill-card-slug">' + escapeHtml(pack.pack_id) + '</div></div></div>' +
                '<p class="pack-desc-clamp">' + escapeHtml(pack.description || '') + '</p>' +
                '<div class="pack-planned-footer"><span class="pack-planned-note">规划预告中 · 暂未开放安装或启用</span></div></div>';
        }
        const hasHtml = !!(pack.report_capability && pack.report_capability.enabled);
        const stepCount = (pack.four_tabs && pack.four_tabs.workflow && Array.isArray(pack.four_tabs.workflow.steps))
            ? pack.four_tabs.workflow.steps.length : (pack.skill_count || 0);
        const pills = [
            '<span class="pack-pill">🧩 ' + stepCount + ' 步流程</span>',
            '<span class="pack-pill">🛡 ' + (pack.gate_count || 0) + ' 道核验</span>',
            hasHtml ? '<span class="pack-pill pack-pill-highlight">📊 交互报告</span>' : ''
        ].filter(Boolean).join('');
        const prompt = packDemoPrompt(pack);
        return '<div class="skill-card domain-pack-card" tabindex="0" role="group" aria-label="' + escapeHtml(pack.name_cn || pack.pack_id) +
            '" data-entry-index="' + index + '" data-name="' + escapeHtml(pack.pack_id) + '" data-kind="domain_pack" data-release-status="active">' +
            '<div class="skill-card-top"><div class="skill-card-icon ' + icon.cls + '" aria-hidden="true">' + icon.emoji + '</div>' +
            '<div class="skill-card-title-wrap"><div class="skill-card-head"><span class="skill-category">' + escapeHtml(categoryLabel(pack.domain)) +
            '</span><span class="skill-badge skill-badge-active" data-role="live-pack-badge">已上线 · 可编辑</span></div>' +
            '<h3>' + escapeHtml(pack.name_cn || pack.pack_id) + '</h3>' +
            '<div class="skill-card-slug">' + escapeHtml(pack.pack_id) + '</div></div></div>' +
            '<p class="pack-desc-clamp">' + escapeHtml(pack.description || '') + '</p>' +
            '<div class="pack-pills">' + pills + '</div>' +
            '<div class="skill-actions">' +
            '<button type="button" class="pack-try-btn" data-action="try-pack" data-prompt="' + escapeHtml(prompt) + '">查看示例</button>' +
            '<button type="button" class="ghost" data-action="detail" data-name="' + escapeHtml(pack.pack_id) + '">编排详情</button></div></div>';
    }

    function renderCategories() {
        const host = document.getElementById('skill-categories');
        if (!host) return;
        const values = [...new Set(visibleEntries().map(entry => entry.category || entry.domain || 'general'))].sort();
        if (state.category !== 'all' && !values.includes(state.category)) state.category = 'all';
        const chips = [['all', '全部'], ...values.map(value => [value, categoryLabel(value)])];
        host.innerHTML = chips.map(([value, label]) => '<button type="button" data-category="' +
            escapeHtml(value) + '" aria-pressed="' + String(state.category === value) + '">' +
            escapeHtml(label) + '</button>').join('');
    }

    function renderGrid() {
        const grid = document.getElementById('skill-grid');
        if (!grid) return;
        grid.classList.toggle('is-list-view', state.layout === 'list');
        const seenUnified = new Set();
        const entries = state.entries.map((entry, index) => ({ entry, index })).filter(({ entry }) => {
            if (!state.devMode && isInternalDevEntry(entry)) return false;
            if (!matchesView(entry)) return false;
            if (entry && entry.kind !== 'domain_pack' && normSlug(entry.name) === 'low-carbon-travel' && !state.devMode) {
                if (seenUnified.has('low-carbon-travel')) return false;
                seenUnified.add('low-carbon-travel');
            }
            const catOk = state.category === 'all' || (entry.category || entry.domain || 'general') === state.category;
            const kindOk = state.kind === 'all' || (state.kind === 'pack' ? entry.kind === 'domain_pack' : entry.kind !== 'domain_pack');
            return catOk && kindOk;
        });
        if (state.view === 'mine' || state.view === 'installed') {
            entries.sort((a, b) => {
                const rank = item => isFaultyEntry(item.entry) ? 0 : (item.entry.scope === 'installed' ? 1 : (item.entry.scope === 'builtin' ? 2 : 3));
                return rank(a) - rank(b);
            });
        }
        const count = document.getElementById('skill-count');
        if (count) count.textContent = String(entries.length);
        grid.innerHTML = entries.length ? entries.map(({ entry, index }) =>
            entry.kind === 'domain_pack' ? renderPackCard(entry, index) : renderCard(entry, index)
        ).join('') :
            '<div class="market-empty">没有匹配的技能或领域能力包。<button type="button" class="market-reset" data-market-reset>清除筛选</button></div>';
    }

    function renderCard(rawEntry, index) {
        const entry = effectiveEntry(rawEntry);
        const readonly = isReadonlyGuidance(entry);
        const faulty = isFaultyEntry(entry);
        const restricted = isRestrictedEntry(entry);
        const reasons = getErrorReasons(entry);
        const canInstall = !readonly && !faulty && entry.installable === true;
        const isBuiltin = entry.scope === 'builtin';
        const isInstalled = entry.scope === 'installed';
        const icon = categoryIcon(entry.category, false, readonly);
        const actions = [];

        const isPendingReview = entry.review_status === 'pending';
        const isRejectedReview = entry.review_status === 'rejected';
        if (faulty || isRejectedReview) {
            actions.push('<button type="button" class="ghost" data-action="try-skill" disabled aria-disabled="true">不可试用</button>');
            if (!isRejectedReview) {
                actions.push('<button type="button" class="ghost" data-action="retry" data-name="' + escapeHtml(entry.name) + '">重试</button>');
            }
            actions.push('<button type="button" class="ghost" data-action="rollback" data-name="' + escapeHtml(entry.name) + '">' +
                (isRejectedReview ? '确认回退' : '回退') + '</button>');
            actions.push('<button type="button" class="danger" data-action="uninstall" data-name="' + escapeHtml(entry.name) + '">移除</button>');
        } else if (isInstalled) {
            if (isPendingReview) {
                actions.push('<button type="button" class="ghost" data-action="update" disabled aria-disabled="true">审核中禁更新</button>');
            }
            actions.push('<button type="button" class="ghost" data-action="toggle" data-name="' +
                escapeHtml(entry.name) + '" data-enabled="' + (entry.enabled ? '1' : '0') + '">' +
                (entry.enabled ? '禁用' : '启用') + '</button>');
            actions.push('<button type="button" class="danger" data-action="uninstall" data-name="' +
                escapeHtml(entry.name) + '">卸载</button>');
        } else if (entry.atomic_pack) {
            if (entry.user_uninstalled) {
                actions.push('<button type="button" data-action="user-readd" data-name="' + escapeHtml(entry.name) + '">重新加入</button>');
            } else {
                actions.push('<button type="button" class="ghost" data-action="user-uninstall" data-name="' + escapeHtml(entry.name) + '">卸载</button>');
            }
        } else if (canInstall) {
            actions.push('<button type="button" data-action="install" data-source="' +
                escapeHtml(entry.source || '') + '" data-entry-index="' + index + '">安装</button>');
        } else {
            actions.push('<span class="skill-status">' + (readonly ? '只读指导' : (isBuiltin ? '内置生效中' : '已可使用')) + '</span>');
        }
        actions.push('<button type="button" class="ghost" data-action="detail" data-name="' +
            escapeHtml(entry.name) + '">详情</button>');

        const modeBadge = entry.user_owned || entry.scope === 'user'
            ? '<span class="skill-badge skill-badge-active" data-user-owned="true">个人自建</span>'
            : (isBuiltin
                ? '<span class="skill-badge skill-badge-builtin">内置 · 只读</span>'
                : (readonly
                    ? '<span class="skill-badge skill-badge-readonly">只读指导</span>'
                    : '<span class="skill-badge skill-badge-executable">扩展 · 可执行</span>'));
        const versionBadge = entry.version ? '<span class="skill-badge skill-badge-version">v' + escapeHtml(entry.version) + '</span>' : '';
        const reviewBadge = isPendingReview
            ? '<span class="skill-badge skill-badge-muted" data-review="pending">审核中</span>'
            : (isRejectedReview
                ? '<span class="skill-badge skill-badge-error" data-review="rejected">审核已驳回</span>'
                : (!isBuiltin && !faulty && entry.gate === 'approved'
                    ? '<span class="skill-badge skill-badge-active" data-review="approved">已通过人工审核</span>'
                    : ''));
        let stateBadge = '';
        if (faulty) {
            stateBadge = '<span class="skill-badge skill-badge-error" data-state="error">' +
                (entry.admission_status === 'shadowed' ? '被宿主覆盖' : '准入拒绝 / 异常') + '</span>';
        } else if (isBuiltin) {
            stateBadge = entry.user_uninstalled
                ? '<span class="skill-badge skill-badge-muted" data-state="uninstalled">已卸载</span>'
                : '<span class="skill-badge skill-badge-active" data-state="active">生效中</span>';
        } else if (isInstalled) {
            stateBadge = entry.enabled && entry.effective_active !== false
                ? '<span class="skill-badge skill-badge-active" data-state="active">已启用</span>'
                : '<span class="skill-badge skill-badge-muted" data-state="disabled">已停用</span>';
        } else if (entry.atomic_pack) {
            if (entry.user_uninstalled) {
                actions.push('<button type="button" data-action="user-readd" data-name="' + escapeHtml(entry.name) + '">重新加入</button>');
            } else {
                actions.push('<button type="button" class="ghost" data-action="user-uninstall" data-name="' + escapeHtml(entry.name) + '">卸载</button>');
            }
        } else if (canInstall) {
            stateBadge = '<span class="skill-badge skill-badge-muted" data-state="available">可安装</span>';
        }
        const restrictedBadge = restricted
            ? '<span class="skill-badge skill-badge-restricted" data-state="restricted">受限态</span>'
            : '';

        const actionTarget = (entry.action_target && entry.action_target.type)
            ? (entry.action_target.type + ':' + (entry.action_target.name || entry.name))
            : ((isBuiltin ? 'builtin' : (readonly ? 'system' : 'extension')) + ':' + entry.name);

        const cardClasses = [
            'skill-card',
            isInstalled && !faulty ? 'installed' : '',
            isBuiltin ? 'skill-card-builtin' : '',
            readonly ? 'skill-card-readonly' : '',
            faulty ? 'skill-card-faulty' : ''
        ].filter(Boolean).join(' ');

        return '<div class="' + cardClasses +
            '" tabindex="0" role="group" aria-label="' + escapeHtml(entry.name_cn || entry.name) +
            '" data-entry-index="' + index +
            '" data-entry-id="' + escapeHtml(entry.entry_id || '') +
            '" data-scope="' + escapeHtml(entry.scope || '') +
            '" data-version="' + escapeHtml(entry.version || '') +
            '" data-execution-mode="' + escapeHtml(readonly ? 'readonly_guidance' : 'executable') +
            '" data-effective-active="' + String(Boolean(!faulty && (entry.effective_active !== undefined ? entry.effective_active : (isBuiltin || (isInstalled && entry.enabled))))) +
            '" data-action-target="' + escapeHtml(actionTarget) +
            '" data-name="' + escapeHtml(entry.name) + '">' +
            '<div class="skill-card-top"><div class="skill-card-icon ' + icon.cls + '" aria-hidden="true">' + icon.emoji + '</div>' +
            '<div class="skill-card-title-wrap"><div class="skill-card-head"><span class="skill-category">' + escapeHtml(categoryLabel(entry.category)) +
            '</span><span class="skill-scope-label">' + escapeHtml(scopeLabel(entry.scope)) + '</span></div>' +
            '<h3>' + escapeHtml(entry.name_cn || entry.name) + '</h3>' +
            '<div class="skill-card-slug">' + escapeHtml(entry.name) + '</div></div></div>' +
            '<div class="skill-badges-row">' + modeBadge + versionBadge + reviewBadge + stateBadge + restrictedBadge + '</div>' +
            '<p>' + escapeHtml(entry.description || '（无说明）') + '</p>' +
            ((faulty || isRejectedReview) ? '<div class="skill-error-banner" role="alert">' +
                (isRejectedReview ? '已驳回：' : '未生效：') + escapeHtml(reasons.join('；') || entry.rejection_reason || '未通过审核') + '</div>' : '') +
            (restricted && !faulty ? '<div class="skill-restricted-notice">已拒绝部分权限，当前处于受限态。</div>' : '') +
            (entry.when_to_use && !faulty ? '<div class="skill-when">适用：' +
                escapeHtml(String(entry.when_to_use).slice(0, 88)) + '</div>' : '') +
            '<div class="skill-actions">' + actions.join('') + '</div>' +
            '</div>';
    }

    /* ---------------- 详情弹窗公共逻辑 ---------------- */

    function isEnLocale() {
        try { return global.localStorage.getItem('green_agent_locale') === 'en'; } catch (_) { return false; }
    }

    function fullscreenButtonHtml(isFs) {
        const en = isEnLocale();
        const label = isFs ? (en ? 'Exit Fullscreen' : '退出全屏') : (en ? 'Fullscreen' : '全屏');
        return '<button type="button" class="sm-modal-fullscreen-btn" data-role="toggle-fullscreen" aria-pressed="' + String(Boolean(isFs)) + '" title="' + label + '">' + (isFs ? '⤢ ' : '⛶ ') + label + '</button>';
    }

    function bindFullscreenToggle(overlay) {
        const btn = overlay && overlay.querySelector('[data-role="toggle-fullscreen"]');
        const modal = overlay && overlay.querySelector('.sm-detail-modal');
        if (!btn || !modal) return;
        btn.addEventListener('click', () => {
            const next = !modal.classList.contains('is-fullscreen');
            modal.classList.toggle('is-fullscreen', next);
            overlay.classList.toggle('is-fullscreen', next);
            btn.setAttribute('aria-pressed', String(next));
            const en = isEnLocale();
            const label = next ? (en ? 'Exit Fullscreen' : '退出全屏') : (en ? 'Fullscreen' : '全屏');
            btn.title = label;
            btn.textContent = (next ? '⤢ ' : '⛶ ') + label;
        });
    }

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

    function preview(promptText, opts) {
        const sample = String(promptText || '').trim();
        if (!sample) return;
        const options = (opts && typeof opts === 'object') ? opts : {};
        const fromPolicy = options.source === 'policy'
            || Boolean(document.querySelector('#policy-tab.active, .tab.active[data-tab="policy"]'));
        const closeLabel = options.closeLabel || (fromPolicy ? '返回资讯' : '返回市场');
        const trigger = detailTrigger || document.activeElement;
        closeDetail();
        detailTrigger = trigger;
        const overlay = document.createElement('div');
        overlay.className = 'auth-modal-overlay';
        overlay.id = 'skill-detail-overlay';
        overlay.innerHTML =
            '<div class="auth-modal-content skill-detail" role="dialog" aria-modal="true" aria-labelledby="skill-detail-title">' +
            '<h2 id="skill-detail-title">提问示例</h2>' +
            '<p class="skill-desc" data-role="sample"></p>' +
            '<p class="skill-meta">仅供参考，不会自动发送或记入你的资料。点击「去对话提问」将为你预填到输入框，确认后再发送。</p>' +
            '<div class="skill-actions"><button type="button" class="ghost" data-role="close"></button>' +
            '<button type="button" data-role="ask" title="▶ 立即在对话中试用（预填至输入框）">去对话提问</button></div></div>';
        overlay.querySelector('[data-role="sample"]').textContent = sample;
        overlay.querySelector('[data-role="close"]').textContent = closeLabel;
        overlay.onclick = event => { if (event.target === overlay) closeDetail(); };
        overlay.querySelector('[data-role="close"]').addEventListener('click', closeDetail);
        overlay.querySelector('[data-role="ask"]').addEventListener('click', () => {
            detailTrigger = null;
            closeDetail();
            if (typeof window.switchTab === 'function') {
                window.switchTab('chat');
            } else {
                document.querySelector('.tab[data-tab="chat"]')?.click();
            }
            const applyPrefill = () => {
                const input = document.getElementById('message-input');
                if (!input) return;
                input.value = sample;
                input.dispatchEvent(new Event('input', { bubbles: true }));
                input.focus();
                if (typeof input.setSelectionRange === 'function') {
                    input.setSelectionRange(sample.length, sample.length);
                }
            };
            if (typeof window.requestAnimationFrame === 'function') {
                window.requestAnimationFrame(applyPrefill);
            } else {
                applyPrefill();
            }
        });
        document.body.appendChild(overlay);
        document.addEventListener('keydown', detailKeydown);
        overlay.querySelector('[data-role="close"]').focus();
    }

    /* ---------------- 技能包四 Tab 详情页（图 5~8） ---------------- */

    function buildFallbackFourTabs(pack) {
        if (pack && pack.four_tabs && pack.four_tabs.workflow) return pack.four_tabs;
        const dag = (pack && pack.orchestration_dag) || {};
        const nodes = Array.isArray(dag.nodes) ? dag.nodes : [];
        const steps = nodes.map((n, idx) => ({
            step: idx + 1,
            step_name: n.label || n.id || ('步骤 ' + (idx + 1)),
            goal: n.locked ? '核心守卫阶段：强制执行真实数据与合规核验。' : '按需执行该阶段能力并输出结构化结果。',
            skills: [n.id || 'default'],
            human_checkpoint: { required: Boolean(n.locked && idx === 1), message: '请确认关键参数后再继续下一步' }
        }));
        return {
            pack_id: pack.pack_id,
            updated_at: '2027-01-01',
            workflow: {
                pack_id: pack.pack_id,
                version: pack.version || '1.0.0',
                simple_request_policy: { description: '简单请求可在不违反人工卡点的前提下快速响应。' },
                global_instructions: { objective: pack.description || '' },
                steps: steps,
                skill_routing_rule: { mode: 'explicit_confirm_on_ambiguity', load_on_demand: true }
            },
            global_requirements: {
                injection_mode: 'full_context',
                injection_label: '全量注入上下文 · 每个会话可见',
                platform: { title: '平台要求（官方维护）', content: '# 平台安全与合规红线\n- 严禁绕过人工确认卡点\n- 严禁越权调用未授权工具\n- 所有数据与引用须可核验' },
                business: { title: '业务要求', content: '# 业务跨阶段约定\n- ' + (pack.description || '按阶段输出可执行、可核查的低碳方案。') }
            },
            stage_specs: {
                injection_mode: 'directory_only',
                injection_label: '仅目录注入上下文 · 使用时按需加载',
                stages: steps.map((s, idx) => ({
                    stage_id: '0' + (idx + 1) + '-' + s.step_name,
                    title: s.step_name,
                    files: [{ path: 'stage_specs/0' + (idx + 1) + '/spec.md', name: 'spec.md', content: '# ' + s.step_name + '\n\n' + s.goal }]
                }))
            },
            mounted_skills: (pack.skills || []).map(s => ({
                id: s.id,
                name: s.id,
                name_cn: s.name_cn || s.id,
                version: s.version || '1.0.0',
                description: s.description || '该技能包挂载的原子能力。',
                role: s.role || 'critical',
                scope: 'builtin'
            }))
        };
    }

    function openPackDetail(pack) {
        if (!pack || pack.release_status === 'planned' || pack.status === 'planned') return;
        const trigger = document.activeElement;
        closeDetail();
        detailTrigger = trigger;
        const overlay = document.createElement('div');
        overlay.className = 'auth-modal-overlay';
        overlay.id = 'skill-detail-overlay';
        overlay.onclick = (event) => { if (event.target === overlay) closeDetail(); };

        const demoPrompt = packDemoPrompt(pack);
        const icon = categoryIcon(pack.domain, true, false);
        let fourTabs = buildFallbackFourTabs(pack);
        let hasOverride = Boolean(pack.has_user_override);
        let activeTab = 'workflow';
        let activeStepNum = (fourTabs.workflow.steps && fourTabs.workflow.steps[0]) ? fourTabs.workflow.steps[0].step : 1;
        let jsonCollapsed = global.innerWidth <= 560;
        let platformExpanded = true;
        let stageQuery = '';
        let stagePreviewMode = 'render';
        let currentStageFile = null;
        let currentStageRaw = '';

        // 4-Tab interactive edit states
        let editingWorkflow = false;
        let workflowDraft = '';
        let workflowJsonErr = '';
        let editingBusiness = false;
        let businessDraft = '';
        let editingStageFile = false;
        let stageDraft = '';
        let creatingStageForm = false;
        let newStageDir = '';
        let newStageFilename = 'spec.md';
        let newStageContent = '';
        let showSkillPicker = false;
        let skillPickerQuery = '';
        let packNotice = '';

        function resolveSkillMeta(slug) {
            const norm = normSlug(slug);
            return state.entries.find(e => e && e.kind !== 'domain_pack' && normSlug(e.name) === norm) || null;
        }

        function buildMountedPayload(list) {
            return (Array.isArray(list) ? list : []).map(sk => ({
                id: normSlug(sk.id || sk.slug || sk.name),
                name_cn: sk.name_cn || sk.name || sk.id,
                role: sk.role || 'critical',
                version: sk.version || '1.0.0'
            }));
        }

        function renderModal() {
            const wf = fourTabs.workflow || {};
            const steps = Array.isArray(wf.steps) ? wf.steps : [];
            const gr = fourTabs.global_requirements || {};
            const ss = fourTabs.stage_specs || {};
            const mounted = Array.isArray(fourTabs.mounted_skills) && fourTabs.mounted_skills.length
                ? fourTabs.mounted_skills : (pack.skills || []);

            const stepsHtml = steps.map(s => {
                const selected = s.step === activeStepNum;
                const cp = s.human_checkpoint && s.human_checkpoint.required;
                const skillChips = (Array.isArray(s.skills) ? s.skills : []).map(sk =>
                    '<span class="pack-step-skill-chip">' + escapeHtml(sk) + '</span>'
                ).join('');
                return '<button type="button" class="pack-step-card' + (selected ? ' is-selected' : '') + '" data-step-num="' + escapeHtml(s.step) + '">' +
                    '<div class="pack-step-top"><span class="pack-step-num">Step ' + escapeHtml(s.step) + ' · ' + escapeHtml(s.step_name || '') + '</span>' +
                    (cp ? '<span class="pack-step-checkpoint">✋ 人工确认卡点</span>' : '') + '</div>' +
                    '<div class="pack-step-goal">' + escapeHtml(s.goal || '') + '</div>' +
                    (skillChips ? '<div class="pack-step-skills">' + skillChips + '</div>' : '') +
                    '</button>';
            }).join('');

            const mountedHtml = mounted.map(sk => {
                const slug = normSlug(sk.id || sk.slug || sk.name);
                const marketEntry = resolveSkillMeta(slug);
                const skIcon = categoryIcon((marketEntry && marketEntry.category) || pack.domain, false, false);
                const title = (sk.name_cn && sk.name_cn !== slug ? sk.name_cn : '') || (marketEntry && marketEntry.name_cn) || sk.name || slug;
                const desc = (sk.description && sk.description !== '该技能包挂载的原子能力。' ? sk.description : '') ||
                    (marketEntry && marketEntry.description) || '已挂载的领域原子能力规范。';
                return '<div class="pack-mounted-card" data-mounted-slug="' + escapeHtml(slug) + '">' +
                    '<div class="skill-card-top"><div class="skill-card-icon ' + skIcon.cls + '" aria-hidden="true">' + skIcon.emoji + '</div>' +
                    '<div class="skill-card-title-wrap"><h4>' + escapeHtml(title) + '</h4>' +
                    '<div class="skill-card-slug">' + escapeHtml(slug) + '</div></div></div>' +
                    '<div class="skill-badges-row">' +
                    '<span class="skill-badge skill-badge-version">v' + escapeHtml(sk.version || (marketEntry && marketEntry.version) || '1.0.0') + '</span>' +
                    '<span class="skill-badge skill-badge-builtin">' + escapeHtml(scopeLabel(sk.scope || (marketEntry && marketEntry.scope) || 'builtin')) + '</span>' +
                    '<span class="skill-badge skill-badge-active">已挂载</span>' +
                    '</div>' +
                    '<p class="pack-mounted-desc">' + escapeHtml(desc) + '</p>' +
                    '<div class="pack-mounted-actions">' +
                    (marketEntry ? '<button type="button" class="ghost sm-pack-mini-btn" data-action="view-mounted-skill" data-skill-slug="' + escapeHtml(slug) + '">查看详情</button>' : '') +
                    '<button type="button" class="danger sm-pack-mini-btn" data-action="remove-mounted-skill" data-skill-slug="' + escapeHtml(slug) + '">移除</button>' +
                    '</div></div>';
            }).join('');

            const mountedSlugSet = new Set(mounted.map(sk => normSlug(sk.id || sk.slug || sk.name)));
            const pickerCandidates = showSkillPicker
                ? state.entries.filter(e => {
                    if (!e || e.kind === 'domain_pack') return false;
                    if (!skillPickerQuery) return true;
                    const q = skillPickerQuery.toLowerCase();
                    return String(e.name || '').toLowerCase().includes(q) ||
                        String(e.name_cn || '').toLowerCase().includes(q) ||
                        String(e.description || '').toLowerCase().includes(q);
                })
                : [];
            const pickerHtml = showSkillPicker
                ? '<div class="pack-skill-picker" data-role="skill-picker">' +
                  '<div class="pack-picker-head"><strong>选择要挂载到该技能包的技能</strong>' +
                  '<input type="search" class="ide-tree-search" data-role="skill-picker-search" placeholder="搜索原子技能或个人技能…" value="' + escapeHtml(skillPickerQuery) + '" />' +
                  '<button type="button" class="ghost sm-pack-mini-btn" data-action="close-skill-picker">关闭</button></div>' +
                  '<div class="pack-picker-list">' +
                  (pickerCandidates.length ? pickerCandidates.map(cand => {
                      const cslug = normSlug(cand.name);
                      const already = mountedSlugSet.has(cslug);
                      return '<div class="pack-picker-row"><div><div class="pack-picker-name">' + escapeHtml(cand.name_cn || cand.name) +
                          ' <span class="skill-card-slug">' + escapeHtml(cslug) + '</span></div>' +
                          '<div class="pack-picker-desc">' + escapeHtml(cand.description || '') + '</div></div>' +
                          '<button type="button" class="' + (already ? 'ghost' : 'sm-pack-primary-btn') + ' sm-pack-mini-btn" data-action="pick-mount-skill" data-skill-slug="' + escapeHtml(cslug) + '"' + (already ? ' disabled' : '') + '>' +
                          (already ? '已挂载' : '+ 挂载') + '</button></div>';
                  }).join('') : '<div class="pack-picker-empty">没有匹配的可挂载技能。</div>') +
                  '</div></div>'
                : '';

            const noticeHtml = packNotice
                ? '<div class="pack-edit-notice" role="status" data-role="pack-notice">' + escapeHtml(packNotice) + '</div>'
                : '';

            const showGovernanceStrips = ['personal-carbon-account-pack', 'green-policy-audit-pack', 'household-energy-pack'].includes(pack.pack_id);
            const showTravelStrip = pack.pack_id === 'low-carbon-travel-pack';
            const showBehaviorStrip = pack.pack_id === 'behavior-change-review-pack';
            const showSmartEnergyStrip = pack.pack_id === 'smart-home-energy-pack';
            const showConsumptionStrip = pack.pack_id === 'green-consumption-pack';
            const showDietStrip = pack.pack_id === 'low-carbon-diet-pack';
            const governanceStripHtml = showGovernanceStrips
                ? '<div class="pack-gov-strips" data-role="pack-governance-strips">' +
                  '<div class="pack-gov-card" data-role="factor-version-strip">' +
                  '<div class="pack-gov-row"><strong>⚡ 排放因子版本追溯</strong>' +
                  '<span class="skill-badge skill-badge-version">2024_v1 · 0.5089 kg CO₂/kWh</span>' +
                  '<span class="skill-badge skill-badge-builtin">来源：生态环境部</span>' +
                  '<span class="skill-badge skill-badge-active">历史账单已锁定</span>' +
                  '<button type="button" class="ghost sm-pack-mini-btn" data-action="toggle-factor-history" aria-expanded="false">查看版本历史</button></div>' +
                  '<div class="pack-gov-history" data-role="factor-history-box" hidden>版本演进链：<strong>0.5306</strong>（2023 原版）→ <strong>0.5302</strong>（2023 回算版）→ <strong>0.5089</strong>（2024 公布版）；CO₂ 与生命周期 CO₂e 分列不混加，历史账单永久锁定原版因子。</div></div>' +
                  '<div class="pack-gov-card" data-role="subsidy-3state-strip">' +
                  '<div class="pack-gov-row"><strong>🏛 2027 补贴政策三态口径</strong>' +
                  '<span class="gov-state-pill is-pending">补贴待核验（以官方审核为准）</span>' +
                  '<span class="gov-state-pill is-expired">已过期（移出可申请列表）</span>' +
                  '<span class="gov-state-pill is-regional">需满足地区条件（更新：2027-01-02）</span></div></div>' +
                  '<div class="pack-gov-card" data-role="adherence-3state-strip">' +
                  '<div class="pack-gov-row"><strong>📋 行为坚持率三态复盘</strong>' +
                  '<span class="adh-pill is-full">✓ 完整执行</span>' +
                  '<span class="adh-pill is-partial">◐ 部分执行</span>' +
                  '<span class="adh-pill is-noreply">○ 未回复</span></div>' +
                  '<div class="pack-gov-note">坚持率 = 完整执行 / 应执行项；未回复单列，不计入成功或失败</div></div>' +
                  '</div>'
                : (showTravelStrip
                    ? '<div class="pack-gov-strips" data-role="m3-travel-strip">' +
                      '<div class="pack-gov-card"><div class="pack-gov-row"><strong>🚄 门到门联程 5 节点视图</strong>' +
                      '<span class="adh-pill is-full">首程接驳 → 换乘节点 → 城际干线 → 换乘节点 → 末程接驳</span>' +
                      '<span class="skill-badge skill-badge-version">最小换乘缓冲 ≥ 15 min</span></div>' +
                      '<div class="pack-gov-row" style="margin-top:6px;"><span class="gov-state-pill is-pending">⚠ 暂未查到实时车次 · 请以 12306/官方为准</span>' +
                      '<span class="skill-badge skill-badge-builtin">三段碳排和与总碳排差 ≤ 0.02 kg</span></div>' +
                      '<div class="pack-gov-note">分段展示耗时、碳排与停检余量；时间倒挂或晚于停检自动拦截，返程独立求解不复制去程。</div></div></div>'
                    : (showBehaviorStrip
                        ? '<div class="pack-gov-strips" data-role="m3-behavior-strip">' +
                          '<div class="pack-gov-card"><div class="pack-gov-row"><strong>🔕 提醒状态四态条</strong>' +
                          '<span class="adh-pill is-full">标准</span>' +
                          '<span class="gov-state-pill is-regional">自动降频</span>' +
                          '<span class="gov-state-pill is-pending">免打扰冷却（48h）</span>' +
                          '<span class="adh-pill is-noreply">已暂停</span></div>' +
                          '<div class="pack-gov-row" style="margin-top:6px;"><strong>📋 三态复盘统计</strong>' +
                          '<span class="adh-pill is-full">✓ 完整执行</span>' +
                          '<span class="adh-pill is-partial">◐ 部分执行</span>' +
                          '<span class="adh-pill is-noreply">○ 未回复</span></div>' +
                          '<div class="pack-gov-note">坚持率 = 完整执行 / 应执行项；未回复单列不入分母，冷却/暂停期零推送，下周期建议须点「采纳建议」才生效。</div></div></div>'
                        : (showSmartEnergyStrip
                            ? '<div class="pack-gov-strips" data-role="m4-smart-energy-strip">' +
                              '<div class="pack-gov-card"><div class="pack-gov-row"><strong>🏠 Home Assistant / 电表四态</strong>' +
                              '<span class="adh-pill is-noreply">未接入</span>' +
                              '<span class="adh-pill is-full">只读已连接</span>' +
                              '<span class="gov-state-pill is-expired">设备已断连</span>' +
                              '<span class="gov-state-pill is-pending">部分数据缺失（绝不按 0 kW 混算）</span></div>' +
                              '<div class="pack-gov-row" style="margin-top:6px;"><strong>⚡ 24h 光伏/谷电分时充电建议</strong>' +
                              '<span class="skill-badge skill-badge-version">05:00–06:00 · 2 kW</span>' +
                              '<span class="skill-badge skill-badge-version">06:00–07:00 · 3 kW（PV 1 kW）</span>' +
                              '<span class="skill-badge skill-badge-active">≤ 7 kW 电表上限</span></div>' +
                              '<div class="pack-gov-note">只读建议模式，请在车机/家电 App 预约；严禁远程开关写入，家电换新同步核验 LCC 与隐含碳回本期。</div></div></div>'
                            : (showConsumptionStrip
                                ? '<div class="pack-gov-strips" data-role="m5-consumption-strip">' +
                                  '<div class="pack-gov-card"><div class="pack-gov-row"><strong>💻 绿色消费全生命周期区间（按使用年限摊销）</strong>' +
                                  '<span class="adh-pill is-full">维修 [30.00, 45.50] kgCO₂e/年</span>' +
                                  '<span class="gov-state-pill is-regional">二手 [36.50, 66.67] kgCO₂e/年（隐含碳 20%-30%）</span>' +
                                  '<span class="gov-state-pill is-expired">新品 [69.50, 104.75] kgCO₂e/年</span></div>' +
                                  '<div class="pack-gov-row" style="margin-top:6px;"><span class="gov-state-pill is-pending">按品类均值估算，非品牌官方核算</span>' +
                                  '<span class="skill-badge skill-badge-active">反漂绿护栏已启用</span></div>' +
                                  '<div class="pack-gov-note">二手严禁将制造隐含碳记为 0；严格拦截夸大环保宣称，并提示使用期用电不与家庭电费重复合并。</div></div></div>'
                                : (showDietStrip
                                    ? '<div class="pack-gov-strips" data-role="m5-diet-strip">' +
                                      '<div class="pack-gov-card"><div class="pack-gov-row"><strong>🥗 餐盘碳排拆解与每周 1–2 餐温和替换</strong>' +
                                      '<span class="adh-pill is-full">150g 牛肉盖饭 → 100g 鸡肉 + 100g 北豆腐</span>' +
                                      '<span class="skill-badge skill-badge-version">单餐减碳 [2.80, 6.25] kgCO₂e</span>' +
                                      '<span class="skill-badge skill-badge-active">蛋白 45.25g ≥ 37.61g 下限</span></div>' +
                                      '<div class="pack-gov-note" data-role="diet-medical-disclaimer">声明：本建议仅用于日常低碳饮食参考，不构成医学诊断、临床营养处方或药物替代建议；过敏原硬排除，全程温和无责备。</div></div></div>'
                                    : '')))));

            overlay.innerHTML =
                '<div class="auth-modal-content skill-detail sm-detail-modal pack-detail-modal" role="dialog" aria-modal="true" aria-labelledby="skill-detail-title">' +
                '<div class="sm-modal-header">' +
                '<div class="sm-modal-head-left">' +
                '<button type="button" class="sm-modal-back" data-role="close" aria-label="返回市场">← 返回</button>' +
                '<div class="skill-card-icon ' + icon.cls + '" aria-hidden="true">' + icon.emoji + '</div>' +
                '<div class="sm-modal-title-block"><div class="sm-modal-title-row">' +
                '<h2 id="skill-detail-title">' + escapeHtml(pack.name_cn || pack.pack_id) + '</h2>' +
                '<span class="skill-category">' + escapeHtml(categoryLabel(pack.domain)) + '</span>' +
                '<span class="skill-badge skill-badge-version">v' + escapeHtml(pack.version || '1.0.0') + '</span>' +
                (hasOverride ? '<span class="skill-badge skill-badge-active" data-role="pack-override-badge">个人已定制</span>' : '') +
                '</div><div class="sm-modal-sub">' +
                '<span>' + escapeHtml(pack.pack_id) + '</span><span>·</span>' +
                '<span>' + (hasOverride ? '用户隔离 CoW 覆盖生效中' : '官方默认配置 · 全部 4 Tab 可直接编辑') + '</span>' +
                '</div></div></div>' +
                '<div class="sm-modal-head-right">' +
                (hasOverride ? '<button type="button" class="ghost sm-pack-reset-btn" data-action="reset-pack">恢复官方默认</button>' : '') +
                fullscreenButtonHtml(overlay.classList.contains('is-fullscreen')) +
                '<button type="button" class="pack-modal-x" data-role="close" aria-label="关闭弹窗">✕</button></div>' +
                '</div>' +

                '<div class="sm-detail-tabs" role="tablist" aria-label="技能包详情标签">' +
                '<button type="button" class="sm-detail-tab' + (activeTab === 'workflow' ? ' active' : '') + '" role="tab" data-pack-tab="workflow" aria-selected="' + String(activeTab === 'workflow') + '">执行流程</button>' +
                '<button type="button" class="sm-detail-tab' + (activeTab === 'global' ? ' active' : '') + '" role="tab" data-pack-tab="global" aria-selected="' + String(activeTab === 'global') + '">全局要求</button>' +
                '<button type="button" class="sm-detail-tab' + (activeTab === 'stages' ? ' active' : '') + '" role="tab" data-pack-tab="stages" aria-selected="' + String(activeTab === 'stages') + '">阶段规范</button>' +
                '<button type="button" class="sm-detail-tab' + (activeTab === 'skills' ? ' active' : '') + '" role="tab" data-pack-tab="skills" aria-selected="' + String(activeTab === 'skills') + '">技能（' + mounted.length + '）</button>' +
                '</div>' +

                '<div class="sm-modal-body">' +
                noticeHtml +
                governanceStripHtml +
                // Tab 1: Workflow
                '<section class="sm-tab-panel" data-panel="workflow"' + (activeTab === 'workflow' ? '' : ' hidden') + '>' +
                '<div class="pack-workflow-split">' +
                '<div class="pack-json-card">' +
                '<div class="pack-json-head"><span>执行步骤配置（JSON）</span><div class="pack-json-head-actions">' +
                (editingWorkflow
                    ? '<button type="button" class="ghost" data-action="add-workflow-step">+ 添加步骤</button>' +
                      '<button type="button" class="sm-pack-primary-btn" data-action="save-workflow"' + (workflowJsonErr ? ' disabled' : '') + '>保存流程</button>' +
                      '<button type="button" class="ghost" data-action="cancel-workflow">取消</button>'
                    : '<button type="button" class="sm-pack-primary-btn" data-action="edit-workflow">编辑流程</button>' +
                      '<button type="button" data-action="toggle-json" aria-expanded="' + String(!jsonCollapsed) + '">' + (jsonCollapsed ? '展开 JSON' : '折叠 JSON') + '</button>' +
                      '<button type="button" data-action="copy-json">复制 JSON</button>') +
                '</div></div>' +
                (editingWorkflow
                    ? '<div class="pack-editor-status' + (workflowJsonErr ? ' is-error' : ' is-ok') + '" data-role="workflow-json-status">' +
                      (workflowJsonErr ? ('JSON 语法错误：' + escapeHtml(workflowJsonErr)) : '✓ JSON 语法有效，可保存并立即生效') + '</div>' +
                      '<textarea class="pack-code-editor" data-role="workflow-editor" rows="16" spellcheck="false">' + escapeHtml(workflowDraft) + '</textarea>'
                    : '<pre class="pack-json-pre"' + (jsonCollapsed ? ' hidden' : '') + ' tabindex="0"><code>' + renderHighlightedJson(wf, activeStepNum) + '</code></pre>') +
                '</div>' +
                '<div class="pack-steps-flow" role="list" aria-label="步骤与人工卡点流">' + stepsHtml + '</div>' +
                '</div></section>' +

                // Tab 2: Global Requirements
                '<section class="sm-tab-panel" data-panel="global"' + (activeTab === 'global' ? '' : ' hidden') + '>' +
                '<div class="pack-inject-bar"><span class="pack-inject-chip is-full" data-role="global-inject-chip">全量注入上下文 · 每个会话可见</span></div>' +
                '<div class="pack-req-card">' +
                '<button type="button" class="pack-req-head" data-action="toggle-platform-req" aria-expanded="' + String(platformExpanded) + '">' +
                '<span>' + escapeHtml((gr.platform && gr.platform.title) || '平台要求（官方维护）') + '</span><span>' + (platformExpanded ? '▾ 收起' : '▸ 展开') + '</span></button>' +
                '<div class="pack-req-body" data-role="platform-req-body"' + (platformExpanded ? '' : ' hidden') + '>' +
                renderMarkdown((gr.platform && gr.platform.content) || '') + '</div></div>' +
                '<div class="pack-req-card">' +
                '<div class="pack-req-head" style="cursor:default;"><span>' + escapeHtml((gr.business && gr.business.title) || '业务要求（跨阶段约定）') + '</span>' +
                '<div class="pack-req-actions">' +
                (editingBusiness
                    ? '<button type="button" class="sm-pack-primary-btn sm-pack-mini-btn" data-action="save-business">保存业务要求</button>' +
                      '<button type="button" class="ghost sm-pack-mini-btn" data-action="cancel-business">取消</button>'
                    : '<button type="button" class="sm-pack-primary-btn sm-pack-mini-btn" data-action="edit-business">编辑</button>') +
                '</div></div>' +
                '<div class="pack-req-body">' +
                (editingBusiness
                    ? '<textarea class="pack-md-editor" data-role="business-editor" rows="10">' + escapeHtml(businessDraft) + '</textarea>'
                    : renderMarkdown((gr.business && gr.business.content) || '')) +
                '</div></div>' +
                '</section>' +

                // Tab 3: Stage Specs
                '<section class="sm-tab-panel" data-panel="stages"' + (activeTab === 'stages' ? '' : ' hidden') + '>' +
                '<div class="pack-inject-bar"><span class="pack-inject-chip is-dir" data-role="stage-inject-chip">仅目录注入上下文 · 使用时按需加载</span></div>' +
                (creatingStageForm
                    ? '<div class="pack-stage-create-form" data-role="stage-create-form">' +
                      '<div class="pack-stage-create-row">' +
                      '<input type="text" data-role="new-stage-dir" placeholder="阶段目录名（如 05-复盘归档阶段）" value="' + escapeHtml(newStageDir) + '" />' +
                      '<input type="text" data-role="new-stage-file" placeholder="文件名（如 spec.md）" value="' + escapeHtml(newStageFilename) + '" />' +
                      '</div>' +
                      '<textarea class="pack-md-editor" data-role="new-stage-content" rows="5" placeholder="# 阶段规范标题&#10;&#10;- 写明本阶段约束与交接标准">' + escapeHtml(newStageContent) + '</textarea>' +
                      '<div class="pack-stage-create-actions">' +
                      '<button type="button" class="sm-pack-primary-btn sm-pack-mini-btn" data-action="confirm-create-stage">保存新建规范</button>' +
                      '<button type="button" class="ghost sm-pack-mini-btn" data-action="cancel-create-stage">取消</button>' +
                      '</div></div>'
                    : '') +
                '<div class="ide-browser">' +
                '<div class="ide-tree-pane" data-role="stage-tree-pane">' +
                '<button type="button" class="ide-mobile-tree-toggle" data-action="toggle-mobile-tree" aria-expanded="true"><span>阶段规范目录</span><span>▾</span></button>' +
                '<div class="ide-tree-head"><span>阶段目录树（' + (Array.isArray(ss.stages) ? ss.stages.length : 0) + '）</span>' +
                '<div class="pack-tree-head-btns">' +
                '<button type="button" class="ghost sm-pack-mini-btn" data-action="new-stage-dir">+ 新建目录</button>' +
                '<button type="button" class="sm-pack-primary-btn sm-pack-mini-btn" data-action="new-stage-file">+ 新建规范</button>' +
                '</div></div>' +
                '<input type="search" class="ide-tree-search" data-role="stage-search" placeholder="搜索阶段规范文件…" value="' + escapeHtml(stageQuery) + '" aria-label="搜索阶段规范文件" />' +
                '<nav class="ide-file-tree" role="tree" aria-label="阶段规范目录" data-role="stage-tree"></nav>' +
                '</div>' +
                '<div class="ide-preview-pane">' +
                '<div class="ide-preview-bar"><div><div class="ide-preview-path" data-role="stage-path">' + escapeHtml((currentStageFile && (currentStageFile.realPath || currentStageFile.path)) || '选择左侧规范文件') + '</div>' +
                '<div class="ide-preview-meta-sub" data-role="stage-meta">按需加载 · 支持在线编辑并保存至个人隔离覆盖层</div></div>' +
                '<div class="ide-preview-tools">' +
                (editingStageFile
                    ? '<button type="button" class="sm-pack-primary-btn" data-action="save-stage-file">保存规范</button>' +
                      '<button type="button" class="ghost" data-action="cancel-stage-file">取消</button>'
                    : '<button type="button" class="sm-pack-primary-btn" data-action="edit-stage-file">编辑</button>' +
                      '<button type="button" class="danger" data-action="delete-stage-file">删除</button>' +
                      '<button type="button" class="' + (stagePreviewMode === 'render' ? 'is-active' : '') + '" data-stage-mode="render">渲染视图</button>' +
                      '<button type="button" class="' + (stagePreviewMode === 'raw' ? 'is-active' : '') + '" data-stage-mode="raw">原文</button>' +
                      '<button type="button" data-action="copy-stage-file">复制文件内容</button>') +
                '</div></div>' +
                '<div class="ide-preview-body" data-role="stage-preview"></div>' +
                '</div></div></section>' +

                // Tab 4: Mounted Skills
                '<section class="sm-tab-panel" data-panel="skills"' + (activeTab === 'skills' ? '' : ' hidden') + '>' +
                '<div class="pack-skills-toolbar">' +
                '<span class="pack-skills-summary">当前共挂载 <strong>' + mounted.length + '</strong> 个原子技能，修改将实时同步至执行流程。</span>' +
                '<button type="button" class="sm-pack-primary-btn" data-action="open-skill-picker">+ 添加技能</button>' +
                '</div>' +
                pickerHtml +
                '<div class="pack-skills-grid">' + mountedHtml + '</div></section>' +
                '</div>' +

                '<div class="skill-actions sm-modal-footer">' +
                '<button type="button" class="pack-try-btn" data-role="try-pack">查看示例</button>' +
                '<button type="button" class="ghost" data-role="close">关闭</button>' +
                '</div></div>';

            // Bind tab switching
            overlay.querySelectorAll('[data-pack-tab]').forEach(btn => {
                btn.addEventListener('click', () => {
                    activeTab = btn.dataset.packTab;
                    renderModal();
                });
            });
            // Bind close & try-pack & fullscreen & reset
            bindFullscreenToggle(overlay);
            const fhBtn = overlay.querySelector('[data-action="toggle-factor-history"]');
            const fhBox = overlay.querySelector('[data-role="factor-history-box"]');
            if (fhBtn && fhBox) {
                fhBtn.addEventListener('click', () => {
                    const next = fhBox.hidden;
                    fhBox.hidden = !next;
                    fhBtn.setAttribute('aria-expanded', String(next));
                });
            }
            overlay.querySelectorAll('[data-role="close"]').forEach(btn => btn.addEventListener('click', closeDetail));
            const tryBtn = overlay.querySelector('[data-role="try-pack"]');
            if (tryBtn) tryBtn.addEventListener('click', () => preview(demoPrompt));
            const resetBtn = overlay.querySelector('[data-action="reset-pack"]');
            if (resetBtn) {
                resetBtn.addEventListener('click', async () => {
                    try {
                        const res = await api('/api/packs/user/reset', {
                            method: 'POST',
                            body: JSON.stringify({ pack_id: pack.pack_id })
                        });
                        if (res && res.four_tabs) fourTabs = res.four_tabs;
                        hasOverride = false;
                        editingWorkflow = false;
                        editingBusiness = false;
                        editingStageFile = false;
                        currentStageFile = null;
                        packNotice = '已恢复官方默认配置。';
                        renderModal();
                        loadSkillMarket({ keepDetail: true });
                    } catch (err) {
                        toast('恢复默认失败：' + err.message, 'error');
                    }
                });
            }

            // Tab 1 bindings
            const toggleJsonBtn = overlay.querySelector('[data-action="toggle-json"]');
            if (toggleJsonBtn) {
                toggleJsonBtn.addEventListener('click', () => { jsonCollapsed = !jsonCollapsed; renderModal(); });
            }
            const copyJsonBtn = overlay.querySelector('[data-action="copy-json"]');
            if (copyJsonBtn) {
                copyJsonBtn.addEventListener('click', () => copyPlainText(JSON.stringify(wf, null, 2), copyJsonBtn, '复制 JSON'));
            }
            const editWfBtn = overlay.querySelector('[data-action="edit-workflow"]');
            if (editWfBtn) {
                editWfBtn.addEventListener('click', () => {
                    editingWorkflow = true;
                    jsonCollapsed = false;
                    workflowDraft = JSON.stringify(wf, null, 2);
                    workflowJsonErr = '';
                    renderModal();
                });
            }
            const cancelWfBtn = overlay.querySelector('[data-action="cancel-workflow"]');
            if (cancelWfBtn) {
                cancelWfBtn.addEventListener('click', () => { editingWorkflow = false; workflowJsonErr = ''; renderModal(); });
            }
            const wfEditor = overlay.querySelector('[data-role="workflow-editor"]');
            if (wfEditor) {
                wfEditor.addEventListener('input', () => {
                    workflowDraft = wfEditor.value;
                    try {
                        const parsed = JSON.parse(workflowDraft);
                        workflowJsonErr = (parsed && Array.isArray(parsed.steps) && parsed.steps.length) ? '' : '必须包含非空 steps 数组';
                    } catch (e) {
                        workflowJsonErr = e.message || 'JSON 格式错误';
                    }
                    const stEl = overlay.querySelector('[data-role="workflow-json-status"]');
                    const saveBtn = overlay.querySelector('[data-action="save-workflow"]');
                    if (stEl) {
                        stEl.className = 'pack-editor-status ' + (workflowJsonErr ? 'is-error' : 'is-ok');
                        stEl.textContent = workflowJsonErr ? ('JSON 语法错误：' + workflowJsonErr) : '✓ JSON 语法有效，可保存并立即生效';
                    }
                    if (saveBtn) saveBtn.disabled = Boolean(workflowJsonErr);
                });
            }
            const addStepBtn = overlay.querySelector('[data-action="add-workflow-step"]');
            if (addStepBtn) {
                addStepBtn.addEventListener('click', () => {
                    try {
                        const parsed = JSON.parse(workflowDraft || JSON.stringify(wf));
                        const nextNum = (Array.isArray(parsed.steps) ? parsed.steps.length : 0) + 1;
                        parsed.steps = Array.isArray(parsed.steps) ? parsed.steps : [];
                        parsed.steps.push({
                            step: nextNum,
                            step_name: '自定义步骤 ' + nextNum,
                            goal: '补充本阶段目标与核验条件。',
                            skills: (mounted[0] ? [normSlug(mounted[0].id || mounted[0].name)] : ['low-carbon-travel']),
                            human_checkpoint: { required: false, message: '' }
                        });
                        workflowDraft = JSON.stringify(parsed, null, 2);
                        workflowJsonErr = '';
                        renderModal();
                    } catch (e) {
                        toast('请先修复当前 JSON 语法再添加步骤', 'error');
                    }
                });
            }
            const saveWfBtn = overlay.querySelector('[data-action="save-workflow"]');
            if (saveWfBtn) {
                saveWfBtn.addEventListener('click', async () => {
                    try {
                        const parsed = JSON.parse(workflowDraft);
                        const res = await api('/api/packs/user/workflow', {
                            method: 'POST',
                            body: JSON.stringify({ pack_id: pack.pack_id, workflow: parsed })
                        });
                        if (res && res.four_tabs) fourTabs = res.four_tabs;
                        hasOverride = true;
                        editingWorkflow = false;
                        packNotice = '已保存执行流程（仅对当前用户生效，运行时已加载最新配置）。';
                        renderModal();
                        loadSkillMarket({ keepDetail: true });
                    } catch (err) {
                        toast('保存流程失败：' + err.message, 'error');
                    }
                });
            }
            overlay.querySelectorAll('.pack-step-card').forEach(btn => {
                btn.addEventListener('click', () => { activeStepNum = Number(btn.dataset.stepNum); renderModal(); });
            });

            // Tab 2 bindings
            const platBtn = overlay.querySelector('[data-action="toggle-platform-req"]');
            if (platBtn) {
                platBtn.addEventListener('click', () => { platformExpanded = !platformExpanded; renderModal(); });
            }
            const editBizBtn = overlay.querySelector('[data-action="edit-business"]');
            if (editBizBtn) {
                editBizBtn.addEventListener('click', () => {
                    editingBusiness = true;
                    businessDraft = (gr.business && gr.business.content) || '';
                    renderModal();
                });
            }
            const cancelBizBtn = overlay.querySelector('[data-action="cancel-business"]');
            if (cancelBizBtn) {
                cancelBizBtn.addEventListener('click', () => { editingBusiness = false; renderModal(); });
            }
            const bizEditor = overlay.querySelector('[data-role="business-editor"]');
            if (bizEditor) {
                bizEditor.addEventListener('input', () => { businessDraft = bizEditor.value; });
            }
            const saveBizBtn = overlay.querySelector('[data-action="save-business"]');
            if (saveBizBtn) {
                saveBizBtn.addEventListener('click', async () => {
                    try {
                        const res = await api('/api/packs/user/business', {
                            method: 'POST',
                            body: JSON.stringify({ pack_id: pack.pack_id, content: businessDraft })
                        });
                        if (res && res.four_tabs) fourTabs = res.four_tabs;
                        hasOverride = true;
                        editingBusiness = false;
                        packNotice = '已保存全局业务要求。';
                        renderModal();
                        loadSkillMarket({ keepDetail: true });
                    } catch (err) {
                        toast('保存业务要求失败：' + err.message, 'error');
                    }
                });
            }

            // Tab 3 bindings (Stage tree + Markdown preview & editing)
            if (activeTab === 'stages') {
                const stageTreeEl = overlay.querySelector('[data-role="stage-tree"]');
                const stageSearchEl = overlay.querySelector('[data-role="stage-search"]');
                const stagePane = overlay.querySelector('[data-role="stage-tree-pane"]');
                const mobileToggle = overlay.querySelector('[data-action="toggle-mobile-tree"]');
                if (mobileToggle && stagePane) {
                    mobileToggle.addEventListener('click', () => {
                        const collapsed = stagePane.classList.toggle('is-mobile-collapsed');
                        mobileToggle.setAttribute('aria-expanded', String(!collapsed));
                    });
                }

                const newDirBtn = overlay.querySelector('[data-action="new-stage-dir"]');
                if (newDirBtn) {
                    newDirBtn.addEventListener('click', () => {
                        creatingStageForm = true;
                        const nextIdx = String((Array.isArray(ss.stages) ? ss.stages.length : 0) + 1).padStart(2, '0');
                        newStageDir = nextIdx + '-自定义阶段';
                        newStageFilename = 'spec.md';
                        newStageContent = '# ' + newStageDir + '\n\n- 请补充本阶段执行细则与检查项。\n';
                        renderModal();
                    });
                }
                const newFileBtn = overlay.querySelector('[data-action="new-stage-file"]');
                if (newFileBtn) {
                    newFileBtn.addEventListener('click', () => {
                        creatingStageForm = true;
                        const curDir = (currentStageFile && currentStageFile.stageDir) ||
                            ((ss.stages && ss.stages[0]) ? (ss.stages[0].stage_dir || ss.stages[0].title || ss.stages[0].stage_id) : '01-自定义阶段');
                        newStageDir = curDir;
                        newStageFilename = 'extra-rule.md';
                        newStageContent = '# 新增规范细则\n\n- 在此编写按需加载的阶段规范。\n';
                        renderModal();
                    });
                }
                const cancelCreateStageBtn = overlay.querySelector('[data-action="cancel-create-stage"]');
                if (cancelCreateStageBtn) {
                    cancelCreateStageBtn.addEventListener('click', () => { creatingStageForm = false; renderModal(); });
                }
                const confirmCreateStageBtn = overlay.querySelector('[data-action="confirm-create-stage"]');
                if (confirmCreateStageBtn) {
                    confirmCreateStageBtn.addEventListener('click', async () => {
                        const dirVal = (overlay.querySelector('[data-role="new-stage-dir"]')?.value || '').trim();
                        const fileVal = (overlay.querySelector('[data-role="new-stage-file"]')?.value || 'spec.md').trim();
                        const bodyVal = overlay.querySelector('[data-role="new-stage-content"]')?.value || '';
                        if (!dirVal) { toast('请填写阶段目录名', 'error'); return; }
                        try {
                            const res = await api('/api/packs/user/stage-file', {
                                method: 'POST',
                                body: JSON.stringify({ pack_id: pack.pack_id, stage_dir: dirVal, filename: fileVal, content: bodyVal })
                            });
                            if (res && res.four_tabs) fourTabs = res.four_tabs;
                            hasOverride = true;
                            creatingStageForm = false;
                            const fname = fileVal.endsWith('.md') ? fileVal : (fileVal + '.md');
                            currentStageFile = { stageDir: dirVal, name: fname, path: dirVal + '/' + fname, realPath: 'stage_specs/' + dirVal + '/' + fname };
                            currentStageRaw = bodyVal;
                            packNotice = '已创建并保存阶段规范：' + dirVal + '/' + fname;
                            renderModal();
                            loadSkillMarket({ keepDetail: true });
                        } catch (err) {
                            toast('创建阶段规范失败：' + err.message, 'error');
                        }
                    });
                }

                const flatFiles = [];
                (Array.isArray(ss.stages) ? ss.stages : []).forEach(st => {
                    const sdir = st.stage_dir || st.title || st.stage_id || 'stage';
                    (Array.isArray(st.files) ? st.files : []).forEach(f => {
                        const fname = f.name || String(f.path).split('/').pop();
                        flatFiles.push({
                            stageDir: sdir,
                            name: fname,
                            path: sdir + '/' + fname,
                            realPath: f.path,
                            content: f.content,
                            size: f.size
                        });
                    });
                });

                function paintStagePreview() {
                    const bodyEl = overlay.querySelector('[data-role="stage-preview"]');
                    const pathEl = overlay.querySelector('[data-role="stage-path"]');
                    if (!bodyEl) return;
                    if (pathEl && currentStageFile) pathEl.textContent = currentStageFile.realPath || currentStageFile.path;
                    if (editingStageFile) {
                        bodyEl.innerHTML = '<textarea class="pack-md-editor" data-role="stage-editor" rows="14">' + escapeHtml(stageDraft) + '</textarea>';
                        const ed = bodyEl.querySelector('[data-role="stage-editor"]');
                        if (ed) ed.addEventListener('input', () => { stageDraft = ed.value; });
                    } else if (stagePreviewMode === 'raw') {
                        bodyEl.innerHTML = '<pre class="ide-code-pre"><code>' + escapeHtml(currentStageRaw) + '</code></pre>';
                    } else {
                        bodyEl.innerHTML = renderMarkdown(currentStageRaw);
                    }
                }

                async function selectStageFile(file, btn) {
                    currentStageFile = file;
                    editingStageFile = false;
                    stageTreeEl.querySelectorAll('.ide-tree-file').forEach(b => {
                        b.classList.toggle('is-active', b === btn);
                        b.setAttribute('aria-selected', String(b === btn));
                    });
                    if (typeof file.content === 'string' && file.content) {
                        currentStageRaw = file.content;
                        paintStagePreview();
                        return;
                    }
                    const bodyEl = overlay.querySelector('[data-role="stage-preview"]');
                    if (bodyEl) bodyEl.innerHTML = '<p>加载中…</p>';
                    try {
                        const q = new URLSearchParams({ pack_id: pack.pack_id, path: file.realPath || file.path });
                        const doc = await api('/api/packs/file?' + q);
                        currentStageRaw = doc.content || '';
                    } catch (_) {
                        currentStageRaw = '# ' + (file.name || file.path) + '\n\n（未获取到文件内容）';
                    }
                    paintStagePreview();
                }

                const treeRoot = buildFileTree(flatFiles);
                const btnMap = renderIdeTree(stageTreeEl, treeRoot, selectStageFile, stageQuery);
                if (flatFiles.length) {
                    const target = currentStageFile
                        ? (flatFiles.find(f => f.path === currentStageFile.path || f.realPath === currentStageFile.realPath) || flatFiles[0])
                        : flatFiles[0];
                    const targetBtn = btnMap.get(target.path);
                    if (editingStageFile) {
                        if (targetBtn) {
                            targetBtn.classList.add('is-active');
                            targetBtn.setAttribute('aria-selected', 'true');
                        }
                        paintStagePreview();
                    } else if (targetBtn) {
                        selectStageFile(target, targetBtn);
                    }
                }

                if (stageSearchEl) {
                    stageSearchEl.addEventListener('input', () => {
                        stageQuery = stageSearchEl.value;
                        renderIdeTree(stageTreeEl, treeRoot, selectStageFile, stageQuery);
                    });
                }
                overlay.querySelectorAll('[data-stage-mode]').forEach(btn => {
                    btn.addEventListener('click', () => {
                        stagePreviewMode = btn.dataset.stageMode;
                        overlay.querySelectorAll('[data-stage-mode]').forEach(b => b.classList.toggle('is-active', b === btn));
                        paintStagePreview();
                    });
                });
                const copyStageBtn = overlay.querySelector('[data-action="copy-stage-file"]');
                if (copyStageBtn) {
                    copyStageBtn.addEventListener('click', () => copyPlainText(currentStageRaw, copyStageBtn, '复制文件内容'));
                }
                const editStageBtn = overlay.querySelector('[data-action="edit-stage-file"]');
                if (editStageBtn) {
                    editStageBtn.addEventListener('click', () => {
                        if (!currentStageFile) { toast('请先选择左侧规范文件', 'info'); return; }
                        editingStageFile = true;
                        stageDraft = currentStageRaw;
                        renderModal();
                    });
                }
                const cancelStageBtn = overlay.querySelector('[data-action="cancel-stage-file"]');
                if (cancelStageBtn) {
                    cancelStageBtn.addEventListener('click', () => { editingStageFile = false; renderModal(); });
                }
                const saveStageBtn = overlay.querySelector('[data-action="save-stage-file"]');
                if (saveStageBtn) {
                    saveStageBtn.addEventListener('click', async () => {
                        if (!currentStageFile) return;
                        try {
                            const res = await api('/api/packs/user/stage-file', {
                                method: 'POST',
                                body: JSON.stringify({
                                    pack_id: pack.pack_id,
                                    stage_dir: currentStageFile.stageDir,
                                    filename: currentStageFile.name,
                                    content: stageDraft
                                })
                            });
                            if (res && res.four_tabs) fourTabs = res.four_tabs;
                            hasOverride = true;
                            currentStageRaw = stageDraft;
                            editingStageFile = false;
                            packNotice = '已保存阶段规范：' + currentStageFile.path;
                            renderModal();
                            loadSkillMarket({ keepDetail: true });
                        } catch (err) {
                            toast('保存阶段规范失败：' + err.message, 'error');
                        }
                    });
                }
                const delStageBtn = overlay.querySelector('[data-action="delete-stage-file"]');
                if (delStageBtn) {
                    delStageBtn.addEventListener('click', async () => {
                        if (!currentStageFile) return;
                        try {
                            const res = await api('/api/packs/user/stage-delete', {
                                method: 'POST',
                                body: JSON.stringify({ pack_id: pack.pack_id, path: currentStageFile.realPath || currentStageFile.path })
                            });
                            if (res && res.four_tabs) fourTabs = res.four_tabs;
                            hasOverride = true;
                            currentStageFile = null;
                            currentStageRaw = '';
                            packNotice = '已删除所选阶段规范文件。';
                            renderModal();
                            loadSkillMarket({ keepDetail: true });
                        } catch (err) {
                            toast('删除阶段规范失败：' + err.message, 'error');
                        }
                    });
                }
            }

            // Tab 4 bindings (Mounted Skills add/remove/view detail)
            if (activeTab === 'skills') {
                const openPickerBtn = overlay.querySelector('[data-action="open-skill-picker"]');
                if (openPickerBtn) {
                    openPickerBtn.addEventListener('click', () => { showSkillPicker = !showSkillPicker; renderModal(); });
                }
                const closePickerBtn = overlay.querySelector('[data-action="close-skill-picker"]');
                if (closePickerBtn) {
                    closePickerBtn.addEventListener('click', () => { showSkillPicker = false; renderModal(); });
                }
                const pickerSearch = overlay.querySelector('[data-role="skill-picker-search"]');
                if (pickerSearch) {
                    pickerSearch.addEventListener('input', () => {
                        skillPickerQuery = pickerSearch.value;
                        renderModal();
                        const nextInput = overlay.querySelector('[data-role="skill-picker-search"]');
                        if (nextInput) { nextInput.focus(); nextInput.setSelectionRange(skillPickerQuery.length, skillPickerQuery.length); }
                    });
                }
                overlay.querySelectorAll('[data-action="pick-mount-skill"]').forEach(btn => {
                    btn.addEventListener('click', async () => {
                        const slug = btn.dataset.skillSlug;
                        const cand = resolveSkillMeta(slug);
                        const nextList = buildMountedPayload(mounted);
                        if (!nextList.some(x => x.id === slug)) {
                            nextList.push({
                                id: slug,
                                name_cn: (cand && cand.name_cn) || slug,
                                role: 'critical',
                                version: (cand && cand.version) || '1.0.0'
                            });
                        }
                        try {
                            const res = await api('/api/packs/user/skills', {
                                method: 'POST',
                                body: JSON.stringify({ pack_id: pack.pack_id, skills: nextList })
                            });
                            if (res && res.four_tabs) fourTabs = res.four_tabs;
                            hasOverride = true;
                            packNotice = '已挂载技能：' + slug;
                            renderModal();
                            loadSkillMarket({ keepDetail: true });
                        } catch (err) {
                            toast('挂载技能失败：' + err.message, 'error');
                        }
                    });
                });
                overlay.querySelectorAll('[data-action="remove-mounted-skill"]').forEach(btn => {
                    btn.addEventListener('click', async () => {
                        const slug = btn.dataset.skillSlug;
                        const nextList = buildMountedPayload(mounted).filter(x => x.id !== slug);
                        try {
                            const res = await api('/api/packs/user/skills', {
                                method: 'POST',
                                body: JSON.stringify({ pack_id: pack.pack_id, skills: nextList })
                            });
                            if (res && res.four_tabs) fourTabs = res.four_tabs;
                            hasOverride = true;
                            packNotice = '已移除挂载技能：' + slug;
                            renderModal();
                            loadSkillMarket({ keepDetail: true });
                        } catch (err) {
                            toast('移除技能失败：' + err.message, 'error');
                        }
                    });
                });
                overlay.querySelectorAll('[data-action="view-mounted-skill"]').forEach(btn => {
                    btn.addEventListener('click', () => {
                        const target = resolveSkillMeta(btn.dataset.skillSlug);
                        if (target) openDetail(target, 'files');
                    });
                });
            }
        }

        renderModal();
        document.body.appendChild(overlay);
        document.addEventListener('keydown', detailKeydown);
        (overlay.querySelector('[data-role="try-pack"]') || overlay.querySelector('[data-role="close"]')).focus({ preventScroll: true });

        // Hydrate full four_tabs from /api/packs/detail (supports both top-level four_tabs and pack.four_tabs)
        api('/api/packs/detail?pack_id=' + encodeURIComponent(pack.pack_id)).then(data => {
            if (!overlay.isConnected) return;
            const hydrated = (data && data.four_tabs && data.four_tabs.workflow)
                ? data.four_tabs
                : (data && data.pack && data.pack.four_tabs && data.pack.four_tabs.workflow
                    ? data.pack.four_tabs
                    : (data && data.pack && data.pack.workflow ? data.pack : null));
            if (hydrated) {
                fourTabs = hydrated;
                hasOverride = Boolean(data.has_user_override || (data.pack && data.pack.has_user_override));
                renderModal();
            }
        }).catch(() => {});
    }

    /* ---------------- 技能详情页（图 2 IDE 级目录树 + 版本切换器） ---------------- */

    function findSiblingVersions(entry) {
        const slug = normSlug(entry && entry.name);
        if (!slug) return [];
        const siblings = state.entries.filter(e => e && e.kind !== 'domain_pack' && normSlug(e.name) === slug);
        const seen = new Set();
        return siblings.filter(e => {
            const k = entryKey(e);
            if (seen.has(k)) return false;
            seen.add(k);
            return true;
        });
    }

    function openDetail(rawEntry, initialTab) {
        if (!rawEntry || typeof rawEntry !== 'object') return;
        if (rawEntry.kind === 'domain_pack') { openPackDetail(rawEntry); return; }

        let currentRaw = rawEntry;
        let activeTab = initialTab || 'overview';
        let fileCountLabel = '加载中…';
        let previewMode = 'render';
        let currentFileRaw = '';
        let currentFilePath = '';

        const trigger = document.activeElement;
        closeDetail();
        detailTrigger = trigger;
        const overlay = document.createElement('div');
        overlay.className = 'auth-modal-overlay';
        overlay.id = 'skill-detail-overlay';
        overlay.onclick = (event) => { if (event.target === overlay) closeDetail(); };

        function renderSkillModal() {
            const entry = effectiveEntry(currentRaw);
            const readonly = isReadonlyGuidance(entry);
            const faulty = isFaultyEntry(entry);
            const reasons = getErrorReasons(entry);
            const perms = readonly ? [] : strings(entry.permissions);
            const permMap = perms.length ? getPermissionMap(entry) : {};
            const denied = getDeniedPermissions(entry);
            const isBuiltin = entry.scope === 'builtin';
            const icon = categoryIcon(entry.category, false, readonly);
            const siblings = findSiblingVersions(entry);

            const statusText = faulty ? '准入拒绝 / 异常'
                : (isBuiltin ? '内置生效中'
                    : (entry.scope === 'installed' ? (entry.enabled ? '已启用' : '已停用') : (entry.installable ? '可安装' : '只读指导')));
            const trustText = isBuiltin ? '内置托管 · 0 权限'
                : (readonly ? '只读指导 · 无脚本'
                    : ((entry.gate === 'approved' ? '人工过审' : '待审') + ' · ' + perms.length + ' 项权限'));

            const switcherHtml = siblings.length > 1
                ? '<div class="sm-version-switcher" role="group" aria-label="切换版本与来源" data-role="version-switcher">' +
                  siblings.map((sib, idx) => {
                      const active = entryKey(sib) === entryKey(entry);
                      const label = (sib.scope === 'builtin' ? '内置' : '扩展') + ' v' + (sib.version || '-');
                      return '<button type="button" class="sm-ver-btn' + (active ? ' active' : '') +
                          '" data-sib-idx="' + idx + '" aria-pressed="' + String(active) + '">' + escapeHtml(label) + '</button>';
                  }).join('') + '</div>'
                : '';

            const rows = [];
            const addRow = (label, value) => {
                if (value === undefined || value === null || value === '') return;
                rows.push('<dt>' + escapeHtml(label) + '</dt><dd>' + escapeHtml(value) + '</dd>');
            };
            addRow('标识', entry.name);
            addRow('版本', entry.version);
            addRow('来源', scopeLabel(entry.scope));
            addRow('执行模式', readonly ? '只读指导（无脚本/无工具调用）' : '可执行技能');
            addRow('实际生效', faulty ? '未生效（' + reasons.join('；') + '）' : (entry.effective_active === false ? '未生效' : '生效中'));
            addRow('依赖工具', readonly ? '无' : strings(entry.tools).join('、'));
            if (!readonly) addRow('申请权限', perms.join('、') || '无');
            addRow('触发短语', entry.when_to_use);
            addRow('安装源', entry.source);
            addRow('校验和', entry.checksum);

            let securityBlock = '';
            if (faulty) {
                securityBlock = '<div class="skill-error-banner" role="alert"><strong>准入校验未通过 / 运行异常</strong><br/>原因：' +
                    escapeHtml(reasons.join('；')) + '。已阻止生效，可重试、回退或移除该扩展。</div>';
            } else if (readonly) {
                securityBlock = '<div class="skill-readonly-notice" data-role="readonly-notice"><strong>只读指导技能</strong>：仅提供规范与方法说明，无脚本执行、无工具调用，无需权限授权。</div>';
            } else if (perms.length) {
                const checksHtml = perms.map(p => {
                    const checked = permMap[p] !== false;
                    return '<label class="skill-perm-item"><input type="checkbox" data-perm="' + escapeHtml(p) + '"' +
                        (checked ? ' checked' : '') + ' /><span>' + escapeHtml(p) + '</span></label>';
                }).join('');
                securityBlock =
                    '<fieldset class="skill-perm-checklist" data-role="perm-checklist"><legend>逐项权限授权（可执行技能）</legend>' +
                    checksHtml +
                    '<div class="skill-restricted-notice" data-role="restricted-notice"' + (denied.length ? '' : ' hidden') + '>' +
                    '<span class="skill-badge skill-badge-restricted" data-state="restricted">受限态</span> ' +
                    '已拒绝部分权限（<span data-role="denied-list">' + escapeHtml(denied.join('、')) + '</span>），该技能将处于受限态，相关能力不可调用。</div>' +
                    '</fieldset>';
            }

            const actions = ['<button type="button" class="ghost" data-role="close">关闭</button>'];
            if (faulty) {
                actions.push('<button type="button" class="ghost" data-role="try-skill" disabled aria-disabled="true">不可试用</button>');
                actions.push('<button type="button" class="ghost" data-role="retry">重试</button>');
                actions.push('<button type="button" class="ghost" data-role="rollback">回退</button>');
                actions.push('<button type="button" class="danger" data-role="uninstall">移除</button>');
            } else if (entry.scope === 'installed') {
                actions.push('<button type="button" class="ghost" data-role="toggle" data-enabled="' +
                    (entry.enabled ? '1' : '0') + '">' + (entry.enabled ? '禁用' : '启用') + '</button>');
                actions.push('<button type="button" class="danger" data-role="uninstall">卸载</button>');
            } else if (!readonly && entry.installable) {
                actions.push('<button type="button" data-role="install">安装</button>');
            }

            overlay.innerHTML =
                '<div class="auth-modal-content skill-detail sm-detail-modal" role="dialog" aria-modal="true" aria-labelledby="skill-detail-title" data-active-scope="' + escapeHtml(entry.scope || '') + '" data-active-version="' + escapeHtml(entry.version || '') + '">' +
                '<div class="sm-modal-header">' +
                '<div class="sm-modal-head-left">' +
                '<div class="skill-card-icon ' + icon.cls + '" aria-hidden="true">' + icon.emoji + '</div>' +
                '<div class="sm-modal-title-block"><div class="sm-modal-title-row">' +
                '<h2 id="skill-detail-title">' + escapeHtml(entry.name_cn || entry.name) + '</h2>' +
                '<span class="skill-category">' + escapeHtml(categoryLabel(entry.category)) + '</span>' +
                '<span class="skill-badge skill-badge-version" data-role="detail-version-badge">v' + escapeHtml(entry.version || '-') + '</span>' +
                '<span class="skill-badge ' + (isBuiltin ? 'skill-badge-builtin' : (readonly ? 'skill-badge-readonly' : 'skill-badge-executable')) + '" data-role="detail-scope-badge">' +
                (isBuiltin ? '内置 · 只读' : (readonly ? '只读指导' : '扩展 · 可执行')) + '</span>' +
                '</div><div class="sm-modal-sub"><span>' + escapeHtml(entry.name) + '</span><span>·</span><span>' + escapeHtml(entry.source || scopeLabel(entry.scope)) + '</span></div></div></div>' +
                '<div class="sm-modal-head-right">' + switcherHtml +
                fullscreenButtonHtml(overlay.classList.contains('is-fullscreen')) +
                '<button type="button" class="pack-modal-x" data-role="close" aria-label="关闭弹窗">✕</button></div>' +
                '</div>' +

                '<div class="sm-stat-grid">' +
                '<div class="sm-stat-card"><div class="sm-stat-label">当前状态</div><div class="sm-stat-value">' + escapeHtml(statusText) + '</div></div>' +
                '<div class="sm-stat-card"><div class="sm-stat-label">版本号</div><div class="sm-stat-value">v' + escapeHtml(entry.version || '-') + '</div></div>' +
                '<div class="sm-stat-card"><div class="sm-stat-label">信任层级 / 权限</div><div class="sm-stat-value">' + escapeHtml(trustText) + '</div></div>' +
                '<div class="sm-stat-card"><div class="sm-stat-label">文件数</div><div class="sm-stat-value" data-role="stat-file-count">' + escapeHtml(fileCountLabel) + '</div></div>' +
                '</div>' +

                '<div class="sm-detail-tabs" role="tablist" aria-label="技能详情标签">' +
                '<button type="button" class="sm-detail-tab' + (activeTab === 'overview' ? ' active' : '') + '" role="tab" data-detail-tab="overview" aria-selected="' + String(activeTab === 'overview') + '">概览</button>' +
                '<button type="button" class="sm-detail-tab' + (activeTab === 'files' ? ' active' : '') + '" role="tab" data-detail-tab="files" aria-selected="' + String(activeTab === 'files') + '">文件</button>' +
                '<button type="button" class="sm-detail-tab' + (activeTab === 'security' ? ' active' : '') + '" role="tab" data-detail-tab="security" aria-selected="' + String(activeTab === 'security') + '">安全与权限</button>' +
                '</div>' +

                '<div class="sm-modal-body">' +
                // Overview Tab
                '<section class="sm-tab-panel" data-panel="overview"' + (activeTab === 'overview' ? '' : ' hidden') + '>' +
                '<div class="skill-desc">' + escapeHtml(entry.description || '（无说明）') + '</div>' +
                securityBlock +
                '<dl>' + rows.join('') + '</dl>' +
                '</section>' +

                // Files Tab (IDE Tree + Markdown Renderer)
                '<section class="sm-tab-panel skill-files" data-panel="files"' + (activeTab === 'files' ? '' : ' hidden') + ' aria-label="技能包文件">' +
                '<div class="skill-file-origins" style="margin-bottom:8px;"></div>' +
                '<p class="skill-file-status" role="status" style="margin:0 0 8px;font-size:12px;color:#5b7269;">正在读取文件目录…</p>' +
                '<div class="ide-browser">' +
                '<div class="ide-tree-pane" data-role="skill-tree-pane">' +
                '<button type="button" class="ide-mobile-tree-toggle" data-action="toggle-mobile-tree" aria-expanded="true"><span>文件目录树</span><span>▾</span></button>' +
                '<div class="ide-tree-head"><span>目录结构</span><span data-role="tree-file-total">—</span></div>' +
                '<nav class="ide-file-tree skill-file-tree" role="tree" aria-label="文件目录"></nav>' +
                '</div>' +
                '<div class="ide-preview-pane">' +
                '<div class="ide-preview-bar"><div><div class="ide-preview-path" data-role="file-path">选择左侧文件</div><div class="ide-preview-meta-sub skill-file-meta"></div></div>' +
                '<div class="ide-preview-tools">' +
                '<button type="button" class="' + (previewMode === 'render' ? 'is-active' : '') + '" data-preview-mode="render">渲染视图</button>' +
                '<button type="button" class="' + (previewMode === 'raw' ? 'is-active' : '') + '" data-preview-mode="raw">原文</button>' +
                '<button type="button" data-action="copy-file">复制文件内容</button>' +
                '</div></div>' +
                '<div class="ide-preview-body" data-role="file-preview-body"><pre class="ide-code-pre"><code></code></pre></div>' +
                '</div></div></section>' +

                // Security Tab
                '<section class="sm-tab-panel" data-panel="security"' + (activeTab === 'security' ? '' : ' hidden') + '>' +
                '<div class="skill-readonly-notice"><strong>安全门禁与溯源信息</strong><br/>审核门禁：' +
                escapeHtml(entry.gate || 'approved') + ' · 执行模式：' + escapeHtml(readonly ? '只读指导' : '可执行技能') +
                ' · 校验和：' + escapeHtml(entry.checksum || '宿主内置校验') + '</div>' +
                '<dl>' + rows.join('') + '</dl>' +
                '</section>' +
                '</div>' +

                '<div class="skill-actions sm-modal-footer">' + actions.join('') + '</div>' +
                '</div>';

            // Bind version switcher & fullscreen
            bindFullscreenToggle(overlay);
            overlay.querySelectorAll('.sm-ver-btn').forEach(btn => {
                btn.addEventListener('click', () => {
                    const sib = siblings[Number(btn.dataset.sibIdx)];
                    if (!sib) return;
                    currentRaw = sib;
                    fileCountLabel = '加载中…';
                    renderSkillModal();
                });
            });

            // Bind detail tabs
            overlay.querySelectorAll('[data-detail-tab]').forEach(btn => {
                btn.addEventListener('click', () => {
                    activeTab = btn.dataset.detailTab;
                    overlay.querySelectorAll('[data-detail-tab]').forEach(t => {
                        const isAct = t.dataset.detailTab === activeTab;
                        t.classList.toggle('active', isAct);
                        t.setAttribute('aria-selected', String(isAct));
                    });
                    overlay.querySelectorAll('.sm-tab-panel').forEach(p => {
                        p.hidden = p.dataset.panel !== activeTab;
                    });
                });
            });

            // Bind permission checkboxes
            overlay.querySelectorAll('input[type="checkbox"][data-perm]').forEach(box => {
                box.addEventListener('change', () => {
                    const map = getPermissionMap(entry);
                    map[box.dataset.perm] = box.checked;
                    const nowDenied = getDeniedPermissions(entry);
                    const notice = overlay.querySelector('[data-role="restricted-notice"]');
                    const deniedList = overlay.querySelector('[data-role="denied-list"]');
                    if (deniedList) deniedList.textContent = nowDenied.join('、');
                    if (notice) notice.hidden = nowDenied.length === 0;
                    renderGrid();
                });
            });

            // Bind preview mode & copy
            overlay.querySelectorAll('[data-preview-mode]').forEach(btn => {
                btn.addEventListener('click', () => {
                    previewMode = btn.dataset.previewMode;
                    overlay.querySelectorAll('[data-preview-mode]').forEach(b => b.classList.toggle('is-active', b === btn));
                    paintSkillFileBody(overlay, currentFilePath, currentFileRaw, previewMode);
                });
            });
            const copyFileBtn = overlay.querySelector('[data-action="copy-file"]');
            if (copyFileBtn) {
                copyFileBtn.addEventListener('click', () => copyPlainText(currentFileRaw, copyFileBtn, '复制文件内容'));
            }
            const mobileTreeBtn = overlay.querySelector('[data-action="toggle-mobile-tree"]');
            const treePane = overlay.querySelector('[data-role="skill-tree-pane"]');
            if (mobileTreeBtn && treePane) {
                mobileTreeBtn.addEventListener('click', () => {
                    const collapsed = treePane.classList.toggle('is-mobile-collapsed');
                    mobileTreeBtn.setAttribute('aria-expanded', String(!collapsed));
                });
            }

            // Bind footer actions
            overlay.querySelectorAll('button[data-role]').forEach(button => {
                button.addEventListener('click', async () => {
                    const role = button.dataset.role;
                    if (button.disabled) return;
                    closeDetail();
                    if (role === 'install') installSkill(entry.source, entry.name);
                    else if (role === 'uninstall') uninstallSkill(entry.name);
                    else if (role === 'toggle') toggleSkill(entry.name, button.dataset.enabled === '1');
                    else if (role === 'retry') retrySkill(entry.name);
                    else if (role === 'rollback') rollbackSkill(entry.name);
                });
            });

            browseFiles(overlay, entry, null, (filePath, content) => {
                currentFilePath = filePath;
                currentFileRaw = content;
                paintSkillFileBody(overlay, filePath, content, previewMode);
            }, (count) => {
                fileCountLabel = count + ' 个文件';
                const stat = overlay.querySelector('[data-role="stat-file-count"]');
                if (stat) stat.textContent = fileCountLabel;
                const tot = overlay.querySelector('[data-role="tree-file-total"]');
                if (tot) tot.textContent = count + ' 项';
            });
        }

        renderSkillModal();
        document.body.appendChild(overlay);
        document.addEventListener('keydown', detailKeydown);
        overlay.querySelector('[data-role="close"]').focus({ preventScroll: true });
    }

    function paintSkillFileBody(overlay, filePath, content, mode) {
        const body = overlay.querySelector('[data-role="file-preview-body"]');
        if (!body) return;
        const isMd = String(filePath || '').toLowerCase().endsWith('.md');
        if (isMd && mode === 'render') {
            body.innerHTML = renderMarkdown(content);
        } else {
            body.innerHTML = '<pre class="ide-code-pre" tabindex="0"><code>' + escapeHtml(content) + '</code></pre>';
        }
    }

    async function browseFiles(overlay, entry, originId, onFileLoaded, onCount) {
        const section = overlay.querySelector('.skill-files');
        if (!section) return;
        const token = global.localStorage.getItem('green_agent_session_id');
        const seq = (section._sequence || 0) + 1; section._sequence = seq;
        const current = () => overlay.isConnected && section._sequence === seq && token === global.localStorage.getItem('green_agent_session_id');
        const status = section.querySelector('.skill-file-status');
        const tree = section.querySelector('.skill-file-tree');
        const meta = section.querySelector('.skill-file-meta');
        const pathEl = section.querySelector('[data-role="file-path"]');
        const originBox = section.querySelector('.skill-file-origins');
        tree.replaceChildren(); meta.textContent = ''; status.textContent = '正在读取文件目录…';
        if (!entry.entry_id) { status.textContent = '当前目录版本尚未提供文件浏览标识，请刷新页面。'; return; }
        try {
            const params = new URLSearchParams({ entry_id: entry.entry_id });
            if (originId) params.set('origin_id', originId);
            const payload = await api('/api/skills/files?' + params);
            if (!current()) return;
            originBox.replaceChildren();
            (Array.isArray(payload.origins) ? payload.origins : []).forEach(origin => {
                const button = document.createElement('button'); button.type = 'button'; button.className = 'ghost';
                button.textContent = origin.label || origin.name || '来源';
                button.setAttribute('aria-pressed', String(origin.origin_id === payload.origin_id));
                button.addEventListener('click', () => browseFiles(overlay, entry, origin.origin_id, onFileLoaded, onCount));
                originBox.appendChild(button);
            });
            if (payload.available === false) {
                status.textContent = payload.reason || '此来源没有可浏览的本地快照。';
                if (typeof onCount === 'function') onCount(0);
                return;
            }
            const files = Array.isArray(payload.files) ? payload.files : [];
            if (typeof onCount === 'function') onCount(files.length);
            status.textContent = files.length ? '只读浏览 · v' + (payload.version || '-') + (payload.truncated ? ' · 目录达到显示上限' : '') : '当前技能包没有可浏览的文件。';
            let selection = 0;
            async function previewFile(file, button) {
                const mine = ++selection;
                tree.querySelectorAll('.ide-tree-file').forEach(b => {
                    b.classList.toggle('is-active', b === button);
                    b.setAttribute('aria-selected', String(b === button));
                });
                if (pathEl) pathEl.textContent = file.path || '';
                meta.textContent = '读取中…';
                if (!file.previewable) {
                    if (typeof onFileLoaded === 'function') onFileLoaded(file.path, file.reason || '此文件不提供文本预览。');
                    meta.textContent = file.size + ' 字节';
                    return;
                }
                try {
                    const args = new URLSearchParams({ entry_id: entry.entry_id, origin_id: payload.origin_id, path: file.path, sha256: file.sha256 });
                    const data = await api('/api/skills/file?' + args);
                    if (!current() || mine !== selection) return;
                    meta.textContent = data.size + ' 字节 · SHA-256 ' + String(data.sha256 || '').slice(0, 12);
                    if (typeof onFileLoaded === 'function') onFileLoaded(data.path || file.path, typeof data.content === 'string' ? data.content : '');
                } catch (error) {
                    if (current() && mine === selection && typeof onFileLoaded === 'function') {
                        onFileLoaded(file.path, error.message);
                    }
                }
            }
            const rootNode = buildFileTree(files);
            const btnMap = renderIdeTree(tree, rootNode, previewFile, '');
            const initial = files.find(f => f.path === 'SKILL.md' && f.previewable) || files.find(f => f.previewable);
            if (initial && btnMap.get(initial.path)) previewFile(initial, btnMap.get(initial.path));
        } catch (error) {
            if (current()) status.textContent = '文件目录读取失败：' + error.message;
        }
    }

    /* ---------------- 市场加载与变更操作 ---------------- */

    async function loadSkillMarket(opts) {
        const grid = document.getElementById('skill-grid');
        if (!grid) return;
        const loadKey = `${state.scope}::${state.query}`;
        if (state.loading && state.lastLoadKey === loadKey) return;
        state.lastLoadKey = loadKey;
        const sequence = ++state.sequence;
        const token = global.localStorage.getItem('green_agent_session_id');
        if (!(opts && opts.keepDetail)) closeDetail();
        state.loading = true;
        grid.innerHTML = '<p class="market-empty">加载中…</p>';
        try {
            const params = new URLSearchParams();
            if (state.query) params.set('q', state.query);
            if (state.scope) params.set('scope', state.scope);
            const payload = await api('/api/skills?' + params.toString());
            if (sequence !== state.sequence || token !== global.localStorage.getItem('green_agent_session_id')) return;
            const skills = Array.isArray(payload.skills) ? payload.skills.filter(item => item && typeof item.name === 'string') : [];
            const packs = Array.isArray(payload.packs) ? payload.packs.filter(item => item && typeof item.pack_id === 'string') : [];
            state.packs = packs;
            if (state.scope === 'pack') {
                state.entries = packs;
            } else if (state.scope === 'all') {
                state.entries = packs.concat(skills);
            } else {
                state.entries = skills;
            }
            renderCategories();
            renderGrid();
        } catch (error) {
            if (sequence !== state.sequence || token !== global.localStorage.getItem('green_agent_session_id')) return;
            state.entries = [];
            const count = document.getElementById('skill-count');
            if (count) count.textContent = '—';
            const categories = document.getElementById('skill-categories');
            if (categories) categories.innerHTML = '';
            grid.innerHTML = error.httpStatus === 401 ?
                '<div class="market-empty market-login-state"><strong>登录后查看技能目录</strong><p>登录后可查看审核通过的技能、版本和使用方式。</p><button type="button" class="market-reset" data-market-login>登录或注册</button></div>' :
                '<p class="market-empty">技能目录加载失败：' + escapeHtml(error.message) + '</p>';
        } finally {
            if (sequence === state.sequence) state.loading = false;
        }
    }

    async function installSkill(source, fallbackName) {
        if (!source) { toast('请填写安装来源', 'info'); return; }
        toast('正在安装…', 'info');
        try {
            const payload = await api('/api/skills/install', {
                method: 'POST',
                body: JSON.stringify({ source: source })
            });
            const verdict = evaluateMutationResponse(payload, fallbackName || source);
            const name = verdict.name || fallbackName || source;
            if (!verdict.ok) {
                state.faulty[name] = {
                    admission_status: verdict.status,
                    error_reason: verdict.reasons,
                    enabled: false,
                    effective_active: false
                };
                toast('安装未生效（' + name + '）：' + verdict.reasons.join('；'), 'error');
            } else {
                delete state.faulty[name];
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
            delete state.faulty[name];
            toast('已移除 ' + name, 'success');
            await loadSkillMarket();
        } catch (error) {
            toast('卸载失败：' + error.message, 'error');
        }
    }

    async function retrySkill(name) {
        if (!name) return;
        toast('正在重试 ' + name + '…', 'info');
        try {
            const payload = await api('/api/skills/update', {
                method: 'POST',
                body: JSON.stringify({ name: name })
            });
            const verdict = evaluateMutationResponse(payload, name);
            if (!verdict.ok) {
                state.faulty[name] = {
                    admission_status: verdict.status,
                    error_reason: verdict.reasons,
                    enabled: false,
                    effective_active: false
                };
                toast('重试未通过（' + name + '）：' + verdict.reasons.join('；'), 'error');
            } else {
                delete state.faulty[name];
                toast('已恢复并启用 ' + name, 'success');
            }
            await loadSkillMarket();
        } catch (error) {
            toast('重试失败：' + error.message, 'error');
        }
    }

    async function rollbackSkill(name) {
        if (!name) return;
        try {
            await api('/api/skills/rollback', {
                method: 'POST',
                body: JSON.stringify({ name: name })
            });
            delete state.faulty[name];
            toast('已回退 ' + name + '（不影响内置技能）', 'success');
            await loadSkillMarket();
        } catch (error) {
            toast('回退失败：' + error.message, 'error');
        }
    }

    async function toggleSkill(name, enabled) {
        try {
            const payload = await api('/api/skills/toggle', {
                method: 'POST',
                body: JSON.stringify({ name: name, enabled: !enabled })
            });
            const verdict = evaluateMutationResponse(payload, name);
            if (!verdict.ok) {
                state.faulty[name] = {
                    admission_status: verdict.status,
                    error_reason: verdict.reasons,
                    enabled: false,
                    effective_active: false
                };
                toast('操作未生效（' + name + '）：' + verdict.reasons.join('；'), 'error');
            } else {
                delete state.faulty[name];
                toast((enabled ? '已禁用 ' : '已启用 ') + name, 'success');
            }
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
            toast('技能自检：' + (broken.length ? broken.length + ' 个异常' : '全部正常') +
                (warned.length ? '，' + warned.length + ' 个有提醒' : ''), broken.length ? 'error' : 'success');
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

    function setView(view) {
        if (!['discover', 'installed', 'mine', 'packs'].includes(view)) view = 'discover';
        state.view = view;
        const bar = document.getElementById('skill-views');
        if (bar) {
            bar.querySelectorAll('button[data-view]').forEach(btn => {
                const active = btn.dataset.view === view;
                btn.classList.toggle('active', active);
                btn.setAttribute('aria-selected', String(active));
            });
        }
        renderCategories();
        renderGrid();
    }

    function bind() {
        const grid = document.getElementById('skill-grid');
        if (grid && grid.dataset.marketBound) return;
        const views = document.getElementById('skill-views');
        if (views && !views.dataset.marketBound) {
            views.dataset.marketBound = '1';
            views.addEventListener('click', event => {
                const btn = event.target.closest('button[data-view]');
                if (!btn) return;
                setView(btn.dataset.view);
            });
        }
        const layoutToggle = document.getElementById('skill-layout-toggle');
        if (layoutToggle && !layoutToggle.dataset.marketBound) {
            layoutToggle.dataset.marketBound = '1';
            layoutToggle.addEventListener('click', event => {
                const btn = event.target.closest('button[data-layout]');
                if (!btn) return;
                state.layout = btn.dataset.layout === 'list' ? 'list' : 'grid';
                layoutToggle.querySelectorAll('button[data-layout]').forEach(b => {
                    const active = b.dataset.layout === state.layout;
                    b.classList.toggle('active', active);
                    b.setAttribute('aria-pressed', String(active));
                });
                renderGrid();
            });
        }
        if (grid && !grid.dataset.marketBound) {
            grid.dataset.marketBound = '1';
            grid.addEventListener('keydown', event => {
                if (event.target.matches('.skill-card') && (event.key === 'Enter' || event.key === ' ')) {
                    event.preventDefault(); openDetail(state.entries[Number(event.target.dataset.entryIndex)]);
                }
            });
            grid.addEventListener('click', (event) => {
                if (event.target.closest('[data-market-login]')) {
                    if (typeof global.showAuthModal === 'function') global.showAuthModal('login');
                    return;
                }
                if (event.target.closest('[data-market-reset]')) {
                    state.category = 'all'; state.scope = 'all'; state.query = '';
                    setView('discover');
                    const search = document.getElementById('skill-search');
                    const scope = document.getElementById('skill-scope');
                    if (search) search.value = '';
                    if (scope) scope.value = 'all';
                    loadSkillMarket();
                    return;
                }
                const button = event.target.closest('button[data-action]');
                if (button) {
                    if (button.disabled) return;
                    const action = button.dataset.action;
                    if (action === 'install') {
                        const card = button.closest('.skill-card');
                        const entry = card ? state.entries[Number(card.dataset.entryIndex)] : null;
                        if (entry && !isReadonlyGuidance(entry) && strings(entry.permissions).length > 0) {
                            openDetail(entry);
                        } else {
                            installSkill(button.dataset.source, entry && entry.name);
                        }
                    }
                    else if (action === 'uninstall') uninstallSkill(button.dataset.name);
                    else if (action === 'user-uninstall' || action === 'user-readd') {
                        const wantInstalled = action === 'user-readd';
                        api('/api/skills/user/visibility', {
                            method: 'POST',
                            body: JSON.stringify({ slug: button.dataset.name, installed: wantInstalled })
                        }).then(() => {
                            toast((wantInstalled ? '已重新加入 ' : '已卸载 ') + button.dataset.name, 'success');
                            loadSkillMarket();
                        }).catch(err => toast('操作失败：' + err.message, 'error'));
                    }
                    else if (action === 'toggle') toggleSkill(button.dataset.name, button.dataset.enabled === '1');
                    else if (action === 'retry') retrySkill(button.dataset.name);
                    else if (action === 'rollback') rollbackSkill(button.dataset.name);
                    else if (action === 'try-pack') preview(button.dataset.prompt);
                    else if (action === 'detail') {
                        const entry = state.entries[Number(button.closest('.skill-card').dataset.entryIndex)];
                        if (entry) openDetail(entry);
                    }
                    return;
                }
                const card = event.target.closest('.skill-card');
                if (card) {
                    const entry = state.entries[Number(card.dataset.entryIndex)];
                    if (entry) openDetail(entry);
                }
            });
        }
        const categories = document.getElementById('skill-categories');
        if (categories && !categories.dataset.marketBound) {
            categories.dataset.marketBound = '1';
            categories.addEventListener('click', event => {
                const chip = event.target.closest('button[data-category]');
                if (!chip) return;
                state.category = chip.dataset.category;
                renderCategories();
                renderGrid();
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
        const createSkillBtn = document.getElementById('skill-create-btn');
        if (createSkillBtn && !createSkillBtn.dataset.marketBound) {
            createSkillBtn.dataset.marketBound = '1';
            createSkillBtn.addEventListener('click', openCreateSkillModal);
        }
        const createPackBtn = document.getElementById('pack-create-btn');
        if (createPackBtn && !createPackBtn.dataset.marketBound) {
            createPackBtn.dataset.marketBound = '1';
            createPackBtn.addEventListener('click', openCreatePackModal);
        }
        const devToggle = document.getElementById('skill-dev-toggle');
        if (devToggle && !devToggle.dataset.marketBound) {
            devToggle.dataset.marketBound = '1';
            devToggle.addEventListener('click', () => {
                state.devMode = !state.devMode;
                devToggle.setAttribute('aria-pressed', String(state.devMode));
                devToggle.classList.toggle('active', state.devMode);
                const docBtn = document.getElementById('skill-doctor');
                if (docBtn) docBtn.hidden = !state.devMode;
                renderCategories();
                renderGrid();
            });
        }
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

    function renderOrchestrationBanner(container, payload) {
        if (!container || !payload) return;
        const candidates = Array.isArray(payload.candidates) ? payload.candidates : [];
        let active = payload.active || candidates[0] || null;
        const granted = new Set(Array.isArray(payload.granted_keys) ? payload.granted_keys : []);
        const replan = payload.replan || null;

        function paint() {
            const switchHtml = candidates.length > 1
                ? '<div class="skill-switcher" role="group" aria-label="多技能切换">' +
                  '<span class="skill-active-label" data-active-source="' + escapeHtml((active && active.source_label) || '') + '">' +
                  '当前技能：' + escapeHtml((active && (active.label || active.name)) || '') +
                  (active && active.source_label ? '（' + escapeHtml(active.source_label) + '）' : '') + '</span>' +
                  candidates.map((c, idx) => {
                      const isCur = active && active.key === c.key;
                      return '<button type="button" class="ghost' + (isCur ? ' active' : '') +
                          '" data-action="switch-active-skill" data-cand-index="' + idx +
                          '" aria-pressed="' + String(Boolean(isCur)) + '">' +
                          escapeHtml(c.label || c.name) + ' · ' + escapeHtml(c.source_label || '') + '</button>';
                  }).join('') +
                  '<span class="skill-auth-hint" data-role="auth-hint">' +
                  (active && active.requires_auth && !granted.has(active.key) ? '需要逐项授权' : '已授权，无需重复授权') +
                  '</span></div>'
                : '';
            const degradedHtml = replan && replan.status === 'degraded_clarify'
                ? '<div class="skill-error-banner skill-replan-banner" role="alert" data-role="replan-banner">' +
                  '<div><strong>已保留上一可用方案</strong>：' + escapeHtml(replan.preserved_summary || '前序方案') +
                  '。阻断原因：' + escapeHtml(replan.failure_reason || '重规划未取得新候选') + '</div>' +
                  '<div class="skill-actions">' +
                  '<button type="button" class="ghost" data-action="replan-retry">手动重试</button>' +
                  '<button type="button" class="ghost" data-action="replan-switch">改用其他技能</button>' +
                  '</div></div>'
                : '';
            container.innerHTML = switchHtml + degradedHtml;
            container.querySelectorAll('[data-action="switch-active-skill"]').forEach(btn => {
                btn.addEventListener('click', () => {
                    const next = candidates[Number(btn.dataset.candIndex)];
                    if (!next) return;
                    active = next;
                    paint();
                });
            });
        }
        paint();
    }

    function openCreateSkillModal() {
        const trigger = document.activeElement;
        closeDetail();
        detailTrigger = trigger;
        const overlay = document.createElement('div');
        overlay.className = 'auth-modal-overlay';
        overlay.id = 'skill-detail-overlay';
        overlay.onclick = ev => { if (ev.target === overlay) closeDetail(); };
        overlay.innerHTML =
            '<div class="auth-modal-content skill-detail sm-detail-modal" role="dialog" aria-modal="true" aria-labelledby="skill-detail-title">' +
            '<div class="sm-modal-header"><div class="sm-modal-title-block"><h2 id="skill-detail-title">新建个人技能 / .zip 导入</h2>' +
            '<div class="sm-modal-sub">保存在你的个人隔离空间，不影响官方内置技能；运行期强制禁脚本。</div></div>' +
            '<div class="sm-modal-head-right">' + fullscreenButtonHtml(false) +
            '<button type="button" class="pack-modal-x" data-role="close" aria-label="关闭弹窗">✕</button></div></div>' +
            '<div class="sm-modal-body" style="display:flex;flex-direction:column;gap:10px;">' +
            '<label style="font-size:12.5px;font-weight:600;">技能名称<input type="text" id="us-name" placeholder="例如：校园骑行通勤助手" style="width:100%;margin-top:4px;padding:8px 10px;border:1px solid #cbdcd3;border-radius:9px;"/></label>' +
            '<label style="font-size:12.5px;font-weight:600;">Slug 标识（小写字母/数字/连字符）<input type="text" id="us-slug" placeholder="例如：campus-bike-commute" style="width:100%;margin-top:4px;padding:8px 10px;border:1px solid #cbdcd3;border-radius:9px;"/></label>' +
            '<label style="font-size:12.5px;font-weight:600;">一句话描述<input type="text" id="us-desc" placeholder="简述适用场景与边界" style="width:100%;margin-top:4px;padding:8px 10px;border:1px solid #cbdcd3;border-radius:9px;"/></label>' +
            '<label style="font-size:12.5px;font-weight:600;">SKILL.md 正文（留空自动生成标准模板）<textarea id="us-md" rows="5" style="width:100%;margin-top:4px;padding:8px 10px;border:1px solid #cbdcd3;border-radius:9px;font-family:monospace;font-size:12px;"></textarea></label>' +
            '<div style="padding:10px;border:1px dashed #9ed4b6;border-radius:10px;background:#f4faf7;">' +
            '<strong style="font-size:12.5px;color:#0f5c45;">或上传 .zip 技能包导入/更新（防 Zip Slip · 严禁脚本）</strong>' +
            '<input type="file" id="us-zip" accept=".zip" style="display:block;margin-top:6px;font-size:12px;"/></div>' +
            '</div>' +
            '<div class="skill-actions sm-modal-footer">' +
            '<button type="button" class="ghost" data-role="close">取消</button>' +
            '<button type="button" class="sm-btn-primary" id="us-submit">创建并保存</button>' +
            '</div></div>';
        bindFullscreenToggle(overlay);
        overlay.querySelectorAll('[data-role="close"]').forEach(b => b.addEventListener('click', closeDetail));
        overlay.querySelector('#us-submit').addEventListener('click', async () => {
            const slug = overlay.querySelector('#us-slug').value.trim();
            const name_cn = overlay.querySelector('#us-name').value.trim();
            const description = overlay.querySelector('#us-desc').value.trim();
            const skill_md = overlay.querySelector('#us-md').value;
            const zipInput = overlay.querySelector('#us-zip');
            try {
                if (zipInput && zipInput.files && zipInput.files[0]) {
                    const buf = await zipInput.files[0].arrayBuffer();
                    const bytes = new Uint8Array(buf);
                    let bin = '';
                    bytes.forEach(b => { bin += String.fromCharCode(b); });
                    await api('/api/skills/user/upload-zip', {
                        method: 'POST',
                        body: JSON.stringify({ slug, name_cn, zip_base64: btoa(bin) })
                    });
                    toast('已通过 .zip 导入个人技能 ' + slug, 'success');
                } else {
                    await api('/api/skills/user/create', {
                        method: 'POST',
                        body: JSON.stringify({ slug, name_cn, description, skill_md })
                    });
                    toast('已创建个人技能 ' + (name_cn || slug), 'success');
                }
                closeDetail();
                await loadSkillMarket();
            } catch (err) {
                toast('保存失败：' + err.message, 'error');
            }
        });
        document.body.appendChild(overlay);
        document.addEventListener('keydown', detailKeydown);
        overlay.querySelector('#us-name').focus();
    }

    function openCreatePackModal() {
        const trigger = document.activeElement;
        closeDetail();
        detailTrigger = trigger;
        const overlay = document.createElement('div');
        overlay.className = 'auth-modal-overlay';
        overlay.id = 'skill-detail-overlay';
        overlay.onclick = ev => { if (ev.target === overlay) closeDetail(); };
        overlay.innerHTML =
            '<div class="auth-modal-content skill-detail sm-detail-modal" role="dialog" aria-modal="true" aria-labelledby="skill-detail-title">' +
            '<div class="sm-modal-header"><div class="sm-modal-title-block"><h2 id="skill-detail-title">新建 / 复制个人编排技能包</h2>' +
            '<div class="sm-modal-sub">支持独立编辑流程 JSON、业务要求、阶段规范与挂载技能；平台要求官方只读。</div></div>' +
            '<div class="sm-modal-head-right">' + fullscreenButtonHtml(false) +
            '<button type="button" class="pack-modal-x" data-role="close" aria-label="关闭弹窗">✕</button></div></div>' +
            '<div class="sm-modal-body" style="display:flex;flex-direction:column;gap:10px;">' +
            '<label style="font-size:12.5px;font-weight:600;">技能包名称<input type="text" id="up-name" placeholder="例如：周末绿色出游个人包" style="width:100%;margin-top:4px;padding:8px 10px;border:1px solid #cbdcd3;border-radius:9px;"/></label>' +
            '<label style="font-size:12.5px;font-weight:600;">Pack ID（小写字母/数字/连字符）<input type="text" id="up-id" placeholder="例如：my-weekend-travel-pack" style="width:100%;margin-top:4px;padding:8px 10px;border:1px solid #cbdcd3;border-radius:9px;"/></label>' +
            '<label style="font-size:12.5px;font-weight:600;">从官方编排包复制（可选）<select id="up-clone" style="width:100%;margin-top:4px;padding:8px 10px;border:1px solid #cbdcd3;border-radius:9px;"><option value="">从空白模板新建</option><option value="low-carbon-travel-pack">复制：绿色低碳出行全能包</option><option value="household-energy-pack">复制：个性化家庭节能全能包</option></select></label>' +
            '</div>' +
            '<div class="skill-actions sm-modal-footer">' +
            '<button type="button" class="ghost" data-role="close">取消</button>' +
            '<button type="button" class="sm-btn-primary" id="up-submit">创建技能包</button>' +
            '</div></div>';
        bindFullscreenToggle(overlay);
        overlay.querySelectorAll('[data-role="close"]').forEach(b => b.addEventListener('click', closeDetail));
        overlay.querySelector('#up-submit').addEventListener('click', async () => {
            const pack_id = overlay.querySelector('#up-id').value.trim();
            const name_cn = overlay.querySelector('#up-name').value.trim();
            const clone_from = overlay.querySelector('#up-clone').value || null;
            try {
                await api('/api/packs/user/create', {
                    method: 'POST',
                    body: JSON.stringify({ pack_id, name_cn, clone_from })
                });
                toast('已创建个人技能包 ' + (name_cn || pack_id), 'success');
                closeDetail();
                await loadSkillMarket();
            } catch (err) {
                toast('创建失败：' + err.message, 'error');
            }
        });
        document.body.appendChild(overlay);
        document.addEventListener('keydown', detailKeydown);
        overlay.querySelector('#up-name').focus();
    }

    global.SkillMarket = {
        preview,
        load: loadSkillMarket,
        setView: setView,
        install: installSkill,
        uninstall: uninstallSkill,
        toggle: toggleSkill,
        retry: retrySkill,
        rollback: rollbackSkill,
        doctor: runDoctor,
        refresh: refreshCatalog,
        openDetail: openDetail,
        openCreateSkillModal: openCreateSkillModal,
        openCreatePackModal: openCreatePackModal,
        closeDetail: closeDetail,
        renderOrchestrationBanner: renderOrchestrationBanner,
        bind: bind
    };

    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', bind);
    } else {
        bind();
    }
})(window);
