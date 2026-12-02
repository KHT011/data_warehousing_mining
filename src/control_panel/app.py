"""Optional Streamlit controls for the existing pipeline CLI."""
import shlex

import streamlit as st

from control_panel.runner import Runner, build_command


@st.cache_resource
def get_runner():
    return Runner()


st.set_page_config(page_title='Pipeline control panel', page_icon='▶', layout='wide')
st.title('Pipeline control panel')
st.caption('Run the existing pipeline with cached/offline TMDB data. Close DuckDB UI before starting work.')

ACTIONS = {'Smoke demo': 'smoke', 'Full build': 'run', 'Refresh': 'refresh',
           'OLAP': 'olap', 'Mining': 'mine'}


@st.fragment(run_every=1)
def panel():
    runner = get_runner()
    snapshot = runner.snapshot()
    label = st.selectbox('Action', list(ACTIONS), disabled=snapshot.running)
    action = ACTIONS[label]
    with_mining = False
    smoke = False
    if action in ('smoke', 'run'):
        with_mining = st.checkbox('Include mining', key=f'mining_{action}', disabled=snapshot.running)
    elif action in ('olap', 'mine'):
        smoke = st.checkbox('Use smoke warehouse', key=f'smoke_{action}', disabled=snapshot.running)
    if action in ('run', 'refresh'):
        st.caption('Uses the real MovieLens dataset. Full builds may take substantial time and disk space.')
    st.code(shlex.join(build_command(action, smoke=smoke, with_mining=with_mining)), language='bash')
    if st.button('Run', type='primary', disabled=snapshot.running):
        try:
            runner.start(action, smoke=smoke, with_mining=with_mining)
        except (RuntimeError, ValueError) as error:
            st.error(str(error))
        else:
            st.rerun()
        snapshot = runner.snapshot()
    if snapshot.command:
        st.caption('Latest job: ' + shlex.join(snapshot.command))
    if snapshot.running:
        st.info('Running')
    elif snapshot.error:
        st.error(snapshot.error)
    elif snapshot.returncode is not None:
        if snapshot.returncode == 0:
            st.success('Succeeded')
        else:
            st.error(f'Failed (exit code {snapshot.returncode})')
    else:
        st.caption('Ready. Choose an action and click Run.')
    st.code(snapshot.output or 'Console output will appear here.', language='text', height=420)
    st.caption('Latest 2,000 lines. Work continues if you close this tab. Stopping the container ends the job.')


panel()
