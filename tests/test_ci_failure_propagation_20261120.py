"""Execute actual workflow test steps with failing/successful test executables."""
import os
from pathlib import Path
import shutil
import subprocess

import pytest
import yaml


ROOT = Path(__file__).resolve().parents[1]


def bash_executable():
    if os.name != 'nt':
        return shutil.which('bash')
    git = shutil.which('git')
    if git:
        candidate = Path(git).parents[1] / 'bin' / 'bash.exe'
        if candidate.is_file():
            return str(candidate)
    return None


def workflow_test_steps():
    for path in sorted((ROOT / '.github/workflows').glob('*.yml')):
        workflow = yaml.safe_load(path.read_text(encoding='utf-8'))
        for job in workflow.get('jobs', {}).values():
            for step in job.get('steps', []):
                command = step.get('run', '')
                if 'pytest' in command and ('pytest tests/' in command or 'python -m pytest' in command):
                    shell = step.get('shell') or job.get('defaults', {}).get('run', {}).get('shell')
                    shell = shell or workflow.get('defaults', {}).get('run', {}).get('shell')
                    yield pytest.param(command, shell, id=f"{path.stem}-{step['name']}")


@pytest.mark.parametrize('command,shell', list(workflow_test_steps()))
@pytest.mark.parametrize('exit_code', [0, 1])
def test_workflow_step_preserves_test_exit_code(tmp_path, command, shell, exit_code):
    bash = bash_executable()
    if not bash:
        pytest.skip('Bash is required to execute GitHub Linux workflow steps')
    bindir = tmp_path / 'bin'
    bindir.mkdir()
    for name in ('pytest', 'python'):
        stub = bindir / name
        stub.write_text('#!/bin/sh\necho "synthetic test runner"\nexit "$REVIEW_TEST_EXIT"\n', encoding='utf-8')
        stub.chmod(0o755)
    script = tmp_path / 'step.sh'
    script.write_text('export PATH="$PWD/bin:$PATH"\n' + command, encoding='utf-8')
    # GitHub's implicit Linux bash uses -e; explicit `shell: bash` also sets pipefail.
    args = [bash, '--noprofile', '--norc', '-e']
    if shell == 'bash':
        args += ['-o', 'pipefail']
    result = subprocess.run([*args, str(script)], cwd=tmp_path,
                            env={**os.environ, 'REVIEW_TEST_EXIT': str(exit_code)},
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=20)
    assert b'synthetic test runner' in result.stdout, result.stdout.decode(errors='replace')
    assert (result.returncode == 0) == (exit_code == 0), result.stdout.decode(errors='replace')
