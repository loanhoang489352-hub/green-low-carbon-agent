"""Directional retrieval candidates. Never issue a factual assertion from an edge."""
import hashlib
import re

VERSION = 'green-semantic-v1'
LABELS = {'connects_to': '接驳', 'replaces': '替代', 'measures': '衡量',
          'has_factor': '有核算因子', 'depends_on': '计算依赖', 'affects': '影响',
          'offsets': '抵消', 'reduces': '减少', 'improves_efficiency_of': '节能对象'}


def _claims(line):
    if re.search(r'电力(?:平均|消费)?(?:二氧化碳)?排放因子', line):
        yield 'resource', '电', 'has_factor', 'metric', '排放因子'
    if re.search('节电(?:kWh)?(?:避免排放kgCO2)?=.*(?:kWh|电量)', line, re.I):
        yield 'action', '节电', 'depends_on', 'resource', '电'
    if re.search('年节水m³=.*花洒流量', line):
        yield 'action', '节水', 'depends_on', 'resource', '水'
    if re.search('节电kWh=节水m³.*温升.*热效率', line):
        yield 'action', '节水', 'affects', 'action', '节电'
    if re.search('碳排放的基础公式是.*活动量.*排放因子', line):
        yield 'concept', '碳排放', 'depends_on', 'metric', '排放因子'
    for m in re.finditer(r'(公交|地铁|步行|骑行)(?:换乘|接驳|转乘|[+＋])(公交|地铁|步行|骑行)', line):
        yield 'action', m[1], 'connects_to', 'action', m[2]
    for m in re.finditer(r'(步行|骑行|公交|地铁|高铁|自行车)(?:替代|代替|取代)(?:短途)?(私家车|飞机|飞行|高铁|自行车)', line):
        yield 'action' if m[1] in ('步行','骑行','公交','地铁') else 'transport_mode', m[1], 'replaces', 'transport_mode', ('飞机' if m[2]=='飞行' else m[2])
    for m in re.finditer(r'(步行|骑行|公交|地铁|节电|节水)(?:可以|有助于|能|可)?(?:降低|减少)(碳排放量|碳排放|碳足迹)', line):
        yield 'action', m[1], 'reduces', ('metric' if m[2]=='碳排放量' else 'concept'), m[2]
    if re.search('碳足迹(?:是指|关注|衡量).{0,45}温室气体(?:排放|影响)', line):
        yield 'concept', '碳足迹', 'measures', 'concept', '温室气体'
    if re.search('碳中和是指.{0,45}抵消.{0,12}碳排放量', line):
        yield 'concept', '碳中和', 'offsets', 'metric', '碳排放量'
    for m in re.finditer(r'(空调|冰箱|热水器|照明|洗衣机)(?:的)?(?:节电技巧|节电方法|节电措施|节电建议)', line):
        yield 'action', '节电', 'improves_efficiency_of', 'household_device', m[1]


def extract(content, ontology):
    labels = ontology.labels_by_type()
    body = content[:24000].replace('\r\n', '\n')
    if body.startswith('---\n'):
        body = body.partition('\n---\n')[2]
    found = {}
    heading = ''
    for raw in re.split(r'[。！；\n]', body):
        line = raw.strip()
        original = line
        if line.startswith('#'):
            heading = line.lstrip('# ').strip()
        if heading == '家电节电参考' and line.startswith('|'):
            action = line.split('|')[1].strip()
            device = next((d for d in labels.get('household_device', ()) if action.startswith(d)), None)
            if device and re.search('温度调高|清洗|更换|调节|定时|替换', action):
                line = f'家电节电参考 {device}节电措施 {action}'
        if not 3 <= len(line) <= 180 or re.search(
                r'[|?？]|https?://|不|未|无|禁止|否认|取消|避免|错误|谣言|暂停|请勿|能否|是否|假设|不得|难以|可能|并非', line):
            continue
        for a, left, predicate, b, right in _claims(re.sub(r'[\s*]', '', line)):
            key = (a+':'+left, predicate, b+':'+right)
            if (key in found or left == right or left not in labels.get(a, ())
                    or right not in labels.get(b, ()) or not ontology.relation_allowed(predicate, a, b)):
                continue
            fingerprint = hashlib.sha256('\n'.join((*key, original)).encode()).hexdigest()
            found[key] = dict(source=key[0], target=key[2], kind=predicate,
                              fingerprint=fingerprint, passage=original)
            if len(found) >= 16:
                return list(found.values())
    return list(found.values())


UPSERT = """UNWIND $rows AS row
MATCH (d:KnowledgeDocument {id:row.document_id, content_hash:row.digest, ontology_version:$version})
MATCH (a:OntologyTerm {key:row.source, ontology_version:$version})
MATCH (b:OntologyTerm {key:row.target, ontology_version:$version})
MERGE (a)-[e:SEMANTIC_CANDIDATE {managed_by:$owner, document_id:d.id, kind:row.kind}]->(b)
SET e.status='unverified', e.content_hash=row.digest, e.ontology_version=$version,
    e.fingerprint=row.fingerprint, e.passage=row.passage
RETURN count(e) AS matched"""


def project_semantics(client, root, docs, ontology):
    rows = []
    for doc in docs:
        path = root / doc['path']
        if not path.is_file() or path.is_symlink() or not path.resolve().is_relative_to(root.resolve()):
            continue
        text = path.read_text(encoding='utf-8', errors='replace')
        digest = hashlib.sha256(text.encode()).hexdigest()
        if digest == doc['content_hash']:
            rows.extend(dict(edge, document_id=doc['id'], digest=digest) for edge in extract(text, ontology))
    count = 0
    for i in range(0, len(rows), 50):
        result = client.run(UPSERT, dict(rows=rows[i:i+50], version=ontology.version, owner=VERSION))
        for res in result.get('results') or []:
            count += sum(item['row'][0] for item in res['data'])
    return count


def validate_edges(content, ontology, anchors, candidates):
    if not isinstance(candidates, list):
        return []
    expected = [c for c in candidates[:32] if isinstance(c, list) and len(c) == 4]
    if not expected:
        return []
    result = []
    for edge in extract(content, ontology):
        a, b = (edge[k].split(':')[1] for k in ('source','target'))
        if (a in anchors or b in anchors) and [edge[k] for k in ('source','kind','target','fingerprint')] in expected:
            result.append({'from':a, 'to':b, 'kind':edge['kind'], 'predicate':LABELS[edge['kind']],
                           'status':'unverified', 'passage':edge['passage']})
    return result[:3]
