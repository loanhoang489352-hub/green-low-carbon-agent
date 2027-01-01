"""Trip-only style choices. Never turn a holiday preference into a profile fact."""
import re

STYLES = {
    'nature': ('生态自然轻旅行', '公园|湿地|植物园|森林|湖|滨水|山|花园',
               ('湖畔或城市公园', '湿地或植物园', '滨水绿道'), '留足休息时间，每天尽量安排一到两站'),
    'culture': ('人文历史深度游', '博物馆|纪念馆|美术馆|古城|古镇|遗址|故居|历史街区',
                ('博物馆与周边街区', '古迹与名人故居', '美术馆或老城'), '同片区场馆串联，提醒核对闭馆日和预约'),
    'compact': ('低碳高效城市游', '公园|博物馆|历史街区',
                ('中心城区步行圈', '轨道沿线景点', '返程方向附近'), '每天集中一个片区，优先少绕行、少换乘'),
}


def choice(text):
    text = str(text or '').strip()
    for code, (name, *_) in STYLES.items():
        if text.startswith(('我选' + name, '改选' + name, '换成' + name, '改为' + name, '选' + name, name)):
            return code
    if text.startswith(('自由组合', '我选自由组合', '改选自由组合', '换成自由组合', '改为自由组合', '选自由组合', '都可以', '随便')):
        return 'flexible'
    if re.search('不想|不要|不去|不喜欢|排除', text):
        return None
    matches = [key for key, pattern in (
        ('nature', '自然风光|生态自然|自然|公园|湿地|山水'),
        ('culture', '人文|历史|博物馆|古迹|文化'),
        ('compact', '高效|紧凑|少绕路|少换乘|少走路')) if re.search(pattern, text)]
    return matches[0] if len(matches) == 1 else None


def nightly_limit(text):
    match = re.search(r'(?:每晚|每夜|一晚|每间夜)\s*(?:预算|上限|不超过|最多|控制在)?\s*([1-9]\d{0,4})\s*(?:元|块|$)', str(text or ''))
    return int(match[1]) if match else None


def options(task, request, profile):
    goal = task.get('goal') or ''
    first = choice(goal)
    reason = '符合本次提到的偏好' if first else ''
    habits = (((profile or {}).get('behavior_profile') or {}).get('travel_habits') or {})
    if not first and isinstance(habits, dict):
        proof = (habits.get('_evidence') or {}).get('commute_mode') or {}
        if (proof.get('status') == 'confirmed' and proof.get('source') in ('chat_explicit', 'user_form')
                and re.search('地铁|公交|公共交通', str(habits.get('commute_mode')))):
            first, reason = 'compact', '你确认过常用公共交通'
    days = min(3, request.get('days') or 1)
    return sorted([dict(code=code, name=name, reason=reason if code == first else '',
                        outline=' · '.join(f'第{i+1}天 {theme}' for i, theme in enumerate(themes[:days])),
                        benefit=benefit)
                   for code, (name, _, themes, benefit) in STYLES.items()],
                  key=lambda item: item['code'] != first)


def prompt(model):
    item = STYLES.get((model or {}).get('trip_style'))
    if not item:
        return ''
    name, _, themes, benefit = item
    return (f'\n本次明确选择{name}。{benefit}。按天参考方向为{"、".join(themes)}。'
            '优先保留用户点名的全部地点、顺序及限制，只对空余位置推荐当地符合风格的真实公共景点。'
            '主题不是地名，不得把主题、假定车站或住宿编入景点列表。')


def annotate(entry, anchor, model, straight_line):
    style = model.get('trip_style')
    if style not in STYLES:
        return
    label, pattern, _, _ = STYLES[style]
    def score(point):
        point.pop('style_reason', None)
        name = point['name']
        distance = (straight_line(anchor['lng'], anchor['lat'], point['lng'], point['lat'])
                    if anchor else None)
        match = re.search(pattern, name)
        if style == 'compact' and distance is not None:
            point['style_reason'] = '按与上一站的直线距离优先排列'
        elif match and style != 'compact':
            point['style_reason'] = f'名称含「{match[0]}」，契合{label}'
        return (0 if match or style == 'compact' else 1, distance or 0)
    if entry.get('candidate_alternatives'):
        entry['candidate_alternatives'].sort(key=score)
    elif entry.get('id'):
        score(entry)

