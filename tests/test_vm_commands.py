"""The commands agents run in a VM: a long run (sandbox/agent/long_runs.py) and the bash tool (sandbox/agent/computer_use.py).

The scripts they make are run here by this computer's bash instead of in a VM (there is no Incus here): what is tested is
how they end. A run keeps its output and exit code in pytest's temporary folder, which stands in for the desktop user's
home; nothing reaches the network or DATA_DIR, and every program a test starts is ended before it finishes."""

import os
import signal
import subprocess
import time
from types import SimpleNamespace

from sandbox.agent import long_runs
from sandbox.agent.computer_use import Computer
from sandbox.vm import TMP_LEFTOVERS, VM


def test_solidity_17284_a_run_that_ends_in_exit_still_leaves_its_exit_code(tmp_path):
    # Its checks ended in `exit $rc`, to pass on the exit code they saved: that ended the run's own shell before the exit
    # code was written, and a run whose every step passed was reported as ended without finishing (a 90-minute run of
    # bulwarkmail's shards too).
    environment = {"HOME": str(tmp_path), "PATH": os.environ["PATH"], "SANDBOX_DESKTOP": "5"}
    desktop = SimpleNamespace(exec=lambda command, timeout: subprocess.run(["bash", "-c", command], env=environment, capture_output=True, text=True, timeout=timeout))
    record = SimpleNamespace(desktop_vm=lambda number: desktop)

    run = long_runs.start(record, "agent_a", 5, "tests", "echo checked; rc=3; exit $rc", "the checks")

    runs = tmp_path / ".cache" / "sandbox-runs"
    for _ in range(100):
        if (runs / f"{run['id']}.exit").is_file() and (runs / f"{run['id']}.exit").read_text().strip():
            break
        time.sleep(0.1)
    assert (runs / f"{run['id']}.exit").read_text().split()[0] == "3"
    assert (runs / f"{run['id']}.log").read_text() == "checked\n"


def test_openclaw_206535_a_program_left_running_in_the_background_doesnt_hold_the_call(tmp_path, monkeypatch):
    # In vm1 a bash call that started a server with & (also the tool's own example, `on_desktop nohup ... > file 2>&1 &`)
    # returned only at its 600-second timeout, though the server was up: the server held the pipes the output went through.
    sessions = []

    def run_here(self, command, timeout=600, input=None, tag=None):
        # As desktop 5's user, whose screen isn't here: on_desktop starts the program without one.
        environment = {**os.environ, "SANDBOX_DESKTOP": "5"}
        process = subprocess.Popen(["bash", "-c", command], env=environment, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True)
        sessions.append(process.pid)
        stdout, stderr = process.communicate(timeout=timeout)
        return subprocess.CompletedProcess(command, process.returncode, stdout, stderr)

    monkeypatch.setattr(VM, "exec", run_here)
    started = time.monotonic()
    try:
        output = Computer(VM("sandbox-vm1")).bash(f"echo started; on_desktop nohup sleep 30 > {tmp_path}/app.log 2>&1 &", 10)
    finally:
        # The sleep is in the call's session: it goes with it.
        for session in sessions:
            try:
                os.killpg(session, signal.SIGKILL)
            except ProcessLookupError:
                pass

    assert time.monotonic() - started < 5
    assert output.startswith("exit code 0\n--- stdout ---\nstarted\n")


def test_bash_keeps_the_output_and_exit_code_of_a_command_that_exits(monkeypatch):
    monkeypatch.setattr(VM, "exec", lambda self, command, timeout=600, input=None, tag=None: subprocess.run(["bash", "-c", command], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=timeout))

    output = Computer(VM("sandbox-vm1")).bash("echo checked; echo warned >&2; exit 3", 10)

    assert output == "exit code 3\n--- stdout ---\nchecked\n\n--- stderr ---\nwarned\n"


def test_serverpod_6000_a_command_gives_its_output_with_windows_line_ends_when_asked(monkeypatch):
    # Its two files have Windows line ends. A diff read as text came back with "\n" for every "\r\n", and the PR's change
    # didn't apply to those files when it was sent.
    real_run = subprocess.run

    def incus(args, **kwargs):
        # What the command prints in the VM: a diff's lines with Windows line ends.
        return real_run(["printf", "-old\\r\\n+new\\r\\n"], **kwargs)

    monkeypatch.setattr(subprocess, "run", incus)

    assert VM("sandbox-vm1").exec("git diff", 60, keep_line_ends=True).stdout == "-old\r\n+new\r\n"
    assert VM("sandbox-vm1").exec("git diff", 60).stdout == "-old\n+new\n"


def test_reticle_2494_a_released_desktops_leftovers_in_tmp_are_cleared(tmp_path):
    # Its tests write to a fixed /tmp/reticle-test, which desktop 2's user had left behind (mode 700): the same test then
    # failed on desktop 3, also on main. tmp_path stands in for /tmp, and this computer's user for the desktop's.
    (tmp_path / "reticle-test").mkdir(mode=0o700)
    (tmp_path / "reticle-test" / "db.sqlite").write_text("left behind")
    (tmp_path / "notes.txt").write_text("left behind")
    (tmp_path / ".X11-unix").mkdir()
    (tmp_path / "busy").mkdir()
    # Something still writes in this one.
    holder = subprocess.Popen(["bash", "-c", f"exec sleep 30 > {tmp_path}/busy/app.log"])
    try:
        time.sleep(0.5)
        script = "user=$(id -un); " + TMP_LEFTOVERS.replace("/tmp", str(tmp_path))
        subprocess.run(["bash", "-c", script], check=True, timeout=60)
    finally:
        holder.kill()
        holder.wait()

    assert sorted(path.name for path in tmp_path.iterdir()) == [".X11-unix", "busy"]
