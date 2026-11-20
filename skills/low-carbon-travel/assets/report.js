/* Deterministic travel report. Shared by the app and the offline skill script. */
(function (root, factory) {
    'use strict';
    var api = factory();
    if (typeof module === 'object' && module.exports) module.exports = api;
    else root.TravelReport = api;
})(typeof globalThis !== 'undefined' ? globalThis : this, function () {
    'use strict';
    var VERSION = 'travel-report-v2';
    var MAX_BYTES = 1024 * 1024;
    var escape = function (value) { return String(value == null ? '' : value).replace(/[&<>"']/g, function (c) {
        return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]; }); };
    var object = function (x) { return x && typeof x === 'object' && !Array.isArray(x) ? x : {}; };
    var list = function (x) { return Array.isArray(x) ? x : []; };
    var number = function (x) { return typeof x === 'number' && Number.isFinite(x) && x >= 0; };
    function text(x, max) {
        if (typeof x !== 'string' && typeof x !== 'number') return '';
        var s = String(x); max = max || 1200;
        return s.length > max ? s.slice(0, max) + '…（长文本已缩略）' : s;
    }
    function metric(value, suffix, decimals) {
        return number(value) ? value.toLocaleString('zh-CN', {maximumFractionDigits:decimals == null ? 1 : decimals}) + suffix : '待核实';
    }
    function unit(route) {
        var value = String(route.carbon_unit || route.carbon_factor_unit || '');
        return /co2e/i.test(value) ? 'kg CO₂e' : /co2/i.test(value) ? 'kg CO₂' : 'kg（口径待核实）';
    }
    function carbon(route) {
        var range = object(route.carbon_kg_range);
        if (number(range.low) && number(range.high) && range.low <= range.high) return range.low.toFixed(3) + '–' + range.high.toFixed(3) + ' ' + unit(route) + '（情景范围）';
        return number(route.carbon_kg) ? route.carbon_kg.toFixed(3) + ' ' + unit(route) + '（估算）' : '暂不可量化';
    }
    function duration(value) {
        if (!number(value)) return '完整时长待核实';
        var minutes = Math.round(value), days = Math.floor(minutes / 1440), hours = Math.floor(minutes % 1440 / 60), rest = minutes % 60;
        return (days ? days + ' 天 ' : '') + (hours ? hours + ' 小时 ' : '') + (rest || !days && !hours ? rest + ' 分钟' : '');
    }
    function url(value) {
        if (typeof value !== 'string' || value.length > 4000) return '';
        try {
            var u = new URL(value);
            if (!/^https?:$/.test(u.protocol)) return '';
            u.username = ''; u.password = ''; u.hash = '';
            Array.from(u.searchParams.keys()).forEach(function (k) {
                if (/key|token|secret|auth|session|signature|jscode|credential/i.test(k)) u.searchParams.delete(k);
            });
            return u.href;
        } catch (_) { return ''; }
    }
    function snapshot(input) {
        var data = input && input.tool_result && typeof input.tool_result === 'object' ? input.tool_result : input;
        if (!data || typeof data !== 'object' || Array.isArray(data)) throw new Error('没有可预览的结构化出行方案。');
        if (!['route','itinerary'].includes(data.request_kind) && !Array.isArray(data.routes)) throw new Error('这不是结构化出行结果。');
        // The report never needs provider geometry. Project before enforcing its
        // byte limit; a long drive must not suppress an otherwise small report.
        var selected = recommendedIndex(list(data.routes), data.recommended);
        var allowed = new Set(('request_kind origin destination origin_city destination_city status error code provider_code presentation_status missing_fields routes recommended weather itinerary schema_version days day city places legs coverage name id point origin_id destination_id requested_name unresolved_places unloaded_place_count unloaded_leg_count type mode line steps instruction description duration_min distance_km cost_yuan carbon_kg carbon_kg_range low high carbon_unit carbon_factor_unit carbon_note carbon_boundary carbon_formula carbon_factor_version carbon_factor_source carbon_reference_scope carbon_calculation terms mode factor divisor emission_kg distance_residual_km evidence_status geography reporting_year carbon_assumptions score score_breakdown carbon cost duration weather_note note condition desc temp temp_c feasibility route_scope comparison_status composition provenance verification_status boarding_stop arrival_stop transfer_count available_modes alternatives warnings provider_observed_at departure arrival source recommendation_eligible recommendation_note mobility missing_services combination_count candidate_scope known_distance_km known_duration_min known_carbon_kg journey_legs role fare_status total_status replaced_ends bike_availability connection_status route_source cost_note arrival_plan destination_status trip_scope trip_date duration_days schedule title').split(' '));
        var active = new WeakSet(), nodes = 0, truncated = false;
        function project(value, depth) {
            if (++nodes > 20000 || depth > 18) throw new Error('报告结构过于复杂，请查看原始方案。');
            if (value == null || typeof value === 'boolean') return value;
            if (typeof value === 'number') return Number.isFinite(value) ? value : null;
            if (typeof value === 'string') {
                if (value.length > 4096) truncated = true;
                return value.length > 4096 ? value.slice(0,4096) + '…（长文本已缩略）' : value;
            }
            if (typeof value !== 'object') return null;
            if (active.has(value)) throw new Error('报告数据包含循环结构。');
            active.add(value);
            var out;
            if (Array.isArray(value)) {
                if (value.length > 200) truncated = true;
                out = value.slice(0,200).map(function (item) { return project(item, depth+1); });
            } else {
                out = {};
                Object.keys(value).forEach(function (key) { if (allowed.has(key)) out[key] = project(value[key],depth+1); });
            }
            active.delete(value);return out;
        }
        var projected = project(data,0);
        if (new TextEncoder().encode(JSON.stringify(projected)).length > MAX_BYTES) throw new Error('报告展示内容过多，请查看原始方案。');
        projected._report_selected_index = selected;
        projected._report_truncated = truncated;
        return projected;
    }
    function recommendedIndex(routes, candidate) {
        if (!candidate || typeof candidate !== 'object') return -1;
        var keys = ['type','line','distance_km','duration_min','cost_yuan','carbon_kg','polyline'];
        var matches = routes.map(function (r, i) {
            var matches = candidate.id != null ? r.id === candidate.id :
                keys.every(function (k) { return (r[k] == null ? null : r[k]) === (candidate[k] == null ? null : candidate[k]); });
            return matches ? i : -1;
        }).filter(function (i) { return i >= 0; });
        return matches.length === 1 ? matches[0] : -1;
    }
    var CSS = `
*{box-sizing:border-box}html{scroll-behavior:smooth}body{margin:0;background:#f4f7f3;color:#173d33;font:15px/1.7 -apple-system,BlinkMacSystemFont,"Segoe UI","Microsoft YaHei",sans-serif}a{color:#087e65;overflow-wrap:anywhere}h1,h2,h3,p{margin:0}h2{font-size:21px;letter-spacing:-.4px}h3{font-size:16px}.paper{max-width:1100px;margin:auto;padding:40px 42px 32px}.brand{display:flex;justify-content:space-between;gap:20px;align-items:center;font-size:11px;letter-spacing:2px;color:#537466}.brand b{font-size:15px;letter-spacing:1px;color:#147b61}.hero{padding:35px 0 28px;border-bottom:1px solid #d6e2d7}.eyebrow{font-size:11px;color:#5c7966;letter-spacing:2px;text-transform:uppercase;margin-bottom:10px}.hero h1{font-size:clamp(26px,4vw,44px);line-height:1.35;letter-spacing:-1.5px;overflow-wrap:anywhere}.arrow{color:#90ac8e;padding:0 10px}.sub{color:#667d70;margin-top:12px;font-size:13px}.section{margin-top:30px}.section-head{display:flex;justify-content:space-between;align-items:baseline;gap:16px;margin-bottom:15px}.section-head span{font-size:12px;color:#6a806e}.recommendation{background:#153e32;color:#fff;border-radius:18px;padding:26px 28px;margin-top:25px;display:grid;grid-template-columns:1fr 1.5fr;gap:25px}.recommendation .eyebrow{color:#c4db9f}.recommendation h2{font-size:28px}.recommendation p{font-size:13px;color:#dce7df;margin-top:8px}.metrics{display:grid;grid-template-columns:1fr 1fr;gap:18px 22px}.metric{border-left:1px solid #ffffff30;padding-left:15px}.metric small{display:block;color:#bdd0bd;font-size:11px}.metric strong{font-size:18px;font-weight:600;overflow-wrap:anywhere;line-height:1.5;display:block}.panel{background:#fff;border:1px solid #e0e8df;border-radius:15px;padding:23px}.quiet{font-size:13px;color:#6b7f70}.notice{background:#fbf5e6;border-left:3px solid #bd9150;padding:12px 16px;border-radius:4px;font-size:13px;color:#79613d}.table-wrap{overflow:auto}table{width:100%;border-collapse:collapse;text-align:left;font-size:13px}th{font-weight:500;color:#728273;font-size:11px;white-space:nowrap}th,td{padding:13px 12px;border-bottom:1px solid #e9eee7;vertical-align:top}td:first-child{min-width:130px}tr:last-child td{border-bottom:0}.chosen{background:#edf6e9}.badge{display:inline-block;border-radius:20px;padding:1px 8px;background:#dcecca;color:#386239;font-size:10px;margin:3px}.columns{display:grid;grid-template-columns:1.1fr 1fr;gap:20px}.timeline{list-style:none;padding:0;margin:0}.timeline li{position:relative;border-left:1px solid #cfdecd;margin-left:8px;padding:0 0 20px 25px;overflow-wrap:anywhere}.timeline li:before{content:"";position:absolute;width:9px;height:9px;border-radius:50%;background:#6a9b68;left:-5px;top:8px}.timeline li:last-child{padding-bottom:0}.timeline small{display:block;color:#7b8c7a;font-size:11px}.day{margin-top:16px}.day-title{font-size:17px;margin-bottom:10px}.place{display:inline-block;padding:3px 10px;border-radius:16px;background:#f0f5eb;margin:4px 5px 9px 0;font-size:12px}details{border:1px solid #e0e8df;border-radius:12px;background:white;margin-top:12px;padding:15px 19px}summary{cursor:pointer;font-weight:600}details p,details ol{font-size:13px;overflow-wrap:anywhere;margin-top:10px}.formula{font-family:ui-monospace,monospace;font-size:12px}.evidence-note{color:#8a6a34}.facts{display:grid;grid-template-columns:100px 1fr;gap:7px;font-size:13px;margin:0}.facts dt{color:#7d8a7d}.facts dd{margin:0;overflow-wrap:anywhere}.footer{border-top:1px solid #d6e2d7;margin-top:32px;padding-top:15px;font-size:11px;color:#82907f;display:flex;justify-content:space-between;gap:20px}.empty{padding:25px;text-align:center;color:#657862}.ellipsis{margin:12px 0;color:#8b713e;font-size:12px}
@media(max-width:650px){.paper{padding:25px 18px}.brand{font-size:9px;letter-spacing:.5px}.recommendation{grid-template-columns:1fr;padding:22px;gap:22px}.columns{grid-template-columns:1fr}.metrics{gap:15px}.metric strong{font-size:16px}.hero{padding:25px 0}.section{margin-top:24px}.panel{padding:17px}.section-head{align-items:flex-start}.section-head span{max-width:120px}th,td{padding:10px 8px}.footer{display:block}.footer span{display:block}}
@media print{body{background:white}.paper{max-width:none;padding:0}.recommendation{print-color-adjust:exact;-webkit-print-color-adjust:exact}details{break-inside:avoid}.panel,.day,.recommendation{break-inside:avoid}a{color:inherit}}
.doc-nav{display:flex;gap:8px;flex-wrap:wrap;margin:24px 0}.doc-nav a{font-size:12px;text-decoration:none;border:1px solid #d5e2d2;border-radius:30px;background:#fff;padding:6px 12px}.scope-label{display:inline-block;color:#43734b;background:#edf4e7;border-radius:30px;padding:4px 12px;font-size:11px;letter-spacing:1px;margin-bottom:16px}.facts-strip{display:grid;grid-template-columns:repeat(3,1fr);gap:12px;margin-top:22px}.fact-tile{padding:13px 16px;border-left:2px solid #98b685;background:#eef3e8}.fact-tile b{display:block;font-size:20px}.fact-tile span{font-size:11px;color:#6d8169}.route-detail{padding:0;overflow:hidden}.route-detail>summary{padding:18px 21px;display:flex;gap:12px;justify-content:space-between;background:#fcfdf9;list-style:none}.route-detail>summary:after{content:'＋';color:#78956b}.route-detail[open]>summary:after{content:'－'}.route-detail-content{padding:20px}.route-summary-meta{font-weight:400;font-size:12px;color:#6d8169}.leg-chain{display:grid;gap:10px;margin:14px 0}.leg{padding:14px 17px;background:#f2f6ee;border-left:3px solid #85a87a;border-radius:2px 9px 9px 2px}.leg small{display:block;font-size:10px;color:#78916d;letter-spacing:1px}.leg b{display:block;font-size:15px}.leg p{font-size:12px;margin:3px 0 0}.comparison-bars{display:grid;gap:10px}.time-line{display:grid;grid-template-columns:120px 1fr 110px;gap:10px;align-items:center;font-size:12px}.bar-track{height:8px;background:#edf2e9;border-radius:20px;overflow:hidden}.bar{display:block;height:100%;background:#87a774;border-radius:20px}.checklist{list-style:none;padding:0;margin:12px 0}.checklist li{padding:8px 0 8px 22px;position:relative;font-size:13px;border-bottom:1px solid #edf1e8}.checklist li:before{content:'□';position:absolute;left:0;color:#88a47c}.route-detail .notice{margin-top:12px}.source-grid{display:grid;grid-template-columns:1fr 1fr;gap:15px}.section-index{font-size:12px;color:#8da57f;margin-right:10px}h2{scroll-margin-top:20px}.pending-mode{padding:15px;border:1px dashed #c8d7bf;border-radius:10px;margin-top:10px;font-size:13px}.hero .sub{max-width:820px}.paper .section>p{margin-top:10px}.travel-plan-note{font-size:12px;color:#7b825f}
@media(max-width:650px){.time-line{grid-template-columns:85px 1fr 95px;font-size:11px;gap:7px}.source-grid{grid-template-columns:1fr}.facts-strip{gap:7px}.fact-tile{padding:10px}.fact-tile b{font-size:17px}.route-detail>summary{padding:16px;flex-wrap:wrap}.route-detail-content{padding:16px}.doc-nav a{font-size:11px;padding:5px 9px}}
`;
    function evidence(route, index) {
        var calc = object(route.carbon_calculation), terms = list(calc.terms).filter(function (t) { return t && typeof t === 'object'; });
        var valid = terms.length > 0 && terms.length <= 80;
        var sum = 0;
        terms.forEach(function (t) {
            var d = t.divisor == null ? 1 : t.divisor;
            if (!number(t.distance_km) || !number(t.factor) || !number(d) || d <= 0 || !number(t.emission_kg)) valid = false;
            else {
                var product = t.distance_km * t.factor / d;
                if (!Number.isFinite(product) || Math.abs(product - t.emission_kg) > 0.00011) valid = false;
                sum += t.emission_kg;
            }
        });
        if (number(route.carbon_kg) && Math.abs(sum - route.carbon_kg) > 0.00011) valid = false;
        var source = url(route.carbon_factor_source), scope = object(route.carbon_reference_scope);
        return '<details><summary>' + escape(text(route.type) || '方案 ' + (index + 1)) + ' · 碳排依据与计算</summary>' +
            '<p>结果：' + escape(carbon(route)) + '。' + escape(text(route.carbon_note)) + '</p>' +
            (valid ? '<ol class="formula">' + terms.map(function (t) {
                return '<li>' + escape(text(t.mode) || '分段') + '：' + escape(t.distance_km) + ' km × ' + escape(t.factor) + ' ' + escape(text(t.factor_unit)) +
                    ((t.divisor || 1) !== 1 ? ' ÷ ' + escape(t.divisor) : '') + ' = ' + t.emission_kg.toFixed(4) + ' ' + unit(route) + '</li>';
            }).join('') + '</ol><p>分段估算合计：' + sum.toFixed(4) + ' ' + unit(route) + '。</p>' :
                '<p class="evidence-note">' + (terms.length ? '明细与结果不一致或不完整，不能据此复核总量。' : '没有足够的分段计算依据，不能补造距离、因子或精确排放。') + '</p>') +
            (number(calc.distance_residual_km) && calc.distance_residual_km > 0 ? '<p>路线距离与活动明细差额：' + metric(calc.distance_residual_km, ' km', 6) + '，该部分不能默认按零碳计算。</p>' : '') +
            '<p>公式：' + escape(text(route.carbon_formula) || '未提供') + '<br>因子版本：' + escape(text(route.carbon_factor_version) || '未提供') +
            '<br>核算边界：' + escape(text(route.carbon_boundary) || '未提供') +
            (scope.geography ? '<br>参考地区：' + escape(text(scope.geography)) : '') + '</p>' +
            (calc.evidence_status === 'registered_reference_not_independently_verified' ? '<p class="evidence-note">因子的原始年份与地区适用性待复核；注册版本标识不等于已核实发布年份。</p>' : '') +
            (source ? '<p>因子来源：<a href="' + escape(source) + '" target="_blank" rel="noopener noreferrer">' + escape(source) + '</a></p>' : '<p>未提供可核验的因子来源链接。</p>') +
            list(route.carbon_assumptions).slice(0, 15).map(function (s) { return '<p>' + escape(text(s)) + '</p>'; }).join('') + '</details>';
    }
    function compare(routes, selected) {
        if (!routes.length) return '<div class="panel empty">本次没有取得可核验的交通方案。</div>';
        return '<div class="panel table-wrap"><table><thead><tr><th>交通方案</th><th>距离</th><th>预计用时</th><th>费用</th><th>碳排估算</th></tr></thead><tbody>' + routes.map(function (r, i) {
            return '<tr' + (i === selected ? ' class="chosen"' : '') + '><td><b>' + escape(text(r.type) || '方案 ' + (i + 1)) + '</b>' +
                (i === selected ? '<span class="badge">原方案推荐</span>' : '') + '<br><span class="quiet">' + escape(text(r.line, 160)) + '</span></td>' +
                '<td>' + escape(metric(r.distance_km, ' km')) + '</td><td>' + escape(duration(r.duration_min)) + '</td><td>' + escape(metric(r.cost_yuan, ' 元')) + '</td><td>' + escape(carbon(r)) + '</td></tr>';
        }).join('') + '</tbody></table></div>';
    }
    function steps(route) {
        var all = list(route.steps), selected = all.slice(0, 60);
        return selected.length ? '<ol class="timeline">' + selected.map(function (s) {
            s = typeof s === 'string' ? {instruction:s} : object(s);
            return '<li>' + escape(text(s.instruction || s.description || s.line || s.name) || '此段未提供具体指引') +
                '<small>' + escape([text(s.mode || s.type), number(s.distance_km) ? metric(s.distance_km, ' km') : '', number(s.duration_min) ? metric(s.duration_min, ' 分钟') : ''].filter(Boolean).join(' · ')) + '</small></li>';
        }).join('') + '</ol>' + (all.length > 60 ? '<p class="ellipsis">仅预览前 60 段，请查看原始路线获取其余步骤。</p>' : '') :
            '<p class="quiet">' + escape(text(route.line)) + '</p><p class="quiet">本次未返回详细导航步骤，请在交互地图中核对线路。未提供班次与出发时刻。</p>';
    }
    function reason(route) {
        var breakdown = object(route.score_breakdown), labels = {carbon:'碳排',cost:'费用',duration:'时长',weather:'天气'};
        var parts = Object.keys(labels).filter(function (k) { return number(breakdown[k]) && breakdown[k] <= 1; }).map(function (k) { return labels[k] + ' ' + Math.round(breakdown[k] * 100) + '/100'; });
        return parts.length ? '原方案综合评分依据：' + parts.join(' · ') + '。' : '沿用本次规划给出的推荐，未在报告中重新排序。';
    }
    function routeDetail(route, index, selected) {
        var legs = list(route.journey_legs), roles = {access:'起点接驳',egress:'终点接驳',trunk:'主要交通',transfer:'步行与换乘'};
        var derived = object(route.composition).status === 'derived_from_provider';
        return '<details class="route-detail" id="option-' + index + '"' + (index === selected ? ' open' : '') + '><summary><span>方案 ' + (index+1) + ' · ' + escape(text(route.type) || '交通方案') + '</span><span class="route-summary-meta">' + escape(duration(route.duration_min)) + ' · ' + escape(metric(route.cost_yuan, ' 元')) + '</span></summary><div class="route-detail-content">' +
            '<p><b>' + escape(text(route.line)) + '</b></p>' +
            (route.recommendation_note ? '<p class="notice">' + escape(text(route.recommendation_note)) + '</p>' : '') +
            (derived ? '<p class="notice">组合候选，尚非完整可出发方案。已查询路段小计：' + escape(metric(route.known_distance_km,' km')) + '、' + escape(duration(route.known_duration_min)) + '；不含找车、停车、进站和站内衔接的不确定耗时，未合计总价。</p>' : '') +
            (legs.length ? '<div class="leg-chain">' + legs.slice(0,60).map(function (leg) {
                leg=object(leg);
                return '<div class="leg"><small>' + escape(roles[leg.role] || '分段交通') + '</small><b>' + escape(text(leg.line || leg.type || leg.mode)) + '</b>' +
                    (leg.boarding_stop || leg.arrival_stop ? '<p>' + escape(text(leg.boarding_stop) || '上车点待核实') + ' → ' + escape(text(leg.arrival_stop) || '下车点待核实') + '</p>' : '') +
                    '<p>' + escape(metric(leg.distance_km,' km')) + ' · ' + escape(duration(leg.duration_min)) + '</p>' +
                    (leg.mode==='rail' ? '<p>班次、出发日、余票及换乘能否衔接尚未核验。</p>' : '') +
                    (leg.mode==='cycling' ? '<p>已查询骑行道路；共享单车是否有车、租赁费与停放区尚未核验。</p>' : '') + '</div>';
            }).join('') + '</div>' : steps(route)) +
            '<p class="quiet">路线依据：' + escape(text(route.route_source) || '本轮工具返回结果') + '。</p>' +
            (route.cost_note ? '<p class="quiet">' + escape(text(route.cost_note)) + '</p>' : '') + '</div></details>';
    }
    function durationChart(routes) {
        var items=routes.filter(function (r) {return number(r.duration_min);}), max=Math.max.apply(null,items.map(function(r){return r.duration_min;}).concat([1]));
        return items.length ? '<div class="panel comparison-bars">' + items.map(function(r) {
            return '<div class="time-line"><span>' + escape(text(r.type,30)) + '</span><div class="bar-track"><span class="bar" style="width:' + Math.max(1,Math.round(r.duration_min/max*100)) + '%"></span></div><span>' + escape(duration(r.duration_min)) + '</span></div>';
        }).join('') + '<p class="quiet">仅比较已有完整用时数据的方案；站内衔接未齐备的组合不放入同一时长比较。</p></div>' : '';
    }
    function scenicHTML(itinerary) {
        if (!itinerary.destination_status) return '';
        var arrival = object(itinerary.arrival_plan), routes = list(arrival.routes).filter(function(r){return r && typeof r === 'object';}).slice(0,20);
        var selected = recommendedIndex(routes, arrival.recommended);
        return '<section class="panel"><h3>游玩范围与日期</h3><p>' + escape(itinerary.trip_scope === 'onsite' ? '仅目的地内游玩' : itinerary.trip_scope === 'round_trip' ? '包含往返，完整可行性待核验' : '请确认：目的地内游玩，还是含往返') + ' · ' + escape(text(itinerary.trip_date) || '日期待确认') + '</p>' +
            list(itinerary.schedule).slice(0,8).map(function(s){s=object(s);return '<h4>'+escape(text(s.title))+'</h4><p>'+escape(text(s.description))+'</p>';}).join('') +
            '</section><section class="section"><h3>单程到达交通</h3><p class="notice">到达路线不含景区内部、排队、门票与返程，不能据此宣称整趟一日游可行或计算完整碳总量。</p>' +
            (routes.length ? '<p>'+escape(text(arrival.origin))+' → '+escape(text(arrival.destination))+'</p>'+compare(routes,selected)+routes.map(function(r,i){return routeDetail(r,i,selected)+evidence(r);}).join('') :
             '<p class="quiet">'+escape(arrival.status==='onsite_only'?'按你的要求只安排目的地内游玩。':arrival.status==='origin_required'?'请重新定位或提供附近公共车站，以核验到达路线。':'本次尚未取得有效到达路线，保留已确认目的地。')+'</p>')+'</section>';
    }
    function itineraryHTML(data) {
        var all = list(object(data.itinerary).days), days = all.slice(0, 30);
        return scenicHTML(object(data.itinerary)) + days.map(function (day, i) {
            day = object(day);
            var places = list(day.places), legs = list(day.legs), coverage = object(day.coverage);
            var byId = {};
            places.forEach(function (p) { p = object(p); var point = object(p.point);
                if (p.id != null) byId[String(p.id)] = text(p.name);
                if (point.id != null) byId[String(point.id)] = text(point.name);
            });
            var unresolved = list(day.unresolved_places);
            return '<article class="day panel"><h3 class="day-title">第 ' + escape(text(day.day) || String(i + 1)) + ' 天 · ' + escape(text(day.city) || text(data.destination_city) || '行程安排') + '</h3>' +
                places.slice(0, 30).map(function (p) { p = object(p); return '<span class="place">' + escape(text(p.name || object(p.point).name) || '待确认地点') + (p.status && p.status !== 'verified' ? ' · 待核实' : '') + '</span>'; }).join('') +
                (!places.length ? '<p class="quiet">当天地点待补充，未形成完整行程。</p>' : '') +
                (unresolved.length ? '<p class="notice">待确认地点：' + unresolved.slice(0, 30).map(function (p) { p = object(p); return escape(text(p.name || p.requested_name) || '地点待确认') + '（' + escape(text(p.status || p.reason) || '未唯一核实') + '）'; }).join('、') + '</p>' : '') +
                legs.slice(0, 20).map(function (leg, j) {
                    leg = object(leg); var routes = list(leg.routes).filter(function (r) { return r && typeof r === 'object'; }).slice(0, 12);
                    var from = leg.origin || leg.origin_id, to = leg.destination || leg.destination_id;
                    var selected = recommendedIndex(routes, leg.recommended);
                    return '<h3>路段 ' + (j + 1) + ' · ' + escape(byId[String(from)] || text(from)) + ' → ' + escape(byId[String(to)] || text(to)) + '</h3>' + compare(routes, selected) +
                        (selected >= 0 ? '<div class="section">' + steps(routes[selected]) + '</div>' : '') +
                        (!routes.length ? '<p class="notice">此段未取得路线，请补充或继续查询；没有估算其用时、费用与碳排。</p>' : routes.map(evidence).join(''));
                }).join('') +
                ((places.length > 30 || legs.length > 20) ? '<p class="ellipsis">本日部分内容超过预览容量，请查看原始行程。</p>' : '') +
                ((number(day.unloaded_place_count) && day.unloaded_place_count > 0 || number(day.unloaded_leg_count) && day.unloaded_leg_count > 0) ? '<p class="notice">尚有未加载地点或路段：地点 ' + escape(metric(day.unloaded_place_count, ' 处', 0)) + '，路段 ' + escape(metric(day.unloaded_leg_count, ' 段', 0)) + '。不能视为完整覆盖。</p>' : '') +
                (Object.keys(coverage).length ? '<p class="quiet">覆盖状态：' + escape(text(coverage.status) || '请核对地点及路段完成情况') + '</p>' : '') + '</article>';
        }).join('') + (!days.length ? '<div class="panel empty">尚无可预览的每日安排。</div>' : '') +
            (all.length > 30 ? '<p class="ellipsis">仅预览前 30 天，请查看原始行程其余日期。</p>' : '');
    }
    function build(input) {
        var data = snapshot(input), isItinerary = data.request_kind === 'itinerary';
        var allRoutes = list(data.routes).filter(function (r) { return r && typeof r === 'object' && !Array.isArray(r); });
        var routes = allRoutes.slice(0, 20), selected = data._report_selected_index < 20 ? data._report_selected_index : -1, rec = routes[selected];
        var origin = text(data.origin, 180) || (isItinerary ? '多日行程' : '起点待补充');
        var destination = text(data.destination || data.destination_city, 180) || '目的地待补充';
        var weather = object(data.weather), desc = text(weather.description || weather.condition || weather.desc);
        var temp = weather.temp_c == null ? weather.temp : weather.temp_c;
        var weatherText = [desc, typeof temp === 'number' && Number.isFinite(temp) ? temp + '°C' : ''].filter(Boolean).join(' · ') || '未取得实时天气';
        var title = isItinerary ? destination + ' · 低碳行程计划' : origin + ' → ' + destination;
        var missing = list(data.missing_fields).concat(list(object(data.itinerary).missing_fields)).map(function (s) { return text(s); });
        if (data.error || data.code || data.presentation_status || !routes.length && !isItinerary) missing.push(text(data.error || data.code || data.presentation_status) || '未取得可交付的路线');
        var recHTML = rec ? '<div class="recommendation"><div><div class="eyebrow">本次规划推荐</div><h2>' + escape(text(rec.type)) + '</h2><p>' + escape(text(rec.line)) + '</p><p>' + escape(reason(rec)) + '</p></div><div class="metrics">' +
            [['预计用时',duration(rec.duration_min)],['参考费用',metric(rec.cost_yuan,' 元')],['路线距离',metric(rec.distance_km,' km')],['碳排估算',carbon(rec)]].map(function (m) { return '<div class="metric"><small>' + m[0] + '</small><strong>' + escape(m[1]) + '</strong></div>'; }).join('') + '</div></div>' :
            '<p class="notice section">' + (isItinerary ? '逐日安排见下方；仅对已取得的数据进行展示，不将未查询路段算作已完成。' : '本次没有唯一且完整匹配的推荐结果，保留原方案顺序供你比较。') + '</p>';
        var routeScope = data.route_scope === 'cross_province' ? '跨省出行' : data.route_scope === 'local' ? '同城出行' : data.route_scope === 'intercity' ? '跨城出行' : '出行规划';
        var body = '<main class="paper"><div class="brand"><b>GREEN AGENT / 绿色出行</b><span>TRAVEL PLAN · 02</span></div><header class="hero"><span class="scope-label">' + routeScope + ' · ' + (isItinerary ? '多日安排' : routes.length + ' 个已查询候选') + '</span><div class="eyebrow">让每一程更有依据</div><h1>' + escape(title) + '</h1><p class="sub">出行计划与比较报告 · 按本轮结果生成，可离线保存</p>' +
            (!isItinerary ? '<div class="facts-strip"><div class="fact-tile"><b>' + routes.length + '</b><span>已查询的交通候选</span></div><div class="fact-tile"><b>' + routes.filter(function(r){return number(r.carbon_kg);}).length + '</b><span>有排放情景数据</span></div><div class="fact-tile"><b>' + routes.filter(function(r){return !!r.composition;}).length + '</b><span>接驳组合候选</span></div></div>' : '') +
            '</header><nav class="doc-nav" aria-label="报告目录"><a href="#overview">先看结论</a><a href="#comparison">' + (isItinerary?'逐日安排':'方式对比') + '</a><a href="#journeys">逐段怎么走</a><a href="#evidence">碳排依据</a><a href="#checklist">出发前待办</a></nav><section id="overview">' + recHTML + '</section>' +
            (data._report_truncated ? '<p class="notice section">部分内容较长已缩略，请结合原始方案核对完整信息。</p>' : '') +
            '<section class="section" id="comparison"><div class="section-head"><h2>' + (isItinerary ? '逐日安排' : '交通方式对比') + '</h2><span>保留原规划顺序</span></div>' + (isItinerary ? itineraryHTML(data) : compare(routes, selected) + '<div class="section">' + durationChart(routes) + '</div>') +
            (allRoutes.length > 20 ? '<p class="ellipsis">仅预览前 20 个方案，其余内容请查看原始规划。</p>' : '') + '</section>' +
            (!isItinerary ? '<section class="section" id="journeys"><div class="section-head"><h2>逐段怎么走</h2><span>每个备选都可展开</span></div>' + routes.map(function(r,i){return routeDetail(r,i,selected);}).join('') + '</section><section class="section columns"><div class="panel"><div class="section-head"><h2>' + (rec ? '推荐路线怎么走' : '路线步骤') + '</h2></div>' + (rec ? steps(rec) : '<p class="quiet">未取得唯一推荐路线，请在原方案卡片中选择路线。</p>') +
                '</div><div class="panel"><div class="section-head"><h2>出发前核对</h2></div><dl class="facts"><dt>天气</dt><dd>' + escape(weatherText) + '</dd><dt>路线状态</dt><dd>' + escape(text(data.status) || '以本次查询结果为准') + '</dd><dt>步行与换乘</dt><dd>' + escape(rec ? text(rec.weather_note || rec.note) || '请结合身体条件、携带物与实时交通核对。' : '待选择路线后核对。') + '</dd><dt>地图</dt><dd>交互地图保留在对话中；离线报告不重新请求地图服务。</dd></dl></div></section>' : '') +
            (!isItinerary && routes.length ? '<section class="section" id="evidence"><div class="section-head"><h2>碳排依据与边界</h2><span>展开逐项复核</span></div>' + routes.map(evidence).join('') + '</section>' : '') +
            '<section class="section panel" id="checklist"><h2>待确认与使用说明</h2>' + (missing.length ? '<ul>' + missing.slice(0, 30).map(function (s) { return '<li>' + escape(s) + '</li>'; }).join('') + '</ul>' : '<p class="quiet">本轮未另列缺失条件，仍请核对实时交通及方案适用性。</p>') +
            '<ul class="checklist"><li>确认出发日期、最晚到达时间及同行者的步行/无障碍需求。</li><li>' + (data.route_scope==='cross_province'?'核对干线班次、余票、换乘时间和目的地最后一段接驳。':'核对运营时段、换乘入口和目的地最后一段道路。') + '</li><li>涉及共享单车时，核对取还车点、车辆可用性和租赁费用。</li></ul>' +
            (data.route_scope==='cross_province' || data.route_scope==='intercity' ? '<div class="pending-mode"><b>还可比较高铁或航空＋两端接驳</b><p>本次尚未查询独立高铁/航班票务与其他车次；现有候选并非所有出行方式。先确认出发日、预算及到达时限，再查询可验证的干线，不用虚构车次补齐方案。</p></div>' : '') +
            '<p class="quiet">费用、用时与排放是本次数据和核算边界下的参考；未知值不按零处理。碳排不是实测或核证减排，不同边界不计算减排百分比。报告没有预约、实时班次或票务保证。</p>' +
            (isItinerary ? '<p class="quiet">日程地点和单列的到达交通分别展示；未核验的景区内部、酒店接驳和返程不计入完整碳排。地点查询不代表已确认开放或预约。</p>' : '') + '</section>' +
            '<footer class="footer"><span>绿色低碳智能体 · 出行规划</span><span>' + VERSION + ' · 不包含新增外部查询</span></footer></main>';
        var html = '<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'unsafe-inline\'; base-uri \'none\'; form-action \'none\'"><meta name="referrer" content="no-referrer"><title>' + escape(title) + ' · 出行计划</title><style>' + CSS + '</style></head><body>' + body + '</body></html>';
        return {html:html, title:title, version:VERSION, routeCount:allRoutes.length, selectedIndex:selected};
    }
    var UI_CSS = '.travel-report{margin:18px 0;border:1px solid #cddfd3;border-radius:16px;overflow:hidden;background:#f4f7f3}.travel-report-toolbar{padding:13px 16px;display:flex;gap:8px;align-items:center;flex-wrap:wrap;background:#f1f7f0}.travel-report-toolbar strong{margin-right:auto;font-size:14px;color:#174b39}.travel-report button{cursor:pointer;padding:7px 12px;border:1px solid #bbd3c2;border-radius:9px;background:white;color:#14624c;font-size:12px}.travel-report iframe{display:block;width:100%;height:440px;border:0;background:#f4f7f3}.travel-report-status{margin:0;padding:6px 16px;font-size:11px;color:#657c6e}.travel-report-dialog{border:1px solid #cddfd3;padding:0;border-radius:17px;width:min(1120px,96vw);max-width:none;height:92vh;max-height:96vh;background:#f4f7f3}.travel-report-dialog::backdrop{background:#153d32a8}.travel-report-dialog .travel-report-toolbar{position:sticky;top:0}.travel-report-dialog iframe{height:calc(92vh - 70px)}@media(max-width:500px){.travel-report-toolbar{padding:10px}.travel-report-toolbar strong{width:100%}.travel-report iframe{height:470px}.travel-report-dialog{width:98vw;height:95vh;border-radius:10px}.travel-report-dialog iframe{height:calc(95vh - 110px)}}';
    function frame(document, html) {
        var f = document.createElement('iframe'); f.title = '绿色低碳出行计划预览';
        f.setAttribute('sandbox', ''); f.setAttribute('referrerpolicy', 'no-referrer'); f.srcdoc = html;
        return f;
    }
    function mount(host, input) {
        if (!host || host.querySelector('.travel-report')) return false;
        var report;
        try { report = build(input); } catch (error) {
            var raw = input && input.tool_result || input;
            if (raw && (raw.request_kind === 'route' || raw.request_kind === 'itinerary' || Array.isArray(raw.routes))) {
                var failed = host.ownerDocument.createElement('p'); failed.className = 'travel-report-failure';
                failed.setAttribute('role','status');failed.textContent = '出行报告暂未生成，请查看原始方案或重试。';host.prepend(failed);
            }
            return false;
        }
        var doc = host.ownerDocument;
        if (!doc.getElementById('travel-report-ui-style')) {
            var style = doc.createElement('style'); style.id = 'travel-report-ui-style'; style.textContent = UI_CSS; doc.head.appendChild(style);
        }
        var section = doc.createElement('section'); section.className = 'travel-report'; section.setAttribute('aria-label', '出行计划报告');
        var toolbar = doc.createElement('div'); toolbar.className = 'travel-report-toolbar';
        var label = doc.createElement('strong'); label.textContent = '你的低碳出行计划'; toolbar.appendChild(label);
        var status = doc.createElement('p'); status.className = 'travel-report-status'; status.textContent = '已生成可阅读的 HTML 报告 · 当前结果的离线预览'; status.setAttribute('role','status');
        var preview = frame(doc, report.html);
        function button(label, action) {
            var b = doc.createElement('button'); b.type = 'button'; b.textContent = label;
            b.addEventListener('click', function () { try { action(b); } catch (_) { status.textContent = '操作未完成，请重试或继续查看下方预览。'; } });
            toolbar.appendChild(b); return b;
        }
        var dialog;
        function close() { if (dialog) { dialog.close(); dialog.remove(); dialog = null; } }
        button('展开阅读', function (opener) {
            if (dialog) return;
            dialog = doc.createElement('dialog'); dialog.className = 'travel-report travel-report-dialog'; dialog.setAttribute('aria-label','完整出行计划');
            var header = doc.createElement('div'); header.className = 'travel-report-toolbar';
            var title = doc.createElement('strong'); title.textContent = '完整出行计划'; header.appendChild(title);
            var exit = doc.createElement('button'); exit.type = 'button'; exit.textContent = '关闭'; header.appendChild(exit);
            exit.onclick = close; dialog.addEventListener('close', function () { opener.focus(); });
            dialog.addEventListener('cancel', function (e) { e.preventDefault(); close(); });
            dialog.append(header, frame(doc, report.html)); doc.body.appendChild(dialog); dialog.showModal(); exit.focus();
        });
        button('下载 HTML', function () {
            var blob = new Blob([report.html], {type:'text/html;charset=utf-8'}), address = URL.createObjectURL(blob);
            var a = doc.createElement('a'); a.href = address; a.download = '绿色出行计划.html'; doc.body.appendChild(a);
            try { a.click(); status.textContent = '已发起 HTML 下载，可在浏览器中离线打开。'; }
            finally { a.remove(); setTimeout(function () { URL.revokeObjectURL(address); }, 30000); }
        });
        var map = host.querySelector('.travel-map-placeholder,.itinerary-card');
        if (map) {
            button('查看交互地图', function () { map.scrollIntoView({behavior:'smooth',block:'center'}); });
            var data = input && input.tool_result || input;
            var parentMessage = host.closest('.message');
            if (list(data.routes).length && parentMessage) {
                var picker=doc.createElement('select');picker.setAttribute('aria-label','选择地图路线');
                list(data.routes).slice(0,20).forEach(function(r,i){var option=doc.createElement('option');option.value=String(i);option.textContent='方案 '+(i+1)+' · '+text(object(r).type,40);picker.appendChild(option);});
                picker.value=String(report.selectedIndex>=0?report.selectedIndex:0);
                picker.addEventListener('change',function(){
                    if (typeof globalThis.selectTravelRoute==='function')globalThis.selectTravelRoute(parentMessage.dataset.messageId,Number(picker.value));
                    map.scrollIntoView({behavior:'smooth',block:'center'});
                });
                picker.style.cssText='max-width:100%;padding:7px;border:1px solid #bbd3c2;border-radius:9px;background:white;color:#14624c;font-size:12px';
                toolbar.appendChild(picker);
            }
        }
        section.append(toolbar, status, preview); host.prepend(section);
        // A report opened from a message must not outlive clearing that conversation.
        var observer = new MutationObserver(function () { if (!section.isConnected) { close(); observer.disconnect(); } });
        observer.observe(doc.body, {childList:true,subtree:true});
        return true;
    }
    return {build:build, mount:mount, recommendedIndex:recommendedIndex, version:VERSION};
});
