"""Fix all in the Feedback dialog (frontend/src/FeedbackDialog.tsx): a run that fixes the open feedback in Seraph's own
VM, pushes the fixes and releases the app (github_searcher/problem_fixes.py has how it works). The button starts one at
once, and keep_fixes starts one by itself when one is due: more than 10 open items no run has tried yet
(problem_fixes.py due).

GET  /api/problem_fixes       {"runs", "running", "repo", "vm"}
POST /api/problem_fixes/run   Fix all: a run starts at once (400 while one runs)
"""

import asyncio

from fastapi import APIRouter, HTTPException

from backend.shared import problem_fixes

router = APIRouter(prefix="/api")

# How often keep_fixes looks whether a run is due, and how long it waits after the backend starts before it first looks.
FIX_CHECK_SECONDS = 10 * 60

# The run Fix all (or keep_fixes) started: kept here, so it isn't dropped while it runs.
started = []


@router.get("/problem_fixes")
def problem_fixes_status() -> dict:
    return problem_fixes.status()


@router.post("/problem_fixes/run")
async def fix_all() -> dict:
    if problem_fixes.status()["running"]:
        raise HTTPException(status_code=400, detail="A run is going already.")
    started.clear()
    started.append(asyncio.create_task(asyncio.to_thread(problem_fixes.run)))
    return {"ok": True}


async def keep_fixes() -> None:
    """Runs as long as the backend: every FIX_CHECK_SECONDS, a run starts as Fix all starts one when one is due
    (problem_fixes.py due). It waits first, so a burst of code reloads right after a start (./run.sh reloads on every
    save) never starts one."""
    while True:
        await asyncio.sleep(FIX_CHECK_SECONDS)
        if problem_fixes.due():
            started.clear()
            started.append(asyncio.create_task(asyncio.to_thread(problem_fixes.run)))
