"""Read-only, package-scoped skill inventory and revision-bound text preview."""
from __future__ import annotations

import hashlib
import inspect
import json
from pathlib import Path, PurePosixPath
import re
import stat
import os
from urllib.parse import quote

from paths import PROJECT_ROOT, SKILL_MARKET_DIR
from . import store
from .catalog import SkillCatalog

MAX_BYTES = 128 * 1024
MAX_FILES = 256
MAX_NODES = 512
MAX_DEPTH = 8
TEXT_EXTENSIONS = {'.md', '.txt', '.py', '.js', '.ts', '.tsx', '.jsx', '.json', '.yaml', '.yml', '.toml', '.ini', '.cfg', '.css', '.html', '.svg', '.sh', '.bat', '.ps1', '.sql', '.csv', '.xml', '.rst', '.lock'}


class FileBrowseError(Exception):
    def __init__(self, code, message, status=400):
        super().__init__(message)
        self.code, self.message, self.status = code, message, status


def _link(source):
    match = re.fullmatch(r'gh:([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)(?:/([^@]+))?(?:@([A-Za-z0-9_./-]+))?', str(source or ''))
    if not match:
        return None
    owner, repo, sub, ref = match.groups()
    return f'https://github.com/{owner}/{repo}' + ('/tree/' + quote(ref or 'main', safe='') + '/' + quote(sub, safe='/') if sub else '')


def _visible(name):
    lower = name.lower()
    return (not name.startswith('.') and lower not in {'__pycache__', 'node_modules', 'credentials', 'credentials.json', 'secrets', 'secrets.json', 'tokens.json'}
            and not lower.endswith(('.pem', '.key', '.db', '.sqlite', '.sqlite3', '.pyc', '.pyo')))


_BUILTIN_SKILL_DIRS = {
    'low_carbon_diet_consumption': 'low-carbon-diet-consumption',
    'ev_and_smart_home_scheduler': 'ev-and-smart-home-scheduler',
    'household_energy_budget': 'household-energy-budget',
    'low_carbon_travel': 'low-carbon-travel',
    'energy_planning': 'energy-planning',
    'policy_query': 'policy-query',
    'profile_intake': 'profile-intake',
    'profile_mining': 'profile-mining',
    'profile_update': 'profile-update',
    'carbon_accounting': 'carbon-accounting',
    'daily_behavior_coaching': 'daily-behavior-coaching',
    'memory_continuity': 'memory-continuity',
    'travel-intent-intake': 'travel-intent-intake',
    'travel_intent_intake': 'travel-intent-intake',
    'travel-route-acquisition': 'travel-route-acquisition',
    'travel_route_acquisition': 'travel-route-acquisition',
    'travel-itinerary-orchestrator': 'travel-itinerary-orchestrator',
    'travel_itinerary_orchestrator': 'travel-itinerary-orchestrator',
    'travel-carbon-audit': 'travel-carbon-audit',
    'travel_carbon_audit': 'travel-carbon-audit',
    'travel-preference-ranker': 'travel-preference-ranker',
    'travel_preference_ranker': 'travel-preference-ranker',
    'travel-behavior-closure': 'travel-behavior-closure',
    'travel_behavior_closure': 'travel-behavior-closure',
    'travel-delivery-presenter': 'travel-delivery-presenter',
    'travel_delivery_presenter': 'travel-delivery-presenter',
    'energy-profile-belief-sync': 'energy-profile-belief-sync',
    'energy_profile_belief_sync': 'energy-profile-belief-sync',
    'energy-tariff-subsidy-lookup': 'energy-tariff-subsidy-lookup',
    'energy_tariff_subsidy_lookup': 'energy-tariff-subsidy-lookup',
    'energy-feasibility-filter': 'energy-feasibility-filter',
    'energy_feasibility_filter': 'energy-feasibility-filter',
    'energy-utility-v2-ranker': 'energy-utility-v2-ranker',
    'energy_utility_v2_ranker': 'energy-utility-v2-ranker',
    'energy-behavior-closure': 'energy-behavior-closure',
    'energy_behavior_closure': 'energy-behavior-closure',
    'energy-interactive-reporter': 'energy-interactive-reporter',
    'energy_interactive_reporter': 'energy-interactive-reporter',
    'policy-query-rewriter': 'policy-query-rewriter',
    'policy_query_rewriter': 'policy-query-rewriter',
    'policy-3way-rrf-retriever': 'policy-3way-rrf-retriever',
    'policy_3way_rrf_retriever': 'policy-3way-rrf-retriever',
    'policy-neo4j-ontology-reasoner': 'policy-neo4j-ontology-reasoner',
    'policy_neo4j_ontology_reasoner': 'policy-neo4j-ontology-reasoner',
    'policy-boundary-evidence-gate': 'policy-boundary-evidence-gate',
    'policy_boundary_evidence_gate': 'policy-boundary-evidence-gate',
    'energy-saving-verification': 'energy-saving-verification',
    'energy_saving_verification': 'energy-saving-verification',
    'personal-carbon-account': 'personal-carbon-account',
    'personal_carbon_account': 'personal-carbon-account',
    'regional-policy-matching': 'regional-policy-matching',
    'regional_policy_matching': 'regional-policy-matching',
    'carbon-evidence-reconciler': 'carbon-evidence-reconciler',
    'carbon_evidence_reconciler': 'carbon-evidence-reconciler',
    'door-to-door-travel': 'door-to-door-travel',
    'door_to_door_travel': 'door-to-door-travel',
    'behavior-change-review': 'behavior-change-review',
    'behavior_change_review': 'behavior-change-review',
    'home-energy-read': 'home-energy-read',
    'home_energy_read': 'home-energy-read',
    'appliance-lifecycle-cost': 'appliance-lifecycle-cost',
    'appliance_lifecycle_cost': 'appliance-lifecycle-cost',
    'green-consumption-lca': 'green-consumption-lca',
    'green_consumption_lca': 'green-consumption-lca',
    'low-carbon-diet-swap': 'low-carbon-diet-swap',
    'low_carbon_diet_swap': 'low-carbon-diet-swap',
}


def _reparse(path):
    return path.is_symlink() or getattr(path, 'is_junction', lambda: False)()


class SkillFiles:
    def __init__(self, catalog=None, project_root=None, installed_root=None, builtin_resolver=None):
        self.catalog = catalog or SkillCatalog()
        self.project = Path(project_root or PROJECT_ROOT).absolute()
        self.installed = Path(installed_root or SKILL_MARKET_DIR / 'installed').absolute()
        self.builtin_resolver = builtin_resolver or self._builtin_file

    @staticmethod
    def _builtin_file(name):
        from agent.skills import get_skill_executor
        skill = get_skill_executor().get(name)
        return Path(inspect.getfile(type(skill))) if skill else None

    def _entry(self, entry_id):
        if not isinstance(entry_id, str) or not re.fullmatch(r'skill-[0-9a-f]{24}', entry_id):
            raise FileBrowseError('BAD_REQUEST', '技能标识无效。')
        for entry in self.catalog.all_entries():
            if entry.get('entry_id') == entry_id:
                return entry
        for scope in ('builtin', 'local', 'installed'):
            try:
                for entry in self.catalog.all_entries(scope=scope):
                    if entry.get('entry_id') == entry_id:
                        return entry
            except TypeError:
                break
        raise FileBrowseError('NOT_FOUND', '技能不存在，请刷新目录。', 404)

    def _origins(self, entry):
        result = []
        for origin in entry.get('origins') or [entry]:
            item = {k: str(origin.get(k) or '') for k in ('scope', 'name', 'version', 'source')}
            item['origin_id'] = hashlib.sha256(json.dumps(item, sort_keys=True).encode()).hexdigest()[:24]
            item['label'] = f"{item['scope']} · {item['name']} · v{item['version'] or '-'}"
            result.append(item)
        return sorted(result, key=lambda o: ({'installed': 0, 'local': 1, 'system': 2, 'builtin': 3, 'remote': 4}.get(o['scope'], 5), o['name']))

    def _package(self, origin):
        scope, name = origin['scope'], origin['name']
        if scope == 'system' and origin['source'] == f'system:skills/.system/{name}':
            path = self.project / 'skills' / '.system' / name
            bases, single = [self.project / 'skills' / '.system'], False
        elif scope == 'local' and origin['source'].startswith('local:'):
            path = Path(origin['source'][6:])
            if not path.is_absolute():
                path = self.project / path
            bases = [self.project / 'skills', self.project / '.agents' / 'skills']
            single = False
        elif scope == 'installed':
            record = store.get_install(name)
            if not record or str(record.get('version') or '') != origin['version'] or record.get('source', '') != origin['source']:
                raise FileBrowseError('CONFLICT', '安装版本已改变，请刷新。', 409)
            path = Path(record.get('path') or '')
            bases, single = [self.installed], False
        elif scope == 'builtin':
            slug = _BUILTIN_SKILL_DIRS.get(name)
            skill_dir = (self.project / 'skills' / slug) if slug else None
            if skill_dir and skill_dir.is_dir() and (skill_dir / 'SKILL.md').is_file():
                path, bases, single = skill_dir, [self.project / 'skills'], False
            else:
                try:
                    path = self.builtin_resolver(name)
                except (OSError, TypeError):
                    path = None
                if path is None:
                    raise FileBrowseError('NOT_FOUND', '未找到内置技能定义文件。', 404)
                path, bases, single = Path(path), [self.project / 'src' / 'agent' / 'skills'], True
        else:
            return None, False
        path = path.absolute()
        # Check every lexical ancestor as well as the resolved boundary; junctions
        # inside a package and junction roots must not widen this read capability.
        base = next((b.absolute() for b in bases if path.is_relative_to(b.absolute()) and path != b.absolute()), None)
        if base is None:
            raise FileBrowseError('FORBIDDEN', '技能文件不在可浏览的包目录内。', 403)
        if any(_reparse(p) for p in [base, path, *path.parents]):
            raise FileBrowseError('FORBIDDEN', '不支持浏览链接或重定向目录。', 403)
        if not path.exists():
            raise FileBrowseError('NOT_FOUND', '技能包文件已不存在。', 404)
        if not path.resolve().is_relative_to(base.resolve()):
            raise FileBrowseError('FORBIDDEN', '技能包位置无效。', 403)
        return path, single

    def _select(self, entry_id, origin_id):
        entry = self._entry(entry_id)
        origins = self._origins(entry)
        origin = next((o for o in origins if o['origin_id'] == origin_id), None) if origin_id else origins[0] if origins else None
        if origin is None:
            raise FileBrowseError('NOT_FOUND', '所选技能来源不存在。', 404)
        return entry, origins, origin

    @staticmethod
    def _public_origin(origin):
        return {k: origin[k] for k in ('origin_id', 'scope', 'name', 'version', 'label')}

    def inventory(self, entry_id, origin_id=None):
        entry, origins, origin = self._select(entry_id, origin_id)
        result = {'entry_id': entry_id, 'origins': [self._public_origin(o) for o in origins], 'origin_id': origin['origin_id'],
                  'version': origin['version'], 'files': [], 'truncated': False}
        package, single = self._package(origin)
        if package is None:
            result.update(available=False, reason='远程技能尚未下载，当前没有本地文件快照。', source_url=_link(origin['source']))
            return result
        result['available'] = True
        def children(folder, depth):
            from itertools import islice
            entries = list(islice(folder.iterdir(), MAX_NODES + 1))
            if len(entries) > MAX_NODES:
                result['truncated'] = True
            return [(p, depth) for p in sorted(entries[:MAX_NODES], reverse=True)]
        stack = [(package, 0)] if single else children(package, 0)
        seen = 0
        while stack:
            path, depth = stack.pop(); seen += 1
            if seen > MAX_NODES or len(result['files']) >= MAX_FILES:
                result['truncated'] = True; break
            if not _visible(path.name) or _reparse(path):
                continue
            if path.is_dir():
                if depth >= MAX_DEPTH:
                    result['truncated'] = True
                else:
                    stack.extend(children(path, depth + 1))
                continue
            if not path.is_file():
                continue
            rel = path.name if single else path.relative_to(package).as_posix()
            size = path.stat().st_size
            item = {'path': rel, 'size': size, 'previewable': False, 'sha256': None}
            if size <= MAX_BYTES:
                with path.open('rb') as stream:
                    body = stream.read(MAX_BYTES + 1)
                if len(body) > MAX_BYTES:
                    item.update(size=len(body), reason='文件超过128KiB预览上限。')
                    result['files'].append(item)
                    continue
                item['sha256'] = hashlib.sha256(body).hexdigest()
                try:
                    text = body.decode('utf-8-sig')
                    item['previewable'] = '\x00' not in text and (path.suffix.lower() in TEXT_EXTENSIONS or path.name.lower() in {'license', 'notice', 'dockerfile'})
                except UnicodeError:
                    pass
            item['reason'] = '' if item['previewable'] else '文件超过128KiB预览上限。' if size > MAX_BYTES else '此文件不提供文本预览。'
            result['files'].append(item)
        # For builtin skills backed by a 3-tier skills/<slug>/ dir, also expose the host impl under impl/<file>
        if origin['scope'] == 'builtin' and not single:
            try:
                impl_path = self.builtin_resolver(origin['name'])
            except (OSError, TypeError):
                impl_path = None
            if impl_path and Path(impl_path).is_file():
                impl_path = Path(impl_path).absolute()
                skills_src_base = (self.project / 'src' / 'agent' / 'skills').absolute()
                if impl_path.is_relative_to(skills_src_base) and not _reparse(impl_path):
                    sz = impl_path.stat().st_size
                    if sz <= MAX_BYTES:
                        body = impl_path.read_bytes()
                        result['files'].append({
                            'path': f'impl/{impl_path.name}',
                            'size': len(body),
                            'previewable': True,
                            'sha256': hashlib.sha256(body).hexdigest(),
                            'reason': '',
                        })
        result['files'].sort(key=lambda item: (item['path'].lower() != 'skill.md', item['path'].startswith('impl/'), item['path'].lower()))
        return result

    def read(self, entry_id, origin_id, relative, expected_sha):
        if (not isinstance(relative, str) or not relative or len(relative) > 512 or '\\' in relative or ':' in relative
                or '%' in relative or any(ord(c) < 32 for c in relative) or relative.startswith('/')
                or any(p in ('', '.', '..') or not _visible(p) for p in relative.split('/'))):
            raise FileBrowseError('BAD_REQUEST', '文件相对路径无效。')
        if not isinstance(expected_sha, str) or not re.fullmatch(r'[0-9a-f]{64}', expected_sha):
            raise FileBrowseError('BAD_REQUEST', '请先读取当前文件目录与校验和。')
        inventory = self.inventory(entry_id, origin_id)
        item = next((f for f in inventory['files'] if f['path'] == relative), None)
        if item is None:
            raise FileBrowseError('NOT_FOUND', '文件不存在或不在可浏览目录内。', 404)
        if not item['previewable']:
            raise FileBrowseError('BAD_REQUEST', item['reason'], 413 if item['size'] > MAX_BYTES else 415)
        if item['sha256'] != expected_sha:
            raise FileBrowseError('CONFLICT', '文件已更新，请刷新文件目录。', 409)
        _, _, origin = self._select(entry_id, inventory['origin_id'])
        package, single = self._package(origin)
        if origin['scope'] == 'builtin' and not single and relative.startswith('impl/'):
            impl_path = self.builtin_resolver(origin['name'])
            if not impl_path or Path(impl_path).name != PurePosixPath(relative).name:
                raise FileBrowseError('NOT_FOUND', '内置实现文件不存在。', 404)
            path = Path(impl_path).absolute()
            skills_src_base = (self.project / 'src' / 'agent' / 'skills').absolute()
            if _reparse(path) or not path.resolve().is_relative_to(skills_src_base.resolve()):
                raise FileBrowseError('FORBIDDEN', '文件链接不允许读取。', 403)
        else:
            path = package if single else package.joinpath(*PurePosixPath(relative).parts)
            if _reparse(path) or any(_reparse(p) for p in path.parents if p.is_relative_to(package)) or not path.resolve().is_relative_to(package.resolve() if not single else package.parent.resolve()):
                raise FileBrowseError('FORBIDDEN', '文件链接不允许读取。', 403)
        with path.open('rb') as stream:
            if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                raise FileBrowseError('FORBIDDEN', '仅允许读取普通文件。', 403)
            body = stream.read(MAX_BYTES + 1)
        if len(body) > MAX_BYTES or hashlib.sha256(body).hexdigest() != expected_sha:
            raise FileBrowseError('CONFLICT', '文件读取期间已改变，请刷新目录。', 409)
        return {'entry_id': entry_id, 'origin_id': inventory['origin_id'], 'version': inventory['version'], 'path': relative,
                'size': len(body), 'sha256': expected_sha, 'content': body.decode('utf-8-sig'), 'read_only': True}
