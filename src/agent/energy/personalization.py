"""Resolve energy needs from the same structured profile projected to Obsidian.

The wiki is an observation view, never a second source of user identity or facts.
Only allowlisted household fields affect calculations; inferred interests do not.
"""
from copy import deepcopy
from datetime import datetime

from .models import HouseholdProfile

FIELDS = (
    'city', 'family_size', 'home_size_sqm', 'appliances', 'uses_gas',
    'monthly_electricity_bill', 'monthly_water_bill', 'monthly_gas_bill',
    'peak_offpeak_usage', 'ac_temp_setting', 'has_incandescent', 'has_drip',
    'priority', 'already_doing', 'excluded_actions', 'shower_minutes',
    'shower_flow_lpm', 'showers_per_person_week', 'water_price_per_m3',
)

APPLIANCE_LABELS = {'ac': '空调', 'air_conditioner': '空调', 'water_heater': '热水器',
    'electric_water_heater': '电热水器', 'gas_water_heater': '燃气热水器',
    'fridge': '冰箱', 'washer': '洗衣机', 'dishwasher': '洗碗机',
    'led_lights': 'LED灯', 'lighting': '灯具', 'gas_stove': '燃气灶'}


def normalize_appliances(values):
    if not isinstance(values, list):
        return values
    return list(dict.fromkeys(APPLIANCE_LABELS.get(v, v) for v in values if isinstance(v, str) and v.strip()))


def profile_read_summary(user_id, main_profile, stored=None):
    profile, sources = resolve_profile(user_id, main_profile, stored)
    usage_evidence = ((main_profile.get('behavior_profile') or {}).get('home_energy_usage') or {}).get('_evidence') or {}
    def quantity(key):
        value = getattr(profile, key)
        ev = usage_evidence.get(key) or {}
        return ('约 ' if ev.get('status') == 'estimated' and ev.get('value') == value else '') + str(value)
    known = []
    if profile.family_size:
        known.append(f'{profile.family_size}人家庭')
    if profile.home_size_sqm is not None:
        known.append(f'住房 {quantity("home_size_sqm")}㎡')
    if profile.city:
        from .policies import CITY_TIER_PRICING
        pricing = CITY_TIER_PRICING.get(profile.city)
        if profile.city == 'default':
            city = '\u5168\u56fd\u5e73\u5747\u7535\u4ef7(\u672a\u6307\u5b9a\u57ce\u5e02)'
        else:
            city = next((s for s in pricing.city_aliases if any('\u4e00' <= c <= '\u9fff' for c in s)), profile.city) if pricing else profile.city
        known.append(city)
    if profile.appliances:
        known.append('设备：' + '、'.join(profile.appliances))
    if profile.monthly_electricity_bill is not None:
        known.append(f'月电费 {quantity("monthly_electricity_bill")} 元')
    interests = (main_profile.get('eco_profile') or {}).get('primary_interests') or []
    if interests:
        known.append(f'{len(interests)} 项关注领域')
    missing = [label for key, label in [('family_size', '家庭人数'), ('appliances', '主要设备')]
               if not getattr(profile, key)]
    summary = '已读取账号画像：' + '；'.join(known) + '。' if known else '已找到账号画像记录，尚无可用于家庭规划的信息。'
    if missing:
        summary += '尚缺：' + '、'.join(missing) + '。'
    if any('历史' in label for label in sources.values()):
        summary += '包含恢复的历史家庭资料，请核对是否仍符合当前情况。'
    from user_profile.domains import DOMAIN_FIELDS
    labels = DOMAIN_FIELDS['home_energy'][2]
    usage = (main_profile.get('behavior_profile') or {}).get('home_energy_usage') or {}
    units = {'home_size_sqm': '㎡', 'monthly_electricity_bill': '元/月',
             'monthly_water_bill': '元/月', 'monthly_gas_bill': '元/月',
             'ac_temp_setting': '℃', 'shower_minutes': '分钟/次',
             'shower_flow_lpm': 'L/min', 'showers_per_person_week': '次/人/周',
             'water_price_per_m3': '元/m³', 'family_size': '人'}
    fields = []
    for key in FIELDS:
        value = getattr(profile, key)
        if value is None or value == '' or value == []:
            answer = (usage.get('_intake') or {}).get(key) or {}
            if answer.get('status') in ('unknown', 'skipped'):
                fields.append({'name': key, 'label': labels.get(key, key), 'value': None,
                    'display': '暂不清楚' if answer['status'] == 'unknown' else '已跳过',
                    'status': answer['status'], 'source_label': '补充问答',
                    'updated_at': answer.get('updated_at')})
            continue
        evidence = (usage.get('_evidence') or {}).get(key) or {}
        matches = type(evidence.get('value')) is type(value) and evidence.get('value') == value
        if key == 'appliances' and isinstance(evidence.get('value'), list):
            matches = normalize_appliances(evidence['value']) == value
        source = evidence.get('source', 'legacy_profile') if matches else 'legacy_profile'
        status = evidence.get('status', 'confirmed') if matches and source in ('chat_explicit', 'user_form') else 'unconfirmed'
        estimated = status == 'estimated'
        display = '、'.join(str(v) for v in value) if isinstance(value, list) else '是' if value is True else '否' if value is False else str(value)
        fields.append({'name': key, 'label': labels.get(key, key), 'value': deepcopy(value),
            'display': ('约 ' if estimated else '') + display + (' ' + units[key] if key in units else ''),
            'source': source, 'source_label': {'chat_explicit': '对话明确提供', 'user_form': '用户表单'}.get(source, sources.get(key, '家庭记录')),
            'status': status, 'estimated': estimated, 'period': evidence.get('period') if matches else None,
            'observed_at': evidence.get('observed_at') if matches else None,
            'confirmed_at': evidence.get('confirmed_at') if matches else None})
    return {'summary': summary, 'known_fields': list(sources), 'missing_fields': missing,
            'fields': fields, 'revision': main_profile.get('updated_at', '')}


def resolve_profile(user_id, main_profile, stored=None):
    """Refresh from current main profile on every turn, not just first use."""
    raw = stored.to_dict() if stored else {'user_id': user_id}
    sources = {k: '家庭画像记录' for k in FIELDS if raw.get(k) not in (None, '', [])}
    usage = (main_profile.get('behavior_profile') or {}).get('home_energy_usage') or {}
    # Canonical answer states survive a missing/stale household snapshot.
    raw['intake_answers'] = {**(raw.get('intake_answers') or {}), **(usage.get('_intake') or {})}
    for key, answer in raw['intake_answers'].items():
        if isinstance(answer, dict) and answer.get('status') == 'answered':
            raw['declined_intake_fields'] = [f for f in raw.get('declined_intake_fields', []) if f != key]
    for key in FIELDS:
        if key in usage:  # Explicit false, zero and empty list must replace old values.
            raw[key] = deepcopy(usage[key])
            if usage[key] is None:
                # A confirmed clear must survive a failed/stale snapshot refresh.
                raw['intake_answers'].pop(key, None)
                raw['declined_intake_fields'] = [field for field in raw.get('declined_intake_fields', []) if field != key]
                raw['confirmed_fields'] = [field for field in raw.get('confirmed_fields', []) if field != key]
            ev = (usage.get('_evidence') or {}).get(key) or {}
            sources[key] = '历史账号家庭画像（待核对）' if ev.get('source') == 'legacy_account_recovery' and ev.get('value') == usage[key] else '主画像中的家庭信息'
            if ev.get('status') == 'estimated' and ev.get('value') == usage[key]:
                sources[key] += '（用户提供约数）'
    basic = main_profile.get('basic_info') or {}
    family = basic.get('family_type')
    # family_type 是粗分类(onboarding),只在 home_energy_usage 未提供精确 family_size 时才应用。
    # 精确值(聊天 hints/确认写入 usage)优先;family_type 仍可覆盖旧的 stored 值。
    if 'family_size' not in usage:
        if str(family) in ('1', '2', '3', '4'):
            raw['family_size'] = int(family)
            sources['family_size'] = '用户填写的家庭人数'
        elif family == '3-4':
            if raw.get('family_size') not in (3, 4):
                raw['family_size'] = None
        elif family == '5+':
            # A category is not an exact number for savings calculations.
            if not isinstance(raw.get('family_size'), int) or raw['family_size'] < 5:
                raw['family_size'] = None
    if basic.get('region'):
        from .policies import CITY_TIER_PRICING, COARSE_REGIONS
        region_value = str(basic['region']).strip()
        region = region_value.lower()
        raw['city'] = region_value
        matched = False
        for key, pricing in CITY_TIER_PRICING.items():
            if key != 'default' and any(alias.lower() in region for alias in pricing.city_aliases):
                raw['city'] = key
                matched = True
                break
        if not matched and region_value in COARSE_REGIONS:
            # 粗略分区(华东/华北等)没有独立阶梯电价,回退到全国平均档,避免 GUARD_UNKNOWN_CITY 拦截。
            raw['city'] = 'default'
        sources['city'] = '用户填写的地区'
    raw['user_id'] = user_id
    raw['appliances'] = normalize_appliances(raw.get('appliances') or [])
    for key in ('already_doing', 'excluded_actions'):
        if raw.get(key) is None:
            raw[key] = []
    if raw.get('uses_gas') is False and isinstance(raw.get('appliances'), list):
        raw['appliances'] = [a for a in raw['appliances'] if '燃气' not in a]
    return HouseholdProfile.from_dict(raw), sources


def refresh_household_snapshot(manager, user_id, *, expected_family_size=None):
    """Refresh the derived household row after a canonical family correction."""
    from .household_store import load_profile, save_profile

    profile, _ = resolve_profile(
        user_id, manager.get_profile(user_id, refresh=True), load_profile(user_id))
    if (expected_family_size is not None
            and profile.family_size != expected_family_size):
        return False
    return bool(save_profile(user_id, profile))


def resolve_via_ontology(user_id, main_profile, stored=None):
    """P13 升级版 resolve:返回 (profile, sources, violations)

    与 resolve_profile 行为一致,只是在末尾追加 ontology 不变量校验。
    校验失败时 violations 不为空(profile 仍返回,让调用方决定如何处理)。
    """
    from agent.ontology import validate_profile as _validate

    profile, sources = resolve_profile(user_id, main_profile, stored)
    profile_dict = profile.to_dict()
    ok, violations = _validate(profile_dict)
    return profile, sources, violations


def remember_confirmed(manager, user_id, profile, hints, *, source='chat_explicit', observed_at=None,
                       source_text=None, evidence_by_field=None):
    """Write only this turn's explicit changes, with field-level provenance."""
    keys = {key for key in set(hints) & set(FIELDS) if getattr(profile, key) is not None}
    if hints.get('restored_actions'):
        keys.update(('already_doing', 'excluded_actions'))
    if hints.get('removed_appliances'):
        keys.add('appliances')
    if 'uses_gas' in keys:
        keys.add('appliances')
    if not keys:
        return True
    result = {}
    def mutate(current):
        behavior = current.get('behavior_profile') or {}
        usage = behavior.get('home_energy_usage') or {}
        evidence = usage.get('_evidence') or {}
        now = datetime.now().isoformat()
        intake = deepcopy(usage.get('_intake') or {})
        for key in keys:
            previous = evidence.get(key) or {}
            if isinstance((evidence_by_field or {}).get(key), dict):
                metadata = deepcopy(evidence_by_field[key])
            elif source_text is not None:
                from user_profile.domain_mining import measurement_metadata
                metadata = measurement_metadata(source_text, key)
            elif previous.get('value') == getattr(profile, key) and previous.get('status') == 'estimated':
                metadata = {k: previous[k] for k in ('estimated', 'status', 'period') if k in previous}
            else:
                from user_profile.domain_mining import measurement_metadata
                metadata = measurement_metadata('', key)
            usage[key] = deepcopy(getattr(profile, key))
            evidence[key] = {'source': source, 'confirmed_at': now,
                             'value': deepcopy(usage[key]),
                             'estimated': bool(metadata.get('estimated')),
                             'status': 'estimated' if metadata.get('estimated') or metadata.get('status') == 'estimated' else 'confirmed',
                             **({'period': metadata['period']} if metadata.get('period') else {})}
            if observed_at:
                evidence[key]['observed_at'] = observed_at
            intake[key] = {'status': 'answered', 'updated_at': now}
        usage['_intake'] = intake
        usage['_evidence'] = evidence
        behavior['home_energy_usage'] = usage
        basic = current.get('basic_info') or {}
        if 'family_size' in keys:
            basic['family_type'] = str(profile.family_size) if profile.family_size < 5 else '5+'
        if 'city' in keys:
            basic['region'] = profile.city
        # Keep one current node per field, rather than accumulating contradictory facts.
        from user_profile.profile_graph import UserProfileGraph, ProfileNode, ProfileEdge
        graph = UserProfileGraph.from_dict(current['graph']) if current.get('graph') else UserProfileGraph(user_id)
        for key in keys:
            node_id = 'energy_' + key
            graph.nodes[node_id] = ProfileNode(node_id, 'household_fact',
                {'field': key, 'value': deepcopy(usage[key]), 'source': source,
                 **({'observed_at': observed_at} if observed_at else {})}, now, now)
            if not any(e.source == 'user_' + user_id and e.target == node_id for e in graph.edges):
                graph.edges.append(ProfileEdge('user_' + user_id, node_id, 'HAS_HOUSEHOLD_FACT', created_at=now))
        current['basic_info'] = basic
        current['behavior_profile'] = behavior
        current['graph'] = graph.to_dict()
        result['intake'] = intake

    saved = manager.mutate_profile(user_id, mutate)
    if saved:
        profile.intake_answers.update({key: deepcopy(result['intake'][key]) for key in keys})
        profile.declined_intake_fields = [key for key in profile.declined_intake_fields if key not in keys]
    return saved


def remember_intake_status(manager, user_id, profile, fields, status):
    """Persist a declined question, never a fabricated numeric household value."""
    if status not in ('unknown', 'skipped'):
        raise ValueError('invalid_intake_status')
    result = {}
    def mutate(current):
        behavior = current.get('behavior_profile') or {}
        usage = behavior.get('home_energy_usage') or {}
        intake = deepcopy(usage.get('_intake') or {})
        now = datetime.now().isoformat()
        for key in set(fields) & set(FIELDS):
            intake[key] = {'status': status, 'updated_at': now}
        usage['_intake'] = intake
        behavior['home_energy_usage'] = usage
        current['behavior_profile'] = behavior
        result['intake'] = intake

    saved = manager.mutate_profile(user_id, mutate)
    if saved:
        for key in set(fields) & set(FIELDS):
            profile.intake_answers[key] = deepcopy(result['intake'][key])
            if key not in profile.declined_intake_fields:
                profile.declined_intake_fields.append(key)
    return saved


def describe_basis(profile):
    facts = []
    if profile.family_size:
        facts.append(f'{profile.family_size}人家庭')
    if profile.appliances:
        facts.append('设备：' + '、'.join(profile.appliances))
    if profile.uses_gas is False:
        facts.append('不使用燃气')
    facts.append({'comfort': '保持舒适优先', 'money': '省钱优先', 'easy': '少折腾优先'}.get(profile.priority, '按当前偏好'))
    if profile.already_doing or profile.excluded_actions:
        facts.append('避开已在做或明确排除的措施')
    return '这次按你的当前画像安排：' + '；'.join(facts) + '。如有变化，直接在对话里告诉我。'
