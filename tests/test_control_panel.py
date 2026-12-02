from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sys
import time

import pytest

from control_panel import runner


def wait_for(job, predicate):
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        snapshot = job.snapshot()
        if predicate(snapshot):
            return snapshot
        time.sleep(.02)
    pytest.fail(f'Timed out: {job.snapshot()}')


@pytest.mark.parametrize('action,options,expected', [
    ('smoke', {}, ['smoke']),
    ('run', {'with_mining': True}, ['run', '--with-mining']),
    ('smoke', {'with_mining': True}, ['smoke', '--with-mining']),
    ('refresh', {}, ['refresh']),
    ('olap', {'smoke': True}, ['olap', '--smoke']),
    ('mine', {'smoke': True}, ['mine', '--smoke']),
    ('mine', {}, ['mine']),
])
def test_commands(action, options, expected):
    command = runner.build_command(action, **options)
    assert command[:2] == [sys.executable, '-u']
    assert Path(command[2]) == runner.ROOT / 'run_pipeline.py'
    assert command[3:] == expected


@pytest.mark.parametrize('action,options', [
    ('ui', {}), ('stage', {}), ('run; echo unsafe', {}),
    ('mine', {'with_mining': True}), ('refresh', {'with_mining': True}),
    ('run', {'smoke': True}), ('smoke', {'smoke': True}),
])
def test_invalid_commands_never_launch(monkeypatch, action, options):
    def unexpected(*args, **kwargs):
        pytest.fail('invalid command launched a process')
    monkeypatch.setattr(runner.subprocess, 'Popen', unexpected)
    with pytest.raises(ValueError):
        runner.Runner().start(action, **options)


def fixture_command(monkeypatch, source):
    monkeypatch.setattr(runner, 'build_command', lambda *a, **k: [sys.executable, '-u', '-c', source])


def test_streams_both_outputs_before_exit_and_retains_result(monkeypatch):
    fixture_command(monkeypatch, "import sys,time; print('first'); print('error line',file=sys.stderr); time.sleep(.6); print('last')")
    job = runner.Runner()
    job.start('smoke')
    active = wait_for(job, lambda s: 'error line' in s.output)
    assert active.running
    assert 'first' in active.output
    done = wait_for(job, lambda s: not s.running)
    assert done.returncode == 0
    assert 'last' in done.output
    assert job.snapshot() == done


def test_only_one_concurrent_start_and_can_restart(monkeypatch):
    fixture_command(monkeypatch, 'import time; time.sleep(.4)')
    job = runner.Runner()
    def attempt():
        try:
            job.start('smoke')
            return True
        except RuntimeError:
            return False
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(lambda _: attempt(), range(2))) == [False, True]
    wait_for(job, lambda s: not s.running)
    job.start('smoke')
    assert wait_for(job, lambda s: not s.running).returncode == 0


def test_nonzero_exit_and_bounded_output(monkeypatch):
    fixture_command(monkeypatch, "import sys; [print(i) for i in range(2010)]; sys.exit(7)")
    job = runner.Runner()
    job.start('smoke')
    done = wait_for(job, lambda s: not s.running)
    assert done.returncode == 7
    assert done.output.splitlines() == [str(i) for i in range(10, 2010)]


def test_launch_failure_is_visible_and_can_retry(monkeypatch):
    fixture_command(monkeypatch, "print('recovered')")
    job = runner.Runner()
    with monkeypatch.context() as context:
        def fail(*a, **k):
            raise OSError('launch failed')
        context.setattr(runner.subprocess, 'Popen', fail)
        job.start('smoke')
    assert not job.snapshot().running
    assert job.snapshot().error == 'launch failed'
    assert job.snapshot().returncode is None
    job.start('smoke')
    assert wait_for(job, lambda s: not s.running).output == 'recovered\n'


def test_launch_uses_repo_directory_and_no_shell(monkeypatch):
    original = runner.subprocess.Popen
    calls = []
    def capture(*args, **kwargs):
        calls.append(kwargs)
        return original(*args, **kwargs)
    fixture_command(monkeypatch, 'pass')
    monkeypatch.setattr(runner.subprocess, 'Popen', capture)
    job = runner.Runner()
    job.start('smoke')
    wait_for(job, lambda s: not s.running)
    assert calls[0]['cwd'] == runner.ROOT
    assert calls[0]['shell'] is False
