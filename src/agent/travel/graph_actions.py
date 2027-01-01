"""Use graph documents as topic hints only. All particulars come from verified legs."""
import math
import re

from .mode_constraint import MODE_TYPES
from .plan_check import check_plan


TOPICS = frozenset(('公交', '地铁', '步行', '高铁', '骑行'))
SHORT = '短途步行'
BUS = '公交接步行'
METRO = '地铁接步行'
TRANSFER = '公交换地铁'


def graph_topics(graph):
    return {term for hit in graph.get('hits') or () if isinstance(hit, dict)
            for term in hit.get('matched_terms') or () if isinstance(term, str) and term in TOPICS}


def document_signals(graph):
    """Match explicit action wording within a single hash-checked document.

    Lexical MENTIONS edges are unverified. Bare lists, factor tables and co-
    occurrence across documents cannot support a positive ranking signal.
    """
    if graph.get('status') != 'ok':
        return set()
    found = set()
    for hit in (graph.get('hits') or [])[:2]:
        if not isinstance(hit, dict) or not isinstance(hit.get('content'), str):
            continue
        terms = graph_topics({'hits': [hit]})
        # Only checked vocabulary can extend the graph search. An actionable
        # phrase in the document and matching map data are still required.
        for path in hit.get('paths') or []:
            if path.get('from') in terms and path.get('to') in TOPICS:
                terms.add(path['to'])
        extra = []
        for edge in hit.get('relations') or []:
            if (edge.get('kind') == 'connects_to' and edge.get('from') in TOPICS and edge.get('to') in TOPICS
                    and {edge['from'], edge['to']} & terms):
                terms.update((edge['from'],edge['to']))
                extra.append(str(edge.get('passage') or '')[:180])
        excerpt = str(hit.get('passage') or '')[:220] + '\n' + '\n'.join(extra[:3])
        for raw in (hit['content'][:900] + '\n' + excerpt).splitlines():
            line = re.sub(r'[\s*]', '', raw)
            if ('|' in line or re.search('禁止|不宜|不建议|不推荐|避免|不适|不可|取消|暂停|停止|无法|不便|不支持', line)):
                continue
            if '步行' in terms and re.search(r'(?:短途|短距离|[0-9]+公里以内)[:：]?(?:优先)?步行', line):
                found.add(SHORT)
            for a, b, tag in (('公交', '步行', BUS), ('地铁', '步行', METRO), ('公交', '地铁', TRANSFER)):
                if {a, b} <= terms and re.search(
                        f'(?:{a}(?:[+＋]|换乘|接驳){b}|{b}(?:[+＋]|换乘|接驳){a})', line):
                    found.add(tag)
    return found


def _positive(value):
    return type(value) in (float, int) and math.isfinite(value) and value > 0


def route_reminders(journey, mode):
    """Produce the same candidates for the control and treatment arms."""
    if journey.get('choice_stage') or mode not in ('all', 'walking', 'transit'):
        return []
    found = {}
    for day in journey.get('days') or []:
        number = day.get('day')
        if type(number) is not int or number < 1:
            continue
        places = {p['id']: p['place_index'] for p in day.get('places') or []
                  if p.get('id') and type(p.get('place_index')) is int and p['place_index'] > 0}
        for leg in day.get('legs') or []:
            start = places.get(leg.get('origin'))
            if (not start or places.get(leg.get('destination')) != start + 1
                    or leg.get('status') != 'verified'):
                continue
            location = f'第{number}天第{start}站到第{start+1}站'
            routes = leg.get('routes') or []
            for index in check_plan({**leg, 'weather': leg.get('weather') or journey.get('weather')}).eligible_indexes:
                route = routes[index]
                kind = route.get('type')
                if mode != 'all' and kind not in MODE_TYPES[mode]:
                    continue
                km, minutes = route.get('distance_km'), route.get('duration_min')
                if not _positive(km) or not _positive(minutes):
                    continue
                if kind == '步行' and km <= .5:
                    found.setdefault(SHORT, {
                        'action': f'{location}步行约 {km * 1000:.0f} 米，预计 {minutes:g} 分钟。天气和体力允许时可直接走，省去取还车。',
                        'basis': '地图核验的短途步行路线'})
                if kind not in MODE_TYPES['transit']:
                    continue
                parts = route.get('journey_legs') or []
                for first, second in zip(parts, parts[1:]):
                    if {first.get('mode'), second.get('mode')} != {'walking', 'transit'}:
                        continue
                    walk, ride = (first, second) if first['mode'] == 'walking' else (second, first)
                    dist = walk.get('distance_km')
                    if not _positive(dist) or dist > km:
                        continue
                    label = str(ride.get('type') or ride.get('line') or '')
                    if '地铁' in label or kind == '地铁':
                        tag, vehicle = METRO, '地铁'
                    elif '公交' in label or '路' in label or kind == '公交':
                        tag, vehicle = BUS, '公交'
                    else:
                        continue
                    where = '上车前' if walk is first else '下车后'
                    found.setdefault(tag, {
                        'action': f'{location}有一条约 {minutes:g} 分钟的{kind}方案，{vehicle}{where}有一段约 {dist*1000:.0f} 米的步行。出发前核对站口，行李多时预留接驳时间。',
                        'basis': '地图核验的公共交通与步行分段'})
                if kind == '公交+地铁' and any(
                        p.get('mode') == 'transit' and '地铁' in str(p.get('type')) for p in parts
                ) and any(p.get('mode') == 'transit' and '地铁' not in str(p.get('type'))
                          and re.search('公交|路', str(p.get('type'))) for p in parts):
                    found.setdefault(TRANSFER, {
                        'action': f'{location}有一条公交和地铁组合路线，约 {minutes:g} 分钟。换乘前先核对站口与行车方向，减少折返。',
                        'basis': '地图核验的公交和地铁分段'})
    return [(item, tag) for tag, item in found.items()]


def rank_actions(actions, topics, signals=None):
    def priority(item):
        if item['basis'].startswith('本次选择的') or item['basis'] in (
                '本次明确选择', '本次住宿选择', '已确认的出行画像'):
            return 0
        # Production supplies explicit route matches. Topic-only ranking
        # remains available to callers of the original generic utility.
        if signals is not None:
            return 1 if id(item) in signals else 2
        return 1 if any(t in item['action'] for t in topics) else 2
    return sorted(actions, key=priority)


def graph_pair(actions, topics, limit=4, *, route_actions=None, signals=()):
    """Only observed changes to the displayed top-k count as graph impact."""
    matches = None
    if route_actions is not None:
        matches = {id(item): tag for item, tag in route_actions if tag in signals}
    control = rank_actions(actions, set())[:limit]
    observed = rank_actions(actions, topics, matches)[:limit]
    positions = {id(action): index for index, action in enumerate(actions, 1)}
    before = [positions[id(a)] for a in control]
    after = [positions[id(a)] for a in observed]
    impact = {'topics': sorted(topics), 'without_graph': before, 'with_graph': after,
              'changed': observed != control, 'selection_changed': set(before) != set(after),
              'positions_changed': sum(a != b for a, b in zip(before, after))}
    if matches is not None:
        impact.update(signals=sorted(signals), matched_actions=[
            {'index': positions[key], 'topic': tag} for key, tag in matches.items()],
            reason=('已核验的路段与文档提示相符' if impact['changed'] else
                    '相关行动原已优先或受用户选择限制' if matches else
                    '已查路段与提示不匹配' if signals else '缺少明确的出行提示'))
        # Annotate only true promotions. Never claim the document verified
        # the route, or change content in the paired control calculation.
        for index, item in enumerate(observed):
            if id(item) in matches and (item not in control or control.index(item) > index):
                observed[index] = {**item, 'basis': item['basis'] + '，图谱主题仅用于排序'}
    return observed, impact
