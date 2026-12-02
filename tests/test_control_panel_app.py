from pathlib import Path

import pytest

AppTest = pytest.importorskip('streamlit.testing.v1', reason='optional UI dependencies are not installed').AppTest

from control_panel.runner import RunSnapshot


APP = Path(__file__).resolve().parents[1] / 'src/control_panel/app.py'


@pytest.fixture
def panel(monkeypatch):
    class FakeRunner:
        state = RunSnapshot()
        calls = []

        def start(self, action, **options):
            self.calls.append((action, options))
            self.state = RunSnapshot(command=('python', action), running=True, output='working')

        def snapshot(self):
            return self.state

    fake = FakeRunner()
    # Patch the shared constructor before the app creates its cached resource.
    import control_panel.runner
    import streamlit as st
    st.cache_resource.clear()
    monkeypatch.setattr(control_panel.runner, 'Runner', lambda: fake)
    yield AppTest.from_file(str(APP)), fake
    st.cache_resource.clear()


def test_default_smoke_launch_and_busy_state(panel):
    app, fake = panel
    app.run()
    assert not app.exception
    assert app.selectbox[0].value == 'Smoke demo'
    assert [item.label for item in app.checkbox] == ['Include mining']
    app.checkbox[0].check().run()
    app.button[0].click().run()
    assert fake.calls == [('smoke', {'smoke': False, 'with_mining': True})]
    assert app.button[0].disabled
    assert app.info[0].value == 'Running'
    # A new browser session receives the same global runner and output.
    second = AppTest.from_file(str(APP)).run()
    assert second.button[0].disabled
    assert any(item.value == 'working' for item in second.code)


@pytest.mark.parametrize('label,action,checkbox', [
    ('Full build', 'run', 'Include mining'),
    ('Refresh', 'refresh', None),
    ('OLAP', 'olap', 'Use smoke warehouse'),
    ('Mining', 'mine', 'Use smoke warehouse'),
])
def test_action_options_and_launch(panel, label, action, checkbox):
    app, fake = panel
    app.run().selectbox[0].select(label).run()
    assert [item.label for item in app.checkbox] == ([checkbox] if checkbox else [])
    if checkbox:
        app.checkbox[0].check().run()
    app.button[0].click().run()
    assert fake.calls == [(action, {'smoke': action in ('olap', 'mine'), 'with_mining': action == 'run'})]


@pytest.mark.parametrize('snapshot,message', [
    (RunSnapshot(command=('python', 'smoke'), returncode=0, output='done'), 'Succeeded'),
    (RunSnapshot(command=('python', 'smoke'), returncode=7, output='bad'), 'Failed (exit code 7)'),
    (RunSnapshot(command=('python', 'smoke'), error='launch failed'), 'launch failed'),
])
def test_completion_and_errors(panel, snapshot, message):
    app, fake = panel
    fake.state = snapshot
    app.run()
    assert not app.exception
    notices = app.success if snapshot.returncode == 0 else app.error
    assert notices[0].value == message
    assert not app.button[0].disabled


def test_racing_start_displays_busy_error(panel):
    app, fake = panel
    def busy(*a, **k):
        raise RuntimeError('A panel action is already running.')
    fake.start = busy
    app.run().button[0].click().run()
    assert not app.exception
    assert app.error[0].value == 'A panel action is already running.'
