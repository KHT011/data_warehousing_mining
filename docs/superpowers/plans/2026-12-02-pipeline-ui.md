# Optional Pipeline Control Panel Implementation Plan

> **For agentic workers:** Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox syntax for tracking.

**Goal:** Run the existing core pipeline actions from an optional local Streamlit page with live output.

**Architecture:** A thread-safe, server-wide runner launches the existing CLI as a subprocess. Streamlit polls its bounded output; browser disconnection does not own process lifetime. An optional Docker target and Compose override replace the idle project service with the panel.

**Tech Stack:** Python 3.11, standard-library subprocess/threading, Streamlit 1.52.2, Docker Compose, pytest and AppTest.

**Spec:** Approved design and implementation plan in the originating chat, reproduced below.

## Global Constraints

- Keep existing CLI behavior and base dependencies unchanged.
- Expose smoke, run, refresh, olap and mine only; offline behavior only.
- Include mining only with smoke/run; smoke warehouse targeting only with olap/mine.
- Preserve the running job across browser refreshes; container restart ends work and clears state.
- Localhost only; no DuckDB controls, cancellation, queue, persistent history or report dashboard.

## Review Focus

- Concurrent clicks/tabs must launch at most one panel job.
- Failed process creation must display an error and permit retry.
- Nonzero exit must display failure and retained console output.
- Large output must be drained without unbounded history growth.
- Optional packaging must not add Streamlit to the normal image or change Airflow's image.

## Task 1: Runner

Files: `src/control_panel/{__init__,runner}.py`, `tests/test_control_panel.py`.

Interfaces: `build_command(action, *, smoke=False, with_mining=False) -> list[str]`; `Runner.start(...) -> None`; `Runner.snapshot() -> RunSnapshot` with command, running, output, returncode and error fields.

- [x] Write and observe failing command/validation, real subprocess streaming, concurrency, bounded-output and failure/retry tests.
- [x] Implement argument-list execution with the current Python, unbuffered output, absolute script path, repository working directory, merged stderr, a reader thread, 2,000-line tail and thread-safe snapshots.
- [x] Run `python -m pytest tests/test_control_panel.py -q`; commit the task.

## Task 2: Page

Files: `src/control_panel/app.py`, `requirements-ui.txt`, `tests/test_control_panel_app.py`.

- [x] Write and observe failing AppTest checks using a fake runner.
- [x] Implement action selection, conditional options, Run, command preview, one-second status/output polling, busy disabling and explicit success/error states.
- [x] Use a globally cached runner; pin Streamlit 1.52.2 separately from core requirements.
- [x] Run both new test modules and commit the task.

## Task 3: Packaging and documentation

Files: `Dockerfile`, `compose.ui.yaml`, `README.md`.

- [x] Add a named base, optional ui stage and final default runtime stage; constrain UI dependency installation against the existing lock and run pip check.
- [x] Override project only: ui build target, separate image tag, Streamlit module launch and localhost port 8501; inherit existing entrypoint/data mounts.
- [x] Document optional startup, shutdown, restoration, controls and lifetime limits.
- [x] Validate YAML structure, dependency compatibility and available regression checks; commit the packaging changes.
- [ ] Validate real Compose merge and image builds, smoke via browser and existing Linux pipeline-lock checks in Docker (Docker unavailable in this environment).

Startup: `docker compose -f compose.yaml -f compose.ui.yaml up -d --build project`; open http://localhost:8501.

## Execution record

- Ruling: Work in the requested `ui` branch in the current checkout; preserve the two pre-existing untracked documentation files.
- Ruling: Use inline execution. Python and Docker were absent from PATH; install a project-local Python environment and report any checks unavailable without Docker.
- Pre-flight: Page consumes the runner's immutable snapshot and start interface; optional image must include both page and runner and must use a distinct image tag.
- Task 1: Runner checks observed failing before implementation; 19 tests passed after implementation.
- Ruling: Streamlit 1.50.0 conflicts with locked Pillow 12.3.0. Streamlit 1.52.2 resolves against the existing constraints without changing core pins.
- Task 2: Combined runner/page tests passed (28). Tightened busy-state test to require disabling immediately after launch; observed failure, then added an immediate page rerun and verified all 28 pass.
- Optional dependency check: with Streamlit unavailable, 19 runner tests passed and the page module skipped cleanly.
- Packaging: YAML parses and project-only override, image separation, localhost binding and module command assertions passed. Docker is unavailable, so actual Compose merge, image builds and browser/container smoke checks remain unverified.
- Existing regression check: 33 passed, 3 failed on Windows. Two startup extraction tests require Linux-only fcntl; one Airflow failure test executes /usr/local/bin/python. Their source files are unchanged from main; these failures are outside this UI change.
- Independent review: no actionable findings in the runner, page, optional test skipping or Docker configuration.
- Final verification: Streamlit 1.52.2 with locked pandas 2.2.3, NumPy 1.26.4, PyArrow 19.0.1 and Pillow 12.3.0 installed successfully. All 28 new tests plus 2 platform-compatible container regression tests passed (30 total); `uv pip check` reported all 43 installed packages compatible.
