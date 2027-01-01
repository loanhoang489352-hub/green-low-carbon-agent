import json
import sys
from pathlib import Path
from unittest.mock import patch
import unittest

ROOT = Path(__file__).resolve().parents[1]

class TestReady(unittest.TestCase):
    def test_history(self):
        with patch.object(sys, 'path', [str(ROOT / 'scripts'), *sys.path]):
            from publish_revisions1220 import verification_summary
        for name, expected in [('verification-first', False), ('verification', True)]:
            data = json.loads((ROOT / f'docs/research/revisions1220/{name}.json').read_text(encoding='utf8'))
            self.assertEqual(verification_summary(data['checks'], data), dict(http_ok=True, all_ok=expected))
        for checks, state in [({}, data), ({'a': {'ok':False}}, data), (data['checks'], {}), (data['checks'], dict(data,status='stopped'))]:
            self.assertFalse(verification_summary(checks, state)['all_ok'])

if __name__ == '__main__':
    unittest.main()
