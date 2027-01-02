/* Unified stage-aware household decision card (Slot 3):
 *  - draft stage: clean 4-variant preview + prominent [✓ 确认此方案并生成完整报告] & [补充精算参数]
 *  - confirmed / post_action stage: locked badge + on-demand sandbox preview modal / offline HTML +
 *    live in-place re-ranking synchronized with Studio Tab 1 (UtilityMixer). */
(function (global) {
    'use strict';
    function mountEnergyCard(host, data) {
        var plan = data && data.energy;
        if (!host || !plan || plan.schema_version !== 1 || !plan.variants) return false;
        var stage = plan.plan_stage || 'draft';
        var isConfirmed = stage === 'confirmed' || stage === 'post_action';
        var doc = host.ownerDocument;
        function el(tag, text, cls) {
            var n = doc.createElement(tag);
            if (text) n.textContent = text;
            if (cls) n.className = cls;
            return n;
        }
        host.replaceChildren();
        host.dataset.planStage = stage;

        var headRow = el('div', '', 'energy-card-head');
        headRow.appendChild(el('h3', plan.title));
        var stagePill = el(
            'span',
            isConfirmed ? '✓ 已确认生效' : plan.can_confirm === false ? '仅供预览' : '初版方案 · 待确认',
            'energy-stage-pill ' + (isConfirmed ? 'confirmed' : 'draft')
        );
        headRow.appendChild(stagePill);
        host.appendChild(headRow);
        host.appendChild(el('p', plan.basis, 'energy-card-basis'));

        var tabs = el('div', '', 'energy-card-tabs');
        tabs.setAttribute('role', 'tablist');
        tabs.setAttribute('aria-label', '家庭行动方案');
        var panel = el('section', '', 'energy-card-panel');
        panel.setAttribute('role', 'tabpanel');
        var variants = plan.variants;
        var keys = ['recommended', 'easy', 'money', 'carbon'].filter(function (k) { return variants[k]; });
        if (!keys.length) return false;
        var primary = keys.includes(plan.default_variant) ? plan.default_variant : keys[0];
        var shown = primary;

        var actionIndex = {};
        keys.forEach(function (k) {
            var acts = (variants[k] && Array.isArray(variants[k].actions)) ? variants[k].actions : [];
            acts.forEach(function (a) { if (a && a.id && !actionIndex[a.id]) actionIndex[a.id] = a; });
        });
        var utilityMap = {};
        (Array.isArray(plan.utility_rows) ? plan.utility_rows : []).forEach(function (r) {
            if (r && r.id) utilityMap[String(r.id)] = r;
        });

        function renderActionItem(a, rankMeta) {
            var item = el('li');
            if (rankMeta && rankMeta.isTop) item.classList.add('umx-synced-top');
            var topLine = el('div', '', 'energy-action-top');
            topLine.appendChild(el('strong', a.title));
            if (rankMeta && typeof rankMeta.score === 'number') {
                topLine.appendChild(el('span', '试算得分 ' + Math.round(rankMeta.score * 100), 'energy-util-badge'));
            }
            if (rankMeta && rankMeta.delta > 0) {
                topLine.appendChild(el('span', '↑ 升 ' + rankMeta.delta + ' 位', 'energy-shift-badge'));
            }
            var urow = utilityMap[String(a.id || '')];
            if (isConfirmed && urow && urow.soft_penalized) {
                topLine.appendChild(el('span', '可能影响舒适度', 'energy-soft-badge'));
            }
            item.appendChild(topLine);
            if (a.description) item.appendChild(el('p', a.description));
            if (a.estimate_label) item.appendChild(el('p', a.estimate_label, 'energy-card-estimate'));
            var detail = el('details');
            detail.appendChild(el('summary', '适合我的原因与依据'));
            if (a.fit_reason) detail.appendChild(el('p', a.fit_reason));
            if (a.source_ref) detail.appendChild(el('p', '来源：' + a.source_ref, 'energy-card-source'));
            if (Array.isArray(a.missing_information) && a.missing_information.length) {
                detail.appendChild(el('p', '可补充以提高估算质量：' + a.missing_information.join('、')));
            }
            item.appendChild(detail);
            return item;
        }

        function draw(key) {
            var v = variants[key];
            shown = key;
            if (confirmBtn && !confirmBtn.disabled) {
                confirmBtn.textContent = key === primary ? '确认此方案并生成完整报告' : '返回推荐方案再确认';
                hint.textContent = key === primary ? '确认后可查看完整估算、设置提醒并记录执行情况。'
                    : '当前仅作比较。想直接采用这一版，可点「改按此目标重算」。';
            }
            if (switchBtn) {
                switchBtn.hidden = (key === primary);
            }
            tabs.querySelectorAll('button').forEach(function (b) {
                var yes = b.dataset.variant === key;
                b.setAttribute('aria-selected', String(yes));
                b.tabIndex = yes ? 0 : -1;
            });
            panel.replaceChildren();
            panel.appendChild(el('h4', v.title));
            if (v.description) panel.appendChild(el('p', v.description));
            var list = el('ol', '', 'energy-card-actions');
            var actions = Array.isArray(v.actions) ? v.actions : [];
            actions.slice(0, isConfirmed ? 3 : 1).forEach(function (a) {
                list.appendChild(renderActionItem(a, null));
            });
            if (!list.children.length) {
                panel.appendChild(el('p', '当前资料不足以按这个目标比较收益，可先查看少折腾方案。'));
            } else {
                panel.appendChild(list);
                if (!isConfirmed && actions.length > 1) {
                    var more = el('details', '', 'ga-more-actions');
                    more.appendChild(el('summary', '再看 ' + (actions.length-1) + ' 项可选行动'));
                    var rest = el('ol', '', 'energy-card-actions');
                    rest.start = 2;
                    actions.slice(1).forEach(function (a) { rest.appendChild(renderActionItem(a, null)); });
                    more.appendChild(rest);
                    panel.appendChild(more);
                }
            }
            if (v.rationale) panel.appendChild(el('p', v.rationale, 'energy-card-basis'));
            if (v.distinction_note) panel.appendChild(el('p', v.distinction_note, 'energy-card-basis'));
        }

        keys.forEach(function (key, index) {
            var b = el('button', variants[key].title);
            b.type = 'button';
            b.dataset.variant = key;
            b.setAttribute('role', 'tab');
            b.addEventListener('click', function () { draw(key); });
            b.addEventListener('keydown', function (e) {
                if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(e.key)) return;
                e.preventDefault();
                var i = e.key === 'Home' ? 0 : e.key === 'End' ? keys.length - 1 : (index + (e.key === 'ArrowLeft' ? -1 : 1) + keys.length) % keys.length;
                draw(keys[i]);
                tabs.children[i].focus();
            });
            tabs.appendChild(b);
        });

        host.appendChild(tabs);
        host.appendChild(panel);
        host.appendChild(el('p', plan.estimate_note, 'energy-card-basis'));

        var ctaBar = el('div', '', 'energy-card-cta');
        if (!isConfirmed) {
            var hint = el('span', '', 'energy-cta-hint');
            var confirmBtn = el('button', '确认此方案并生成完整报告', 'energy-confirm-btn');
            confirmBtn.type = 'button';
            confirmBtn.dataset.action = 'energy-confirm';
            confirmBtn.addEventListener('click', function () {
                if (plan.can_confirm === false || confirmBtn.disabled) return;
                if (shown !== primary) {
                    draw(primary);
                    tabs.querySelector('[aria-selected=true]').focus();
                    return;
                }
                confirmBtn.disabled = true;
                confirmBtn.textContent = '正在核对草稿…';
                var payload = { type: 'energy_confirm' };
                if (plan.plan_id) payload.plan_id = String(plan.plan_id);
                function reset() {
                    confirmBtn.disabled = false;
                    confirmBtn.textContent = shown === primary ? '确认此方案并生成完整报告' : '返回推荐方案再确认';
                }
                try {
                    var sent = typeof global.submitPlanAction === 'function' &&
                        global.submitPlanAction('确认方案并生成完整家庭节能报告', payload);
                    Promise.resolve(sent).then(reset, reset);
                } catch (_) { reset(); }
            });
            var switchBtn = el('button', '改按此目标重算', 'energy-secondary-btn energy-switch-priority-btn');
            switchBtn.type = 'button';
            switchBtn.hidden = true;
            switchBtn.addEventListener('click', function () {
                var vTitle = (variants[shown] && variants[shown].title) || shown;
                if (typeof global.submitPlanAction === 'function') {
                    global.submitPlanAction('请改按「' + vTitle + '」重新生成家庭节能方案', {
                        type: 'energy_priority_switch',
                        priority: shown
                    });
                }
            });
            var intakeBtn = el('button', '补充精算参数', 'energy-secondary-btn');
            intakeBtn.type = 'button';
            var microForm = el('div', '', 'energy-micro-form');
            microForm.hidden = true;
            var fKwh = doc.createElement('input');
            fKwh.type = 'number'; fKwh.min = '10'; fKwh.max = '5000'; fKwh.placeholder = '月均用电(10-5000度, 如 260)';
            fKwh.setAttribute('aria-label', '月均用电量（度）');
            var fPeople = doc.createElement('input');
            fPeople.type = 'number'; fPeople.min = '1'; fPeople.max = '20'; fPeople.placeholder = '常住人数(1-20人, 如 3)';
            fPeople.setAttribute('aria-label', '家庭常住人数');
            var fAc = doc.createElement('input');
            fAc.type = 'number'; fAc.min = '16'; fAc.max = '32'; fAc.placeholder = '空调温度(16-32°C, 如 26)';
            fAc.setAttribute('aria-label', '空调常设温度');
            var fSubmit = el('button', '一键精算更新', 'energy-micro-submit-btn');
            fSubmit.type = 'button';
            var fError = el('div', '', 'energy-micro-error');
            fError.setAttribute('role', 'alert');
            fError.hidden = true;
            function clearMicroError() {
                fError.textContent = '';
                fError.hidden = true;
            }
            [fKwh, fPeople, fAc].forEach(function (inp) {
                inp.addEventListener('input', clearMicroError);
            });
            fSubmit.addEventListener('click', function () {
                clearMicroError();
                var kwhRaw = String(fKwh.value || '').trim();
                var peopleRaw = String(fPeople.value || '').trim();
                var acRaw = String(fAc.value || '').trim();
                if (!kwhRaw && !peopleRaw && !acRaw) {
                    fError.textContent = '请至少填写一项参数（月均用电、常住人数或空调温度）。';
                    fError.hidden = false;
                    fKwh.focus();
                    return;
                }
                var parts = [];
                if (kwhRaw) {
                    var kwhNum = Number(kwhRaw);
                    if (!Number.isFinite(kwhNum) || kwhNum < 10 || kwhNum > 5000) {
                        fError.textContent = '月均用电量需在 10～5000 度之间，请检查后重试。';
                        fError.hidden = false;
                        fKwh.focus();
                        return;
                    }
                    parts.push('我家月均用电约' + kwhNum + '度');
                }
                if (peopleRaw) {
                    var peopleNum = Number(peopleRaw);
                    if (!Number.isFinite(peopleNum) || !Number.isInteger(peopleNum) || peopleNum < 1 || peopleNum > 20) {
                        fError.textContent = '家庭常住人数需为 1～20 之间的整数，请检查后重试。';
                        fError.hidden = false;
                        fPeople.focus();
                        return;
                    }
                    parts.push('家里' + peopleNum + '口人');
                }
                if (acRaw) {
                    var acNum = Number(acRaw);
                    if (!Number.isFinite(acNum) || acNum < 16 || acNum > 32) {
                        fError.textContent = '空调常设温度需在 16～32 °C 之间，请检查后重试。';
                        fError.hidden = false;
                        fAc.focus();
                        return;
                    }
                    parts.push('我家空调常设' + acNum + '度');
                }
                microForm.hidden = true;
                if (typeof global.submitPlanAction === 'function') {
                    global.submitPlanAction('补充精算参数：' + parts.join('，') + '，请更新家庭节能方案', {
                        type: 'energy_precision_update'
                    });
                }
            });
            microForm.append(fKwh, fPeople, fAc, fSubmit, fError);
            intakeBtn.addEventListener('click', function () {
                microForm.hidden = !microForm.hidden;
                if (!microForm.hidden) fKwh.focus();
            });
            if (plan.can_confirm !== false) ctaBar.append(confirmBtn, switchBtn);
            else {
                confirmBtn.disabled = true;
                hint.textContent = plan.confirmation_status === 'empty' ? '暂无符合当前条件的行动。请先补充资料。'
                    : '这份预览暂不能生效。请核对家庭信息并重新生成草稿。';
            }
            ctaBar.append(intakeBtn, hint);
            host.appendChild(ctaBar);
            host.appendChild(microForm);
        } else {
            if (global.EnergyReport && typeof global.EnergyReport.openPreviewDialog === 'function') {
                var prevBtn = el('button', '📄 摘要弹窗', 'energy-secondary-btn');
                prevBtn.type = 'button';
                prevBtn.addEventListener('click', function () {
                    global.EnergyReport.openPreviewDialog(data, prevBtn);
                });
                var dlBtn = el('button', '↓ 离线 HTML', 'energy-secondary-btn');
                dlBtn.type = 'button';
                dlBtn.addEventListener('click', function () {
                    global.EnergyReport.downloadHtml(data);
                });
                ctaBar.append(prevBtn, dlBtn);
            }
            ctaBar.appendChild(el('span', '已在下方解锁「方案微调与行动闭环」', 'energy-cta-hint'));
        }
        if (isConfirmed) host.appendChild(ctaBar);

        /* Allow Studio Tab 1 (UtilityMixer) to re-rank this card live in-place without duplicating a 2nd list */
        host._applyUtilityRanking = function (ranked, baselineOrder) {
            if (!Array.isArray(ranked) || !ranked.length) return;
            tabs.querySelectorAll('button').forEach(function (b) {
                b.setAttribute('aria-selected', 'false');
            });
            panel.replaceChildren();
            panel.appendChild(el('h4', '实时自定义权重排序（已联动下方调音台）'));
            var list = el('ol', '', 'energy-card-actions');
            ranked.slice(0, 4).forEach(function (entry, idx) {
                var aid = entry && entry.item ? entry.item.id : '';
                var baseAction = actionIndex[aid] || {
                    id: aid,
                    title: entry.item ? entry.item.title : '节能行动',
                    description: '',
                    estimate_label: entry.item ? entry.item.detail : '',
                    fit_reason: '按当前自定义偏好权重即时计算综合效用分。',
                };
                var prevIdx = baselineOrder && typeof baselineOrder[aid] === 'number' ? baselineOrder[aid] : idx;
                list.appendChild(renderActionItem(baseAction, {
                    score: entry.score,
                    isTop: idx === 0,
                    delta: prevIdx - idx,
                }));
            });
            panel.appendChild(list);
        };

        draw(primary);
        return true;
    }
    global.mountEnergyCard = mountEnergyCard;
})(window);
