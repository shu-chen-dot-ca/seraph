"""Starts the backend (`uv run serve`), reloading it when the code changes (in the dev copy only, see main).

Apart from backend/app.py on purpose: with reload, this process only watches the files and restarts
the server process, which imports the app. Importing the app here too would make a second set of
stores (backend/shared.py) in this process, whose threads (VM watchers, the agents)
would keep writing to data/ with the code from when it started.
"""

import os
import sys

import uvicorn

# The backend's port, on 127.0.0.1 only. BACKEND_PORT in the environment: a release's check runs on its own
# (github_searcher/updates.py).
PORT = int(os.environ.get("BACKEND_PORT", "8001"))


def main() -> None:
    # The dev copy (./run.sh) reloads on every code change. The live copy (deploy/, the service sets SERAPH_HOME) only
    # changes by an update, so a save in the dev copy never restarts it.
    reload = os.environ.get("SERAPH_HOME", "") == ""
    # Every line goes to the log as it is printed: under systemd stdout is a pipe, and the app's [github] and [add
    # issues] lines came hours late, all with the same time, in journalctl. The server process (reload or not) gets it
    # from the environment.
    os.environ["PYTHONUNBUFFERED"] = "1"
    sys.stdout.reconfigure(line_buffering=True)
    # A restart waits at most this long for open connections: a browser that stopped reading its live feed (a dead tab
    # behind the dev server's proxy) would otherwise hold every reload up forever.
    uvicorn.run("backend.app:app", host="127.0.0.1", port=PORT, reload=reload, timeout_graceful_shutdown=10)
