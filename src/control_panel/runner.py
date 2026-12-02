"""Run the existing CLI without tying job lifetime to a browser session."""
from collections import deque
from dataclasses import dataclass
from pathlib import Path
import subprocess
import sys
import threading


ROOT = Path(__file__).resolve().parents[2]


def build_command(action: str, *, smoke: bool = False, with_mining: bool = False) -> list[str]:
    if action not in ('smoke', 'run', 'refresh', 'olap', 'mine'):
        raise ValueError('Unknown panel action.')
    if with_mining and action not in ('smoke', 'run'):
        raise ValueError('Include mining applies only to smoke and full builds.')
    if smoke and action not in ('olap', 'mine'):
        raise ValueError('Smoke warehouse targeting applies only to OLAP and mining.')
    command = [sys.executable, '-u', str(ROOT / 'run_pipeline.py'), action]
    if smoke:
        command.append('--smoke')
    if with_mining:
        command.append('--with-mining')
    return command


@dataclass(frozen=True)
class RunSnapshot:
    command: tuple[str, ...] = ()
    running: bool = False
    output: str = ''
    returncode: int | None = None
    error: str | None = None


class Runner:
    def __init__(self):
        self._lock = threading.Lock()
        self._lines = deque(maxlen=2000)
        self._command = ()
        self._running = False
        self._returncode = None
        self._error = None

    def start(self, action: str, *, smoke: bool = False, with_mining: bool = False) -> None:
        command = build_command(action, smoke=smoke, with_mining=with_mining)
        with self._lock:
            if self._running:
                raise RuntimeError('A panel action is already running.')
            self._command = tuple(command)
            self._lines.clear()
            self._returncode = None
            self._error = None
            try:
                process = subprocess.Popen(
                    command, cwd=ROOT, shell=False, stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT, text=True, encoding='utf-8', errors='replace',
                )
            except OSError as error:
                self._error = str(error)
                return
            self._running = True
            threading.Thread(target=self._collect, args=(process,), daemon=True).start()

    def _collect(self, process):
        try:
            with process.stdout as output:
                for line in output:
                    with self._lock:
                        self._lines.append(line)
        except (OSError, ValueError) as error:
            with self._lock:
                self._error = str(error)
        finally:
            returncode = process.wait()
            with self._lock:
                self._returncode = returncode
                self._running = False

    def snapshot(self) -> RunSnapshot:
        with self._lock:
            return RunSnapshot(self._command, self._running, ''.join(self._lines),
                               self._returncode, self._error)
