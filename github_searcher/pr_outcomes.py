"""What became of your merged PRs, for the Dashboard's Insights (frontend/src/InsightsDialog.tsx): how many review rounds
each one took before the merge, and whether a later change reverted it or had to fix it. Merged is only half the
story: a PR that was merged and reverted a week later, or that needed someone else's fix, did the project no good.

One JSON file, DATA_DIR/pr_outcomes.json, by PR id ("owner/name#n"):

    {"owner/name#n": {"rounds": int | None, "reverted": [{"url", "title", "at"}, ...],
                      "follow_ups": [{"url", "title", "at"}, ...], "judged": {url: bool}, "read_at": iso | None}}

rounds: how many times someone who isn't us and isn't a bot (pr_tracking.py's rule: GitHub's Bot accounts, or logins
ending in [bot]) reviewed it or commented on it and we pushed after that (a commit we're the committer of, or a force
push of ours), before the merge. 0: it was merged as first sent. A push before anyone wrote doesn't count, and several
reviews before one push are one round. None until its whole timeline was read.
reverted: what reverted it after the merge: a merged PR in the same repo whose title starts with "Revert" and that
mentions ours, or a commit there that mentions ours, whose first line starts with "Revert" and that a merged PR brought
in. Not a commit with no merged PR: GitHub's Revert button puts its PR's branch in the repo itself, and GitHub lists
for a commit only the merged PR that brought it in or open ones, never one closed without a merge, so a revert PR closed
that way (or a Revert branch nobody opened a PR for) lists none. A revert pushed straight to the default branch, with no
PR, lists none either and isn't seen.
follow_ups: the PRs merged after ours in the same repo (anyone's, ours too) that mention it, aren't a revert, and fix a
problem ours brought in or left. Which of them do is Claude's call: one judgment for all the new ones of a round
(claude_judge.py, what "pr_outcomes"), yes only when the later PR fixes something ours broke, got wrong or left undone,
not when it builds on ours or only mentions it. judged keeps each answer by the later PR's URL, so each is asked once.
read_at: when it was last read with every candidate judged.

update() reads them (search.py get_pr_timeline, with the search tokens, like pr_tracking.py): your merged PRs
(pr_tracking's, relation author), AT_ONCE a round, the one read longest ago first (one never read before all of them).
The first read takes the whole timeline (reviews, comments, commits, force pushes, the merge, the PRs and commits that
mention it); later reads only the merge and the mentions, at most once every READ_HOURS, until a read made FOLLOW_DAYS
after the merge or later: after that one, never again. A read that fails, or that has a candidate Claude didn't answer,
is tried again RETRY_SECONDS later; what it did find is kept. backend/github_api.py runs it (keep_pr_outcomes) and
answers GET /api/insights with insights().

insights() is a row per repository with a PR of yours, and the same over all of them: merged, open and closed (without a
merge), the median time from opened to merged and the median rounds of the merged ones, how many of the merged ones were
reverted or needed a follow-up fix, and the revert rate (reverted ÷ merged).
"""

import asyncio
import copy
import json
import os
import statistics
import threading
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

from dotenv import load_dotenv

from github_searcher.claude_judge import judge
from github_searcher.search import get_pr_timeline

PROJECT_ROOT = Path(__file__).resolve().parent.parent
# override: the backend reloads itself on code changes, and .env changes should apply then too.
load_dotenv(PROJECT_ROOT / ".env", override=True)

DATA_DIR = PROJECT_ROOT / os.environ["DATA_DIR"]
# How long after the merge the PRs and commits that mention it are read again: a revert or a fix comes within weeks.
FOLLOW_DAYS = 90
READ_HOURS = 24
# PRs read a round: GitHub's calls stay few.
AT_ONCE = 5
RETRY_SECONDS = 60 * 60
# How much of each description goes into the judgment.
BODY_CHARS = 1500
# The first read's timeline items, and the later reads'.
ALL_TYPES = ["PULL_REQUEST_REVIEW", "ISSUE_COMMENT", "PULL_REQUEST_COMMIT", "HEAD_REF_FORCE_PUSHED_EVENT", "MERGED_EVENT",
             "CROSS_REFERENCED_EVENT", "REFERENCED_EVENT"]
MENTION_TYPES = ["MERGED_EVENT", "CROSS_REFERENCED_EVENT", "REFERENCED_EVENT"]
JUDGE_SCHEMA = {
    "type": "object",
    "properties": {
        "answers": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"id": {"type": "integer"}, "fixes_ours": {"type": "boolean"}},
                "required": ["id", "fixes_ours"],
            },
        },
    },
    "required": ["answers"],
}


def outcomes_of(pr: dict, nodes: list[dict]) -> dict:
    """What a merged PR's timeline says. pr: pr_tracking's record (its repo, author and closed_at); nodes: the timeline
    items as get_pr_timeline gives them. Returns {"rounds", "reverted", "candidates": the PRs merged later that may be
    follow-up fixes, [{"url", "title", "at", "body"}, ...], for Claude to judge}."""
    us = pr["author"].lower()
    repo = pr["repo"].lower()
    merged_at = pr["closed_at"] or ""
    for node in nodes:
        if node["__typename"] == "MergedEvent":
            merged_at = node["createdAt"]

    # Someone writing there and someone pushing, oldest first: (when, "wrote" or "pushed", who).
    steps = []
    for node in nodes:
        kind = node["__typename"]
        if kind == "PullRequestReview" and node["state"] != "PENDING" and node["submittedAt"] is not None and node["author"] is not None:
            steps.append((node["submittedAt"], "wrote", node["author"]))
        if kind == "IssueComment" and node["author"] is not None:
            steps.append((node["createdAt"], "wrote", node["author"]))
        # A commit is ours when GitHub knows its committer as us: the app sends every commit with you as its author and
        # committer (github_account.py). Not by its author: a maintainer's rebase (Update branch, or a rebase and a
        # force push) remakes our commits with us still their author, and them or GitHub their committer.
        if kind == "PullRequestCommit" and node["commit"]["committer"] is not None and node["commit"]["committer"]["user"] is not None:
            steps.append((node["commit"]["committedDate"], "pushed", node["commit"]["committer"]["user"]))
        if kind == "HeadRefForcePushedEvent" and node["actor"] is not None:
            steps.append((node["createdAt"], "pushed", node["actor"]))
    steps.sort(key=lambda step: step[0])
    # A round: someone else wrote, then we pushed. Bots never count.
    rounds = 0
    waiting = False
    for at, what, who in steps:
        login = who["login"].lower()
        bot = who.get("__typename") == "Bot" or login.endswith("[bot]")
        if at >= merged_at or bot:
            continue
        if what == "wrote" and login != us:
            waiting = True
        if what == "pushed" and login == us and waiting:
            rounds += 1
            waiting = False

    # The PRs merged in the same repo after ours that mention it: a revert, or maybe a follow-up fix.
    reverted = []
    candidates = []
    for node in nodes:
        if node["__typename"] != "CrossReferencedEvent":
            continue
        source = node["source"] or {}
        if source.get("__typename") != "PullRequest" or not source["merged"]:
            continue
        if source["repository"]["nameWithOwner"].lower() != repo or source["mergedAt"] <= merged_at:
            continue
        found = {"url": source["url"], "title": source["title"], "at": source["mergedAt"]}
        if source["title"].lower().startswith("revert"):
            reverted.append(found)
        elif source["url"] not in [each["url"] for each in candidates]:
            candidates.append({**found, "body": source["body"] or ""})
    # The commits there after ours that mention it and revert something.
    for node in nodes:
        if node["__typename"] != "ReferencedEvent" or node["referencingCommit"] is None:
            continue
        commit = node["referencingCommit"]
        if node["commitRepository"]["nameWithOwner"].lower() != repo or node["createdAt"] <= merged_at:
            continue
        if not commit["messageHeadline"].lower().startswith("revert"):
            continue
        # Only once a merged PR brought it in: a commit in a revert PR that is open, or closed without a merge (GitHub
        # lists no PR for it then), or on a Revert branch with no PR reverted nothing.
        pulls = commit["associatedPullRequests"]["nodes"]
        if not [pull for pull in pulls if pull["merged"]]:
            continue
        reverted.append({"url": commit["url"], "title": commit["messageHeadline"], "at": node["createdAt"]})
    return {"rounds": rounds, "reverted": reverted, "candidates": candidates}


class PROutcomes:
    def __init__(self):
        self.path = DATA_DIR / "pr_outcomes.json"
        self.lock = threading.Lock()
        self.data = {}
        if self.path.exists():
            self.data = json.loads(self.path.read_text())
        # When the read of a PR last failed (time.monotonic()), by id: tried again after RETRY_SECONDS. Kept in memory.
        self.failed_at = {}

    def save(self) -> None:
        """Write to disk. Called with the lock held, after every change."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        # Write, then rename: a crash never leaves half a file.
        temporary = self.path.with_name(self.path.name + ".tmp")
        temporary.write_text(json.dumps(self.data))
        temporary.replace(self.path)

    async def update(self, prs: list[dict]) -> int:
        """Reads the merged PRs of yours due now (prs: pr_tracking's items), at most AT_ONCE: the one read longest ago
        first, one never read before all of them. Asks Claude about all their new follow-up candidates at once, and keeps
        what they say. Returns how many were read."""
        now = datetime.now(UTC)
        with self.lock:
            data = copy.deepcopy(self.data)
        due = []
        for pr in prs:
            if pr["relation"] != "author" or pr["state"] != "merged" or pr["closed_at"] is None:
                continue
            failed = self.failed_at.get(pr["id"])
            if failed is not None and time.monotonic() - failed < RETRY_SECONDS:
                continue
            read_at = data.get(pr["id"], {}).get("read_at")
            if read_at is None:
                due.append(("", pr["closed_at"], pr))
                continue
            last = datetime.fromisoformat(read_at)
            # A read made FOLLOW_DAYS after the merge or later was the last one.
            if last >= datetime.fromisoformat(pr["closed_at"]) + timedelta(days=FOLLOW_DAYS):
                continue
            if now - last < timedelta(hours=READ_HOURS):
                continue
            due.append((read_at, pr["closed_at"], pr))
        due.sort(key=lambda each: (each[0], each[1]))

        reads = []
        for _, _, pr in due[:AT_ONCE]:
            record = data.get(pr["id"])
            if record is None:
                record = {"rounds": None, "reverted": [], "follow_ups": [], "judged": {}, "read_at": None}
            # The rounds are read once; after that, only what mentions it.
            types = ALL_TYPES
            if record["rounds"] is not None:
                types = MENTION_TYPES
            owner, name = pr["repo"].split("/")
            try:
                timeline = await asyncio.to_thread(get_pr_timeline, owner, name, pr["number"], types)
                if timeline is None:
                    raise ValueError("GitHub has no such PR anymore.")
            except Exception as error:
                print(f"[pr outcomes] could not read {pr['id']}: {error}")
                self.failed_at[pr["id"]] = time.monotonic()
                continue
            outcome = outcomes_of(pr, timeline["nodes"])
            if record["rounds"] is None:
                record["rounds"] = outcome["rounds"]
            record["reverted"] = outcome["reverted"]
            reads.append({"pr": pr, "body": timeline["body"], "candidates": outcome["candidates"], "record": record})

        # Every candidate not judged yet, of all the PRs read: one judgment, each by its number.
        asks = []
        for each in reads:
            for candidate in each["candidates"]:
                if candidate["url"] not in each["record"]["judged"]:
                    asks.append((each, candidate))
        if asks:
            prompt = (
                "Each numbered item below is a pull request of ours that was merged (Ours), and a pull request merged "
                "later in the same repository that mentions it (Later). For each, say whether Later fixes a problem "
                "that Ours brought in or left: a bug or regression Ours caused, something Ours got wrong, or part of "
                "its own job Ours left undone (fixes_ours true). Not when Later builds on Ours, extends it, moves or "
                "refactors its code, does related work, or only mentions it (fixes_ours false). Answer for every item, "
                "by its number (id)."
            )
            for number, (each, candidate) in enumerate(asks, start=1):
                pr = each["pr"]
                prompt += f"\n\n## {number}\nOurs: {pr['title']}\n{pr['url']}\n{each['body'][:BODY_CHARS]}\n\n"
                prompt += f"Later: {candidate['title']}\n{candidate['url']}\n{candidate['body'][:BODY_CHARS]}"
            answer = {"answers": []}
            try:
                answer = await judge(prompt, JUDGE_SCHEMA, "low", "pr_outcomes")
            except Exception as error:
                # Claude down or out of tokens: the candidates are asked about again later.
                print(f"[pr outcomes] could not judge the follow-up fixes: {error}")
            for item in answer["answers"]:
                if item["id"] < 1 or item["id"] > len(asks):
                    continue
                each, candidate = asks[item["id"] - 1]
                each["record"]["judged"][candidate["url"]] = item["fixes_ours"]

        for each in reads:
            record = each["record"]
            judged = record["judged"]
            record["follow_ups"] = [{"url": one["url"], "title": one["title"], "at": one["at"]} for one in each["candidates"] if judged.get(one["url"])]
            # One with a candidate Claude didn't answer is read again later, for it.
            if [one for one in each["candidates"] if one["url"] not in judged]:
                self.failed_at[each["pr"]["id"]] = time.monotonic()
            else:
                record["read_at"] = now.isoformat()
        if reads:
            with self.lock:
                for each in reads:
                    self.data[each["pr"]["id"]] = each["record"]
                self.save()
        return len(reads)

    def insights(self, prs: list[dict]) -> dict:
        """GET /api/insights: {"rows": a row per repository with a PR of yours (prs: pr_tracking's items), the most merged
        first, "total": the same over all of them}. Each: {"repo" (None in total), "merged", "open", "closed",
        "median_hours_to_merge", "median_rounds", "reverted", "follow_ups", "revert_rate"}; a median or the rate is
        None with nothing to take it of."""
        with self.lock:
            data = copy.deepcopy(self.data)
        # By repository; None is all of them, the total.
        groups = {None: []}
        for pr in prs:
            if pr["relation"] != "author":
                continue
            groups[None].append(pr)
            groups.setdefault(pr["repo"], []).append(pr)
        rows = []
        for repo, mine in groups.items():
            merged = [pr for pr in mine if pr["state"] == "merged"]
            hours = []
            rounds = []
            reverted = 0
            follow_ups = 0
            for pr in merged:
                record = data.get(pr["id"], {})
                if pr["closed_at"] is not None:
                    hours.append((datetime.fromisoformat(pr["closed_at"]) - datetime.fromisoformat(pr["opened_at"])).total_seconds() / 3600)
                if record.get("rounds") is not None:
                    rounds.append(record["rounds"])
                if record.get("reverted"):
                    reverted += 1
                if record.get("follow_ups"):
                    follow_ups += 1
            row = {
                "repo": repo,
                "merged": len(merged),
                "open": len([pr for pr in mine if pr["state"] == "open"]),
                "closed": len([pr for pr in mine if pr["state"] == "closed"]),
                "median_hours_to_merge": None,
                "median_rounds": None,
                "reverted": reverted,
                "follow_ups": follow_ups,
                "revert_rate": None,
            }
            if hours:
                row["median_hours_to_merge"] = round(statistics.median(hours), 1)
            if rounds:
                row["median_rounds"] = statistics.median(rounds)
            if merged:
                row["revert_rate"] = reverted / len(merged)
            rows.append(row)
        total = rows[0]
        rows = sorted(rows[1:], key=lambda row: (-row["merged"], row["repo"].lower()))
        return {"rows": rows, "total": total}
