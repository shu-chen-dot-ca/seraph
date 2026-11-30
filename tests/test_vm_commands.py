"""The commands agents run in a VM: a long run (sandbox/agent/long_runs.py) and the bash tool (sandbox/agent/computer_use.py).

The scripts they make are run here by this computer's bash instead of in a VM (there is no Incus here): what is tested is
how they end. A run keeps its output and exit code in pytest's temporary folder, which stands in for the desktop user's
home; nothing reaches the network or DATA_DIR, and every program a test starts is ended before it finishes."""

import os
import subprocess
import time
from types import SimpleNamespace

from sandbox.agent import long_runs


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
