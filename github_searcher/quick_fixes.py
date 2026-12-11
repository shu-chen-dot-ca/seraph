"""Who opens a fix PR within minutes of an issue being filed, by repo: so our agents don't race them.

Some repos have someone who nearly always gets there first: an issue's own author who opens their fix PR minutes after
filing it (lance-format/lance: one author filed ~230 issues and opened his own PR within minutes of nearly every one;
openclaw/openclaw: the project's bot filed an issue and opened a draft fix nine minutes later), or an account that
opens fix PRs for other people's new issues (lance-format/lance's own fixer bot, 30 to 45 minutes after filing). A job
on one of those issues ends with nothing: the fix is theirs. Worst of all for a Prioritized repo's new issues, which go
first (backend/issues_api.py FRESH_HOURS): exactly the ones they win. Nothing here names a repo, bot or person: it is all
read from each repo's own recent issues.

One JSON file, DATA_DIR/quick_fixes.json, by repo (owner/name, lower case):

    {"owner/name": {"made_at", "since", "issues": int,
                    "authors": {login: {"issues", "quick", "wait_minutes"}},
                    "fixers": {login: {"quick", "share", "wait_minutes"}},
                    "error": str | None}}

How it is read (read()): the repo's issues filed from WINDOW_DAYS ago until QUICK_HOURS ago (each had its whole chance
to get a quick PR), newest first, up to PAGES pages of PAGE_SIZE, in one GitHub search a page, each with the pull
requests tied to it (the ones that say they close it, and the ones linked to it by hand). A quick PR is one opened
within QUICK_HOURS of the issue by anyone but us. Issues we opened don't count.
- authors: the people (or bots) whose issues usually get a quick PR, by themselves or by anyone: MIN_ISSUES or more
  issues there and at least USUAL_SHARE of them got one.
- fixers: the accounts that open quick PRs for other people's issues often: at least MIN_ISSUES of them, and at least
  FIXER_SHARE of all the issues read.
wait_minutes is how long after filing their quick PRs came (NINETY of them came by then), plus MARGIN_MINUTES for GitHub
to tie the PR to the issue.

wait_minutes(repo, author): how long a new issue there is held back: the longest wait of its author's (when they are
one of the authors) and of the repo's fixers, 0 when none. backend/issues_api.py take_from_catalog holds such an issue
until that long after it was filed and until its tags were read after that (issue_tags.py): by then the quick PR, if it
came, makes it claimed, and nobody makes a second fix. If none came, it is taken as any other.

Cheap on GitHub's quota (the account hit its limit on 12-08): one search a page, a repo at most every REFRESH_HOURS,
only the repos agents take issues of (backend/repo_automation_api.py keep_quick_fixes). A failed read keeps the last
good one and is tried again at the next round after RETRY_HOURS.
"""

import copy
import json
import os
import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path

from github_searcher.token_balancer import BALANCER

PROJECT_ROOT = Path(__file__).resolve().parent.parent

DATA_DIR = PROJECT_ROOT / os.environ.get("DATA_DIR", str(Path.home() / "seraph" / "data"))

WINDOW_DAYS = 14
QUICK_HOURS = 3
PAGE_SIZE = 50
PAGES = 10
MIN_ISSUES = 3
USUAL_SHARE = 0.5
FIXER_SHARE = 0.3
NINETY = 0.9
MARGIN_MINUTES = 10
REFRESH_HOURS = 24
RETRY_HOURS = 6

QUERY = """
query($query: String!, $after: String, $size: Int!) {
  search(type: ISSUE, query: $query, first: $size, after: $after) {
    pageInfo { hasNextPage endCursor }
    nodes {
      ... on Issue {
        number createdAt author { login }
        timelineItems(first: 10, itemTypes: [CROSS_REFERENCED_EVENT, CONNECTED_EVENT]) {
          nodes {
            ... on CrossReferencedEvent { willCloseTarget source { ... on PullRequest { number createdAt author { login } } } }
            ... on ConnectedEvent { subject { ... on PullRequest { number createdAt author { login } } } }
          }
        }
      }
    }
  }
}
"""


class QuickFixes:
    def __init__(self):
        self.path = DATA_DIR / "quick_fixes.json"
        self.lock = threading.Lock()
        self.version = 0
        self.repos = {}
        if self.path.exists():
            self.repos = json.loads(self.path.read_text())

    def save(self) -> None:
        """Write the file. Called with the lock held, after every change."""
        self.version += 1
        self.path.parent.mkdir(parents=True, exist_ok=True)
        # Write, then rename: a crash never leaves half a file.
        temporary = self.path.with_name(self.path.name + ".tmp")
        temporary.write_text(json.dumps(self.repos))
        temporary.replace(self.path)

    def all(self) -> dict:
        with self.lock:
            return copy.deepcopy(self.repos)

    def due(self, name: str) -> bool:
        """Never read, read REFRESH_HOURS ago, or failed RETRY_HOURS ago."""
        with self.lock:
            record = copy.deepcopy(self.repos.get(name.lower()))
        if record is None:
            return True
        age = datetime.now(UTC) - datetime.fromisoformat(record["made_at"])
        if record.get("error"):
            return age > timedelta(hours=RETRY_HOURS)
        return age > timedelta(hours=REFRESH_HOURS)

    def put(self, name: str, record: dict) -> None:
        with self.lock:
            self.repos[name.lower()] = record
            self.save()

    def fail(self, name: str, error: str) -> None:
        """The read failed: the last good one stays (tried again after RETRY_HOURS)."""
        now = datetime.now(UTC).isoformat()
        with self.lock:
            record = self.repos.get(name.lower())
            if record is None:
                record = {"since": None, "issues": 0, "authors": {}, "fixers": {}}
            record["made_at"] = now
            record["error"] = error
            self.repos[name.lower()] = record
            self.save()

    def wait_minutes(self, name: str, author: str | None) -> int:
        """How long after filing a new issue there by this author is held back (module docstring); 0: not at all."""
        with self.lock:
            record = self.repos.get(name.lower())
            if record is None:
                return 0
            waits = [each["wait_minutes"] for each in record["fixers"].values()]
            found = record["authors"].get((author or "").lower())
            if found is not None:
                waits.append(found["wait_minutes"])
        return max(waits, default=0)


def read(name: str, login: str, now: datetime | None = None) -> dict:
    """Read the repo's recent issues and who fixed them quickly (module docstring). login: ours on GitHub. Raises on
    a GitHub failure."""
    if now is None:
        now = datetime.now(UTC)
    me = (login or "").lower()
    since = (now - timedelta(days=WINDOW_DAYS)).strftime("%Y-%m-%dT%H:%M:%SZ")
    until = (now - timedelta(hours=QUICK_HOURS)).strftime("%Y-%m-%dT%H:%M:%SZ")
    query = f"repo:{name} is:issue created:{since}..{until} sort:created-desc"
    nodes = []
    after = None
    for _ in range(PAGES):
        variables = {"query": query, "after": after, "size": PAGE_SIZE}
        response = BALANCER.request("POST", "https://api.github.com/graphql", json={"query": QUERY, "variables": variables}, timeout=90)
        response.raise_for_status()
        data = response.json()
        if data.get("errors"):
            raise ValueError(data["errors"][0]["message"])
        page = data["data"]["search"]
        nodes += [node for node in page["nodes"] if node]
        if not page["pageInfo"]["hasNextPage"]:
            break
        after = page["pageInfo"]["endCursor"]

    # Each issue's first quick PR by anyone but us: who, and how many minutes after the issue.
    issues = 0
    authors = {}
    fixers = {}
    for node in nodes:
        author = (node["author"] or {}).get("login", "ghost").lower()
        if author == me:
            continue
        issues += 1
        opened = datetime.fromisoformat(node["createdAt"].replace("Z", "+00:00"))
        first = None
        for event in node["timelineItems"]["nodes"]:
            pull = event.get("source") or event.get("subject")
            if not pull or "createdAt" not in pull:
                continue
            if "source" in event and not event.get("willCloseTarget"):
                continue
            pull_author = (pull["author"] or {}).get("login", "ghost").lower()
            minutes = max(0, (datetime.fromisoformat(pull["createdAt"].replace("Z", "+00:00")) - opened).total_seconds() / 60)
            if pull_author == me or minutes > QUICK_HOURS * 60:
                continue
            if first is None or minutes < first[1]:
                first = (pull_author, minutes)
        entry = authors.setdefault(author, {"issues": 0, "waits": []})
        entry["issues"] += 1
        if first is None:
            continue
        entry["waits"].append(first[1])
        if first[0] != author:
            fixers.setdefault(first[0], []).append(first[1])

    record = {"made_at": now.isoformat(), "since": since, "issues": issues, "authors": {}, "fixers": {}, "error": None}
    for author, entry in authors.items():
        waits = sorted(entry["waits"])
        if entry["issues"] < MIN_ISSUES or len(waits) < entry["issues"] * USUAL_SHARE:
            continue
        wait = round(waits[min(len(waits) - 1, int(len(waits) * NINETY))]) + MARGIN_MINUTES
        record["authors"][author] = {"issues": entry["issues"], "quick": len(waits), "wait_minutes": wait}
    for fixer, waits in fixers.items():
        waits = sorted(waits)
        if len(waits) < MIN_ISSUES or len(waits) < issues * FIXER_SHARE:
            continue
        wait = round(waits[min(len(waits) - 1, int(len(waits) * NINETY))]) + MARGIN_MINUTES
        record["fixers"][fixer] = {"quick": len(waits), "share": round(len(waits) / issues, 2), "wait_minutes": wait}
    return record
