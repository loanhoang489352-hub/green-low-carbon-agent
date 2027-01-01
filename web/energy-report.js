/* Deterministic household report preview from the validated chat projection. */
(function (root, factory) {
    'use strict';
    var api = factory();
    if (typeof module === 'object' && module.exports) module.exports = api;
    else root.EnergyReport = api;
})(typeof globalThis !== 'undefined' ? globalThis : this, function () {
    'use strict';
    var MAX_BYTES = 256 * 1024;
    var MAX_TEXT = 1500;
    function plain(value) {
        if (typeof value !== 'string' && typeof value !== 'number') return '';
        var s = String(value);
        return s.length > MAX_TEXT ? s.slice(0, MAX_TEXT) + '…（内容已缩略）' : s;
    }
    function escape(value) {
        return plain(value).replace(/[&<>"']/g, function (c) {
            return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c];
        });
    }
    function object(value) { return value && typeof value === 'object' && !Array.isArray(value) ? value : {}; }
    function list(value) { return Array.isArray(value) ? value : []; }
    function build(input) {
        var data = object(input && input.tool_result || input);
        var energy = object(data.energy);
        if (data.request_kind !== 'energy' || energy.schema_version !== 1 || !object(energy.variants).recommended)
            throw new Error('没有可预览的家庭节能结构化方案。');
        var variants = object(energy.variants);
        var names = ['recommended', 'easy', 'money', 'carbon'].filter(function (key) { return !!variants[key]; });
        var labelMap = { recommended: '本轮主推', easy: '少折腾优先', money: '省钱优先', carbon: '减碳优先' };
        var tabs = names.map(function (key, i) {
            return '<input class="vtab-radio" type="radio" name="vtab" id="vt-' + key + '"' + (i === 0 ? ' checked' : '') + '>' +
                '<label class="vtab-label" for="vt-' + key + '">' + escape(labelMap[key] || key) + '</label>';
        }).join('');
        var tabRules = names.map(function (key) {
            return '#vt-' + key + ':checked~.vtab-panels #panel-' + key + '{display:block}' +
                '#vt-' + key + ':checked+label{background:#174b39;color:#fff;border-color:#174b39}';
        }).join('');
        var rows = names.map(function (key) {
            var variant = object(variants[key]);
            var actions = list(variant.actions).slice(0, 3).map(function (item, index) {
                var action = object(item);
                return '<li><span class="number">' + (index + 1) + '</span><div><h3>' + escape(action.title || '行动待确认') +
                    '</h3><p>' + escape(action.description || '') + '</p>' +
                    '<div class="estimate">' + escape(action.estimate_label || '节省量待核实') + '</div>' +
                    (action.fit_reason ? '<p class="why">适用原因：' + escape(action.fit_reason) + '</p>' : '') +
                    (action.source_ref ? '<p class="source">来源：' + escape(action.source_ref) + '</p>' : '') +
                    (list(action.missing_information).length ? '<p class="source">估算尚需：' + list(action.missing_information).slice(0, 8).map(escape).join('、') + '</p>' : '') +
                    '</div></li>';
            }).join('');
            return '<section class="variant" id="panel-' + key + '" data-variant="' + key + '"><div class="section-top"><span>' + (key === 'recommended' ? '本轮选择 · 软降权保留可行池' : '多目标比较方案') +
                '</span><h2>' + escape(variant.title || '家庭行动') + '</h2></div><p class="variant-lead">' +
                escape(variant.description || '') + '</p>' +
                (actions ? '<ol class="actions">' + actions + '</ol>' : '<p class="empty">当前资料不足，未形成可展示的行动。</p>') +
                (variant.rationale ? '<p class="rationale">' + escape(variant.rationale) + '</p>' : '') +
                (variant.distinction_note ? '<p class="note">' + escape(variant.distinction_note) + '</p>' : '') + '</section>';
        }).join('');
        var title = plain(energy.title || '家庭节能行动方案');
        var css = '*{box-sizing:border-box}body{margin:0;background:#f7faf6;color:#18352e;font:14px/1.7 -apple-system,BlinkMacSystemFont,"Segoe UI","Microsoft YaHei",sans-serif}main{max-width:1020px;margin:auto;padding:28px 34px 40px}.brand{color:#397257;font-size:11px;letter-spacing:.14em;font-weight:700}.hero{margin:16px 0 20px;border-bottom:1px solid #d8e5d8;padding-bottom:18px}.hero h1{font-size:clamp(24px,3.6vw,36px);line-height:1.25;letter-spacing:-.03em;margin:8px 0}.hero p{color:#5c7266;max-width:720px;margin:4px 0}.scope{background:#e8f0e7;border-radius:10px;padding:11px 14px;color:#3c654f;font-size:12px;margin-bottom:14px}.vtab-wrap{display:flex;flex-wrap:wrap;gap:8px;align-items:center}.vtab-radio{position:absolute;opacity:0;pointer-events:none}.vtab-label{cursor:pointer;padding:7px 14px;border-radius:999px;border:1px solid #bfd5c6;background:#fff;color:#1d543e;font-size:12.5px;font-weight:600;transition:all .15s}.vtab-panels{width:100%}.vtab-panels .variant{display:none}' + tabRules + '.variant{background:#fff;border:1px solid #dce7dc;border-radius:16px;padding:22px;margin-top:14px;break-inside:avoid}.section-top span{color:#3b7854;font-size:10px;letter-spacing:.14em;font-weight:700}.variant h2{font-size:20px;margin:5px 0 0}.variant-lead{color:#667d6e;margin:8px 0 18px}.actions{list-style:none;padding:0;margin:0}.actions li{display:grid;grid-template-columns:27px minmax(0,1fr);gap:12px;border-top:1px solid #e8eee7;padding:15px 0}.number{display:grid;place-items:center;width:24px;height:24px;border-radius:8px;background:#e1eddf;color:#236844;font-size:12px;font-weight:700}.actions h3{font-size:15px;margin:0 0 5px}.actions p{margin:4px 0;color:#5c7165;overflow-wrap:anywhere}.estimate{color:#17654e;font-weight:650;margin:7px 0}.actions .source,.actions .why{font-size:12px}.rationale,.note,.empty{font-size:12px;color:#65786b;margin:14px 0 0;overflow-wrap:anywhere}.footer{border-top:1px solid #d8e5d8;margin-top:24px;padding-top:14px;font-size:11px;color:#788c7e}@media(max-width:600px){main{padding:18px 14px}.variant{padding:16px}}@media print{body{background:white}main{max-width:none;padding:0}.vtab-panels .variant{display:block!important;break-inside:avoid}}';
        var html = '<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'unsafe-inline\'; base-uri \'none\'; form-action \'none\'"><meta name="referrer" content="no-referrer"><title>' + escape(title) + '</title><style>' + css + '</style></head><body><main><div class="brand">GREEN AGENT · HOUSEHOLD INTERACTIVE PLAN</div><header class="hero"><h1>' + escape(title) + '</h1><p>' + escape(energy.basis || '按本轮已确认信息筛选行动。') + '</p></header><div class="scope">可点击下方方案标签即时对比不同目标重心；完整归档报告另含四维偏好调音台、本地峰谷/国补测算器、TTM五阶段与 If-Then 日历提醒。</div><div class="vtab-wrap">' + tabs + '<div class="vtab-panels">' + rows + '</div></div><footer class="footer">' + escape(energy.estimate_note || '估算不是实测或保证收益。') + ' · 零脚本沙箱隔离预览</footer></main></body></html>';
        if (new TextEncoder().encode(html).length > MAX_BYTES) throw new Error('报告预览超过大小限制。');
        return {html: html, title: title, variantCount: names.length};
    }
    var UI_CSS = '.energy-report{margin:18px 0;border:1px solid #cddfd3;border-radius:16px;overflow:hidden;background:#f7faf6}.energy-report-toolbar{padding:12px 16px;display:flex;align-items:center;flex-wrap:wrap;gap:8px;background:#eff5ed}.energy-report-toolbar strong{margin-right:auto;color:#184d39;font-size:14px}.energy-report button,.energy-report a.report-open{cursor:pointer;min-height:36px;padding:6px 12px;border:1px solid #bbd3c2;border-radius:9px;background:white;color:#14624c;font-size:12px;text-decoration:none;display:inline-flex;align-items:center}.energy-report a.report-open{background:#174b39;border-color:#174b39;color:white}.energy-report iframe{display:block;width:100%;height:420px;border:0;background:#f7faf6}.energy-report-status{padding:8px 16px;margin:0;font-size:11px;color:#657c6e}.energy-report-dialog{border:1px solid #cddfd3;border-radius:17px;padding:0;width:min(1050px,96vw);max-width:none;height:92vh;max-height:96vh;background:#f7faf6}.energy-report-dialog::backdrop{background:#153d32a8}.energy-report-dialog iframe{height:calc(92vh - 68px)}@media(max-width:500px){.energy-report-toolbar strong{width:100%}.energy-report iframe{height:430px}.energy-report-dialog{width:98vw;height:95vh;border-radius:10px}.energy-report-dialog iframe{height:calc(95vh - 108px)}}';
    function frame(doc, html) {
        var node = doc.createElement('iframe'); node.title = '家庭节能方案摘要预览';
        node.setAttribute('sandbox', ''); node.setAttribute('referrerpolicy', 'no-referrer'); node.srcdoc = html;
        return node;
    }
    function openPreviewDialog(input, opener) {
        var report;
        try { report = build(input); } catch (_) { return false; }
        var doc = (opener && opener.ownerDocument) || document;
        if (!doc.getElementById('energy-report-ui-style')) {
            var style = doc.createElement('style'); style.id = 'energy-report-ui-style'; style.textContent = UI_CSS; doc.head.appendChild(style);
        }
        var existing = doc.querySelector('dialog.energy-report-dialog');
        if (existing) { try { existing.close(); existing.remove(); } catch (_) {} }
        var dialog = doc.createElement('dialog');
        dialog.className = 'energy-report energy-report-dialog';
        dialog.setAttribute('aria-label', '完整阅读家庭节能方案摘要');
        var header = doc.createElement('div'); header.className = 'energy-report-toolbar';
        var title = doc.createElement('strong'); title.textContent = report.title || '家庭节能方案摘要'; header.appendChild(title);
        var exit = doc.createElement('button'); exit.type = 'button'; exit.textContent = '关闭';
        function close() { if (dialog) { try { dialog.close(); } catch (_) {} dialog.remove(); dialog = null; } }
        exit.addEventListener('click', close);
        header.appendChild(exit);
        dialog.addEventListener('close', function () { if (opener && typeof opener.focus === 'function') opener.focus(); });
        dialog.addEventListener('cancel', function (event) { event.preventDefault(); close(); });
        dialog.append(header, frame(doc, report.html));
        doc.body.appendChild(dialog);
        if (typeof dialog.showModal === 'function') dialog.showModal();
        else dialog.setAttribute('open', '');
        exit.focus();
        return true;
    }
    function downloadHtml(input) {
        var report;
        try { report = build(input); } catch (_) { return false; }
        var blob = new Blob([report.html], {type: 'text/html;charset=utf-8'}), url = URL.createObjectURL(blob);
        var anchor = document.createElement('a'); anchor.href = url; anchor.download = '家庭节能方案摘要.html'; document.body.appendChild(anchor);
        try { anchor.click(); return true; }
        finally { anchor.remove(); setTimeout(function () { URL.revokeObjectURL(url); }, 30000); }
    }
    function mount(host, input) {
        /* U3-A: Never prepend a 420px iframe above .answer-body! Render compact on-demand strip in studio/footer only. */
        if (!host || host.querySelector('.energy-report')) return false;
        var data = object(input && input.tool_result || input);
        var stage = object(data.energy).plan_stage;
        if (stage === 'intake' || stage === 'draft') return false;
        var report;
        try { report = build(input); } catch (_) { return false; }
        var doc = host.ownerDocument;
        if (!doc.getElementById('energy-report-ui-style')) {
            var style = doc.createElement('style'); style.id = 'energy-report-ui-style'; style.textContent = UI_CSS; doc.head.appendChild(style);
        }
        var section = doc.createElement('section'); section.className = 'energy-report energy-report-compact'; section.setAttribute('aria-label', '家庭节能报告摘要');
        var toolbar = doc.createElement('div'); toolbar.className = 'energy-report-toolbar';
        var label = doc.createElement('strong'); label.textContent = '家庭节能摘要 · 离线沙箱预览'; toolbar.appendChild(label);
        var status = doc.createElement('p'); status.className = 'energy-report-status'; status.setAttribute('role', 'status');
        status.textContent = '点击「摘要弹窗」零脚本离线阅读，或点击「下载 HTML」保存本地副本。';
        function button(name, action) {
            var node = doc.createElement('button'); node.type = 'button'; node.textContent = name;
            node.addEventListener('click', function () { try { action(node); } catch (_) { status.textContent = '操作未完成，请重试。'; } });
            toolbar.appendChild(node); return node;
        }
        button('展开阅读', function (opener) { openPreviewDialog(input, opener); });
        button('下载 HTML', function () {
            if (downloadHtml(input)) status.textContent = '已发起摘要下载，可离线打开。';
        });
        section.append(toolbar, status);
        var studioSlot = host.querySelector('.msg-slot-studio');
        var fb = host.querySelector('.msg-slot-footer, .message-feedback');
        if (studioSlot) studioSlot.appendChild(section);
        else if (fb) host.insertBefore(section, fb);
        else host.appendChild(section);
        return true;
    }
    return {build: build, mount: mount, openPreviewDialog: openPreviewDialog, downloadHtml: downloadHtml, version: 'energy-report-v2'};
});
