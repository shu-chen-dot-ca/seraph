"""The app's own repository and how its changes are named, for the daily Fix problems run (problem_fixes.py), the
profile README (profile_readme.py) and draft_pr's title check (agent/work_tools.py).

SELF_REPO is the app's own repo ("owner/name", "" when it isn't known). Its commit and PR titles are Conventional
Commits (TITLE, at most TITLE_CHARS).
"""

import re
import subprocess
from pathlib import Path

from github_searcher import secret_vault

PROJECT_ROOT = Path(__file__).resolve().parent.parent

# Conventional Commits: type(scope): summary, lower case, no period at the end.
TITLE = re.compile(r"(feat|fix|refactor|docs|style|test|chore|perf)\([a-z0-9_.-]+\): [a-z0-9].*[^.]")
TITLE_CHARS = 72
# The app's own repo: SERAPH_REPO in the vault (secret_vault.py), else this folder's origin, when it is a clone.
SELF_REPO = secret_vault.VALUES.get("SERAPH_REPO", "")
if SELF_REPO == "":
    try:
        result = subprocess.run(["git", "-C", str(PROJECT_ROOT), "remote", "get-url", "origin"], capture_output=True, text=True, timeout=10)
        match = re.search(r"github\.com[:/]([^/]+/[^/]+?)(\.git)?$", result.stdout.strip())
        if match is not None:
            SELF_REPO = match.group(1)
    except (OSError, subprocess.TimeoutExpired):
        pass
