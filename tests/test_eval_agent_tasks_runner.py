"""The task regression gate must fail closed when a case cannot run."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from eval_agent_tasks import run_case, summarize  # noqa: E402


def test_missing_case_is_a_recorded_failure_not_a_pass(tmp_path):
    case = {
        'case_id': 'missing_case_probe', 'domain': 'travel', 'tier': 'contract',
        'nodeid': 'tests/test_travel_plan_check_20261130.py::test_not_a_real_case',
    }
    result = run_case(case, 1, tmp_path, 30)
    assert result['passed'] is False
    assert result['exit_code'] != 0
    assert (tmp_path / result['log']).is_file()
    assert summarize([result], 1, 1)['pass_k_cases'] == 0
