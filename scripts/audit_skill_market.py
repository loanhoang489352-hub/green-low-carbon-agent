"""Read-only inventory of product, system and research skill directories."""
from __future__ import annotations

import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from skill_market.quality import assess_local_package


def audit(root=ROOT):
    rows = []
    for source, base in (('product', root / 'skills'), ('system', root / 'skills' / '.system'),
                         ('research', root / '.agents' / 'skills')):
        for pkg in sorted(p for p in base.iterdir() if p.is_dir()) if base.is_dir() else ():
            if source == 'product' and pkg.name == '.system':
                continue
            problems = assess_local_package(pkg, system=source == 'system')
            rows.append({'source': source, 'name': pkg.name,
                         'admitted': source != 'research' and not problems,
                         'reasons': problems if source != 'research' else ['research_only']})
    return rows


if __name__ == '__main__':
    print(json.dumps(audit(), ensure_ascii=False, indent=2))
