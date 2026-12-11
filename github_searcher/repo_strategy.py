"""Each repo's strategy: which kinds of issues a PR from an outsider like us gets merged for there, and how often, from
the repo's own PR history. Issues are only taken when their kind merges often enough (backend/repo_automation_api.py,
backend/issues_api.py): before an agent starts, we know the PR has a high chance.

One JSON file, DATA_DIR/repo_strategy.json, by repo (owner/name):

    {"owner/name": Strategy, ...}

    Strategy = {"made_at", "version",
                "read": {"prs", "newest", "oldest", "outside_prs", "outside_authors", "staff", "regulars": [login, ...],
                         "noise": [login, ...], "settle_days"},
                "overall": Rate, "classes": {class: Rate, ...}, "sizes": {size: Rate, ...},
                "speed": {"median_hours", "day", "week"},
                "ours": {"merged", "closed", "open", "rate"},
                "bar", "matters", "take": [class, ...], "max_lines": int | None, "notes_take": [class, ...],
                "summary", "focus", "avoid": [str, ...], "fixer", "issue_labels": [label, ...],
                "skip_labels": [label, ...], "error": str | None, "failed_at": iso | None, "last_error": str | None}

    Rate = {"chance": 0..1 | None, "prs", "merged", "authors", "ours"}

How it is made (make()):
1. The PR history: the repo's PRs opened at least MIN_AGE_DAYS ago, newest first (search.py get_pr_history_page),
   until OUTSIDE_SEEN PRs by people who aren't maintainers are in (staff GitHub doesn't show as such are still among
   them then), READ_PRS PRs are read, or they go back MAX_DAYS. Only outsiders count, as
   a newcomer stands: not owners, members or collaborators, not bots (a Bot account, "[bot]", or a name ending in
   "-bot" / "_bot"), not anyone who merged a PR in what was read (staff GitHub shows as CONTRIBUTOR), and not regulars:
   people with REGULAR_MERGED or more merged PRs there whose median wait was under REGULAR_HOURS hours (a fast lane a
   newcomer doesn't get). Nor noise: people with NOISE_PRS or more settled PRs and none merged (spam, AI farms), and
   PRs closed within an hour of opening (withdrawn, duplicates, spam). Drafts don't count.
2. Settled: opened settle_days ago or more (by then almost every PR that gets merged there has been: the time NINETY
   of the merged ones took, at least MIN_AGE_DAYS, at most MAX_SETTLE_DAYS), merged or not; one still open then counts
   as not merged. Younger ones are left out, merged or not: counting only their quick merges would flatter the chance.
3. Each outsider PR's class: Claude (Sonnet, CLASSIFY_PER_RUN a run) reads its title, labels and size and says its
   kind and how bad the bug it fixes is, the same words issues are tagged with (issue_tags.py severity): critical,
   high, normal or low bug, feature, docs, other.
4. The chance of each class: merged / settled, where each person counts once in it (their PRs there share one vote,
   so one person with 40 PRs weighs as much as one with 1), pulled towards the repo's overall chance by SHRINK votes (a class
   with few people says little); the overall chance is pulled towards OVERALL_PRIOR the same way. Our own settled PRs
   there (pr_tracking.py), classed the same way, count a vote each in their class: what happened to us is the best
   evidence of our chance, and we aren't among the outsiders then. A class (or size) with fewer than MIN_EVIDENCE
   people and PRs of ours behind it has no chance: it isn't taken.
5. take: the classes whose chance is at least BAR (80%). In a repo that matters to the user (in Target or
   Prioritized on the Repositories page) we go deeper: any class at MATTER_ALL_BAR (70%) or more, features and other
   bigger work too, and the severe bugs (SEVERE: critical and high) at MATTER_BAR (50%) or more: there a severe fix
   is worth an even chance, a small one isn't (the user, 11-28: "openclaw even at 40%, but P1 only"; 11-29: never a
   class where most outsiders' PRs get closed, so 50%). A severe class with too little data to have a chance goes
   with the next less severe one taken (P0s with P1s). Nothing at all is taken where fewer than MIN_OUTSIDERS (10)
   outsiders' settled PRs were read (overall's authors), whatever the chances and whether the repo matters: a
   mirror, or a repo with too little outside activity to trust. Our own PRs count from OURS_MIN_AGE_DAYS on: what
   happened to us lately is the best evidence there is, and one still open by then counts as not merged.
   max_lines: sizes whose chance is under SIZE_SHARE of the best size's do clearly worse; the limit is the biggest
   size that doesn't, below the biggest that does (size is a second filter: the class already makes the bar). None
   when no size does worse.
6. Claude (Opus) reads the numbers and a sample of merged and not merged outsider PRs (descriptions, the issues they
   close, the last comments: often why it was closed) and writes the notes: summary, focus (what to look for in
   issues, for the scans), avoid, fixer (what a PR must be like there), issue_labels (the repo's labels that mark the
   classes we take, e.g. P0/P1) and skip_labels (labels that mean an issue isn't for outsiders). Not when no class is
   taken: there is nothing to look for there.

A strategy older than REFRESH_DAYS is made again (backend/repo_automation_api.py keep_strategies), and so is one
whose notes were written for other classes (notes_take: a move into or out of Target or Prioritized changed the bar).
When the store loads, every strategy is taken again by the rules of now (decide) from the numbers it has, so new bars
apply at once without making it again; one whose take changed that way no longer matches its notes_take, and is made
again in its turn too.
A failed one keeps the last good strategy (failed_at, last_error) and is tried again after RETRY_HOURS; with none
before, an error record is kept and tried again after an hour. version goes up by one on every change, like the other
stores.
"""

import asyncio
import copy
import json
import os
import re
import statistics
import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path


from github_searcher.claude_judge import judge
from github_searcher.claude_models import MODELS
from github_searcher.search import get_pr_details, get_pr_history_page, HISTORY_PAGES

PROJECT_ROOT = Path(__file__).resolve().parent.parent

DATA_DIR = PROJECT_ROOT / os.environ.get("DATA_DIR", str(Path.home() / "seraph" / "data"))

STRATEGY_VERSION = 3
CLASSES = ["critical bug", "high bug", "normal bug", "low bug", "feature", "docs", "other"]
SEVERITIES = ["critical", "high", "normal", "low"]
KINDS = ["bug", "feature", "docs", "other"]
# Sizes by the lines a PR adds and removes together: up to the number, the last one is everything bigger.
SIZES = [("50", 50), ("200", 200), ("500", 500), ("more", None)]
MAINTAINERS = ["OWNER", "MEMBER", "COLLABORATOR"]
BOT_NAME = re.compile(r"\[bot\]$|[-_]bot$", re.IGNORECASE)

MIN_AGE_DAYS = 14
MAX_SETTLE_DAYS = 60
NINETY = 0.9
OUTSIDE_SEEN = 1500
READ_PRS = 6000
MAX_DAYS = 240
REGULAR_MERGED = 5
REGULAR_HOURS = 2
NOISE_PRS = 3
WITHDRAWN_HOURS = 1
SHRINK = 2
OVERALL_PRIOR = 0.3
MIN_EVIDENCE = 4
RETRY_HOURS = 6
BAR = 0.8
MATTER_BAR = 0.5
MATTER_ALL_BAR = 0.7
MIN_OUTSIDERS = 10
SEVERE = ["critical bug", "high bug"]
OURS_MIN_AGE_DAYS = 7
SIZE_SHARE = 0.6
CLASSIFY_PER_RUN = 120
CLASSIFY_AT_ONCE = 4
SAMPLE = 12
BODY_CHARS = 700
COMMENT_CHARS = 500
REFRESH_DAYS = 7

CLASSIFY_SCHEMA = {
    "type": "object",
    "properties": {
        "prs": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "number": {"type": "integer"},
                    "kind": {"type": "string", "enum": KINDS},
                    "severity": {"type": "string", "enum": SEVERITIES},
                },
                "required": ["number", "kind", "severity"],
            },
        }
    },
    "required": ["prs"],
}
NOTES_SCHEMA = {
    "type": "object",
    "properties": {
        "summary": {"type": "string"},
        "focus": {"type": "string"},
        "avoid": {"type": "array", "items": {"type": "string"}},
        "fixer": {"type": "string"},
        "issue_labels": {"type": "array", "items": {"type": "string"}},
        "skip_labels": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["summary", "focus", "avoid", "fixer", "issue_labels", "skip_labels"],
}

# The words the classes are given to Claude in, the same as issue_tags.py's severity.
SEVERITY_TEXT = (
    "severity: how much the problem it fixes hurts the project's users. critical: a crash, hang, data loss or "
    "corruption, a security hole, or a regression (it worked in an earlier release). high: a main feature broken or "
    "giving wrong results, with no easy way around it. normal: a bug with a workaround or in a side feature, or a "
    "small improvement. low: polish: wording, looks, typos, a nicer message. A priority or severity label the "
    "maintainers put on it outweighs your own guess (P0 is critical, P1 high, P2 normal, P3 low, and the like)."
)


def issue_class(kind: str | None, severity: str | None) -> str | None:
    """The class of an issue from its tags (issue_tags.py kind and severity): None while the kind isn't known. A bug
    with no severity (tags read before severity existed, or a claimed one) counts as a normal bug: until 12-10 it was
    None, which kept hundreds of tagged bugs out of every strategy."""
    if kind == "bug":
        if severity in SEVERITIES:
            return f"{severity} bug"
        return "normal bug"
    if kind in ["feature", "docs"]:
        return kind
    if kind == "question":
        return "other"
    return None


def size_name(lines: int | None) -> str | None:
    if lines is None:
        return None
    for name, top in SIZES:
        if top is None or lines <= top:
            return name
    return None


def hours(start: str, end: str) -> float:
    return (datetime.fromisoformat(end.replace("Z", "+00:00")) - datetime.fromisoformat(start.replace("Z", "+00:00"))).total_seconds() / 3600


class RepoStrategies:
    def __init__(self):
        self.path = DATA_DIR / "repo_strategy.json"
        self.lock = threading.Lock()
        self.version = 0
        self.strategies = {}
        if self.path.exists():
            self.strategies = json.loads(self.path.read_text())
        # Every strategy is taken by the rules of now at once, from the numbers it has (11-29: new bars and
        # MIN_OUTSIDERS). One whose take changed no longer matches its notes_take: due, so it is made again in its turn.
        # Older versions than 2 may not have the numbers decide reads: they are due anyway.
        for strategy in self.strategies.values():
            if strategy.get("error") or not strategy.get("classes") or strategy.get("version") not in [2, STRATEGY_VERSION]:
                continue
            decide(strategy, strategy.get("matters", False))
            # Made by version 2 (11-28, an hour before 3): the same numbers, made again in their turn (notes_take None).
            if strategy["version"] == 2:
                strategy["version"] = STRATEGY_VERSION
                strategy["notes_take"] = None

    def save(self) -> None:
        """Write the strategies to disk. Called with the lock held, after every change."""
        self.version += 1
        self.path.parent.mkdir(parents=True, exist_ok=True)
        # Write, then rename: a crash never leaves half a file.
        temporary = self.path.with_name(self.path.name + ".tmp")
        temporary.write_text(json.dumps(self.strategies))
        temporary.replace(self.path)

    def get(self, name: str) -> dict | None:
        """The repo's strategy, or None when it has none yet (or only a failed one)."""
        with self.lock:
            strategy = self.strategies.get(name.lower())
            if strategy is None or strategy.get("error") or strategy.get("version") != STRATEGY_VERSION:
                return None
            return copy.deepcopy(strategy)

    def all(self) -> dict:
        with self.lock:
            return copy.deepcopy(self.strategies)

    def due(self, name: str) -> bool:
        """No strategy yet, one from older rules, one whose notes are for other classes, or one older than
        REFRESH_DAYS; a failed one after a while (module docstring)."""
        with self.lock:
            strategy = copy.deepcopy(self.strategies.get(name.lower()))
        if strategy is None or strategy.get("version") != STRATEGY_VERSION:
            return True
        now = datetime.now(UTC)
        if strategy.get("error"):
            return now - datetime.fromisoformat(strategy["made_at"]) > timedelta(hours=1)
        if strategy.get("failed_at") and now - datetime.fromisoformat(strategy["failed_at"]) < timedelta(hours=RETRY_HOURS):
            return False
        if strategy.get("notes_take") != strategy["take"]:
            return True
        return now - datetime.fromisoformat(strategy["made_at"]) > timedelta(days=REFRESH_DAYS)

    def put(self, name: str, strategy: dict) -> None:
        with self.lock:
            self.strategies[name.lower()] = strategy
            self.save()

    def fail(self, name: str, error: str) -> None:
        """Making it failed: the last good strategy stays, with when and why; with none, an error record."""
        now = datetime.now(UTC).isoformat()
        with self.lock:
            old = self.strategies.get(name.lower())
            if old is not None and not old.get("error") and old.get("version") == STRATEGY_VERSION:
                old["failed_at"] = now
                old["last_error"] = error
            else:
                self.strategies[name.lower()] = {"made_at": now, "version": STRATEGY_VERSION, "error": error}
            self.save()

    def set_matters(self, name: str, matters: bool) -> None:
        """A repo moved into or out of Target / Prioritized: its bar and the classes it takes follow at once, from the
        chances it has."""
        with self.lock:
            strategy = self.strategies.get(name.lower())
            if strategy is None or strategy.get("error") or strategy.get("matters") == matters:
                return
            decide(strategy, matters)
            self.save()

    def chance(self, name: str, kind: str | None, severity: str | None) -> float | None:
        """The chance a PR of ours for an issue of this kind and severity gets merged there, None when the repo has no
        strategy or the issue's class isn't known yet."""
        strategy = self.get(name)
        found = issue_class(kind, severity)
        if strategy is None or found is None:
            return None
        return strategy["classes"][found]["chance"]

    def allows(self, name: str, kind: str | None, severity: str | None, lines: int | None) -> bool:
        """Whether an issue may be taken there: the repo has a strategy, the issue's class is one it takes, and its
        fix isn't bigger than the sizes that still make the bar."""
        strategy = self.get(name)
        found = issue_class(kind, severity)
        if strategy is None or found is None or found not in strategy["take"]:
            return False
        return strategy["max_lines"] is None or lines is None or lines <= strategy["max_lines"]


def decide(strategy: dict, matters: bool) -> None:
    """Set the bar, the classes taken and max_lines from the chances (module docstring, step 5)."""
    strategy["matters"] = matters
    strategy["bar"] = BAR
    if matters:
        strategy["bar"] = MATTER_BAR
    strategy["take"] = []
    # Too few outsiders read: a mirror, or a repo nobody outside sends PRs to. Its chances say nothing, so nothing is
    # taken, even where it matters. A strategy without these numbers counts as none read.
    authors = (strategy.get("overall") or {}).get("authors") or 0
    for name in CLASSES:
        chance = strategy["classes"][name]["chance"]
        if chance is None or authors < MIN_OUTSIDERS:
            continue
        if chance >= BAR:
            strategy["take"].append(name)
        elif matters and chance >= MATTER_ALL_BAR:
            strategy["take"].append(name)
        elif matters and name in SEVERE and chance >= MATTER_BAR:
            strategy["take"].append(name)
    # A critical bug with no chance of its own (too few of them) goes with high bugs when those are taken.
    if strategy["classes"]["critical bug"]["chance"] is None and "high bug" in strategy["take"]:
        strategy["take"].insert(0, "critical bug")
    # Sizes with a chance under SIZE_SHARE of the best size's do clearly worse: the limit is the biggest size that
    # doesn't, below the biggest that does. Sizes with no chance say nothing. None: no limit, when no size does worse.
    strategy["max_lines"] = None
    known = [(index, top, strategy["sizes"][name]["chance"]) for index, (name, top) in enumerate(SIZES) if strategy["sizes"][name]["chance"] is not None]
    if known:
        best = max(chance for index, top, chance in known)
        worse = [index for index, top, chance in known if chance < best * SIZE_SHARE]
        if worse:
            for index, top, chance in known:
                if index < max(worse) and chance >= best * SIZE_SHARE:
                    strategy["max_lines"] = top


async def make(name: str, matters: bool, ours: list[dict], login: str = "", now: datetime | None = None) -> dict:
    """Make the repo's strategy from its PR history (module docstring). ours: our PRs there (pr_tracking.py records:
    number, title, labels, additions, deletions, state, opened_at, author, closed_by); login: ours on GitHub, so our
    PRs count as ours, not an outsider's. Raises on a GitHub or Claude failure."""
    if now is None:
        now = datetime.now(UTC)
    owner, repo = name.split("/")
    me = (login or "").lower()
    now_text = now.strftime("%Y-%m-%dT%H:%M:%SZ")

    # 1. The history, newest first, from MIN_AGE_DAYS ago.
    before = (now - timedelta(days=MIN_AGE_DAYS)).strftime("%Y-%m-%dT%H:%M:%SZ")
    oldest_allowed = (now - timedelta(days=MAX_DAYS)).strftime("%Y-%m-%dT%H:%M:%SZ")
    nodes = []
    seen = set()
    outside_count = 0
    done = False
    while not done:
        after = None
        got = 0
        for _ in range(HISTORY_PAGES):
            page = await asyncio.to_thread(get_pr_history_page, owner, repo, before, after)
            for node in page["nodes"]:
                if not node or node["number"] in seen:
                    continue
                seen.add(node["number"])
                got += 1
                if node["createdAt"] < oldest_allowed:
                    done = True
                    break
                nodes.append(node)
                if node["authorAssociation"] not in MAINTAINERS:
                    outside_count += 1
            if done or outside_count >= OUTSIDE_SEEN or len(nodes) >= READ_PRS:
                done = True
                break
            if not page["pageInfo"]["hasNextPage"]:
                break
            after = page["pageInfo"]["endCursor"]
        # A query gives 1,000 at most: the next one starts at the oldest read. One that brought nothing new ends it.
        if not done and got > 0 and nodes:
            before = nodes[-1]["createdAt"]
        else:
            done = True

    # Who is staff: maintainers by association, bots, and everyone who merged a PR.
    staff = set()
    for node in nodes:
        if node["mergedBy"] is not None:
            staff.add(node["mergedBy"]["login"].lower())
    by_author = {}
    for node in nodes:
        author = node["author"]
        if author is None:
            continue
        login_of = author["login"].lower()
        if node["authorAssociation"] in MAINTAINERS or author["__typename"] != "User" or BOT_NAME.search(login_of):
            staff.add(login_of)
        by_author.setdefault(login_of, []).append(node)

    # Regulars: a fast lane at merge.
    regulars = []
    for login_of, prs in by_author.items():
        if login_of in staff:
            continue
        waits = [hours(pr["createdAt"], pr["mergedAt"]) for pr in prs if pr["mergedAt"]]
        if len(waits) >= REGULAR_MERGED and statistics.median(waits) < REGULAR_HOURS:
            regulars.append(login_of)

    # 2. settle_days: by when NINETY of the outsiders' merged PRs were merged. Ours aren't an outsider's: they count
    # by themselves below.
    outside = []
    for login_of, prs in by_author.items():
        if login_of in staff or login_of in regulars or login_of == me:
            continue
        for pr in prs:
            if pr["isDraft"]:
                continue
            if pr["state"] == "CLOSED" and not pr["mergedAt"] and hours(pr["createdAt"], pr["closedAt"]) < WITHDRAWN_HOURS:
                continue
            outside.append(pr)
    waits = sorted(hours(pr["createdAt"], pr["mergedAt"]) / 24 for pr in outside if pr["mergedAt"])
    settle_days = MIN_AGE_DAYS
    if waits:
        settle_days = min(MAX_SETTLE_DAYS, max(MIN_AGE_DAYS, waits[min(len(waits) - 1, int(len(waits) * NINETY))]))
    # Only PRs opened settle_days ago or more, whatever happened to them: counting the quick merges among younger ones
    # but not the ones still open would make the chance look better than it is.
    settled = []
    for pr in outside:
        age = hours(pr["createdAt"], now_text) / 24
        if age >= settle_days:
            settled.append(pr)

    # Noise: people with NOISE_PRS or more settled PRs and none merged.
    counts = {}
    for pr in settled:
        login_of = pr["author"]["login"].lower()
        merged, total = counts.get(login_of, (0, 0))
        counts[login_of] = (merged + (1 if pr["mergedAt"] else 0), total + 1)
    noise = [login_of for login_of, (merged, total) in counts.items() if total >= NOISE_PRS and merged == 0]
    settled = [pr for pr in settled if pr["author"]["login"].lower() not in noise]

    # Our own settled PRs there, shaped like the history's: merged, closed by someone else, or open past settle_days.
    # The ones we closed ourselves, and the open ones not settled yet, say nothing.
    mine = []
    our_open = 0
    numbers = set(pr["number"] for pr in settled)
    for pr in ours:
        old_enough = hours(pr["opened_at"], now_text) / 24 >= OURS_MIN_AGE_DAYS
        merged = pr["state"] == "merged"
        rejected = pr["state"] == "closed" and (pr.get("closed_by") or "").lower() != (pr.get("author") or "").lower()
        stale = pr["state"] == "open"
        if pr["state"] == "open" and not old_enough:
            our_open += 1
        if not old_enough or not (merged or rejected or stale) or pr["number"] in numbers:
            continue
        mine.append({
            "number": pr["number"],
            "title": pr.get("title") or "",
            "labels": {"nodes": [{"name": label} for label in pr.get("labels") or []]},
            "additions": pr.get("additions") or 0,
            "deletions": pr.get("deletions") or 0,
            "mergedAt": "merged" if merged else None,
            "ours": True,
        })

    # 3. The class of each settled outsider PR and of ours, from Claude: CLASSIFY_PER_RUN a run, CLASSIFY_AT_ONCE runs
    # at a time. A run that fails leaves its PRs out; most of them failing fails the strategy.
    kinds = {}
    failures = []

    async def classify(chunk: list[dict]) -> None:
        lines = []
        for pr in chunk:
            labels = ", ".join(label["name"] for label in pr["labels"]["nodes"]) or "none"
            lines.append(f"#{pr['number']}: {pr['title']} [labels: {labels}; {pr['additions'] + pr['deletions']} lines]")
        prompt = (
            f"Below are pull requests outside contributors sent to the GitHub project {name}, each with its title, "
            "labels and size. For each one, say what kind of change it is, and how bad the problem it fixes is.\n\n"
            "kind: bug (it fixes wrong behavior: a crash, an error, a wrong result, a broken feature), feature (new "
            "behavior or an improvement, performance included), docs (documentation only), other (tests only, "
            "refactoring, CI, build, dependencies, chores, translations).\n\n"
            f"{SEVERITY_TEXT} For a feature, docs or other, normal or low.\n\n"
            "Answer for every pull request, by its number.\n\n" + "\n".join(lines)
        )
        try:
            answer = await judge(prompt, CLASSIFY_SCHEMA, "low", "strategy_classes")
        except Exception as error:
            failures.append(str(error))
            return
        for item in answer["prs"]:
            kinds[item["number"]] = (item["kind"], item["severity"])

    everything = settled + mine
    chunks = [everything[start:start + CLASSIFY_PER_RUN] for start in range(0, len(everything), CLASSIFY_PER_RUN)]
    for start in range(0, len(chunks), CLASSIFY_AT_ONCE):
        await asyncio.gather(*[classify(chunk) for chunk in chunks[start:start + CLASSIFY_AT_ONCE]])
    if chunks and len(failures) * 2 > len(chunks):
        raise ValueError(f"Claude failed on most of the PRs' classes: {failures[0]}")

    # 4. The chances: one vote a person for the outsiders, one a PR for ours, shrunk towards the overall chance (and
    # that towards OVERALL_PRIOR); none with fewer than MIN_EVIDENCE people and PRs of ours behind it.
    votes = {}
    for pr in settled:
        login_of = pr["author"]["login"].lower()
        votes[login_of] = votes.get(login_of, 0) + 1

    def rate(prs: list[dict], prior: float | None) -> dict:
        # One vote a person within this class or size: their PRs in it share it.
        here = {}
        for pr in prs:
            if not pr.get("ours"):
                here[pr["author"]["login"].lower()] = here.get(pr["author"]["login"].lower(), 0) + 1
        merged_votes = 0
        all_votes = 0
        people = set()
        our_count = 0
        for pr in prs:
            weight = 1
            if pr.get("ours"):
                our_count += 1
            else:
                people.add(pr["author"]["login"].lower())
                weight = 1 / here[pr["author"]["login"].lower()]
            all_votes += weight
            if pr["mergedAt"]:
                merged_votes += weight
        chance = None
        if len(people) + our_count >= MIN_EVIDENCE:
            chance = (merged_votes + SHRINK * (OVERALL_PRIOR if prior is None else prior)) / (all_votes + SHRINK)
        merged_count = len([pr for pr in prs if pr["mergedAt"]])
        return {"chance": chance, "prs": len(prs), "merged": merged_count, "authors": len(people), "ours": our_count}

    classified = [pr for pr in everything if pr["number"] in kinds]
    overall = rate(classified, None)
    classes = {}
    for class_name in CLASSES:
        members = []
        for pr in classified:
            kind, severity = kinds[pr["number"]]
            found = issue_class(kind, severity)
            if kind == "other":
                found = "other"
            if found == class_name:
                members.append(pr)
        classes[class_name] = rate(members, overall["chance"])
        if overall["chance"] is None:
            classes[class_name]["chance"] = None
    sizes = {}
    for size, top in SIZES:
        members = [pr for pr in classified if size_name(pr["additions"] + pr["deletions"]) == size]
        sizes[size] = rate(members, overall["chance"])
        if overall["chance"] is None:
            sizes[size]["chance"] = None

    our_merged = len([pr for pr in mine if pr["mergedAt"]])
    our_closed = len(mine) - our_merged
    our_rate = None
    if mine:
        our_rate = our_merged / len(mine)
    outsiders = [pr for pr in classified if not pr.get("ours")]

    merged_waits = sorted(hours(pr["createdAt"], pr["mergedAt"]) for pr in outsiders if pr["mergedAt"])
    speed = {"median_hours": None, "day": None, "week": None}
    if merged_waits:
        speed = {
            "median_hours": statistics.median(merged_waits),
            "day": len([wait for wait in merged_waits if wait <= 24]) / len(merged_waits),
            "week": len([wait for wait in merged_waits if wait <= 24 * 7]) / len(merged_waits),
        }

    strategy = {
        "made_at": now.isoformat(),
        "version": STRATEGY_VERSION,
        "read": {
            "prs": len(nodes),
            "newest": nodes[0]["createdAt"] if nodes else None,
            "oldest": nodes[-1]["createdAt"] if nodes else None,
            "outside_prs": len(outsiders),
            "outside_authors": len(votes),
            "staff": len(staff),
            "regulars": regulars,
            "noise": noise,
            "settle_days": settle_days,
        },
        "overall": overall,
        "classes": classes,
        "sizes": sizes,
        "speed": speed,
        "ours": {"merged": our_merged, "closed": our_closed, "open": our_open, "rate": our_rate},
        "summary": "",
        "focus": "",
        "avoid": [],
        "fixer": "",
        "issue_labels": [],
        "skip_labels": [],
        "notes_take": [],
        "error": None,
    }
    decide(strategy, matters)
    # 6. No class taken: nothing to look for there, and no notes.
    strategy["notes_take"] = list(strategy["take"])
    if not strategy["take"]:
        strategy["summary"] = "No kind of issue gets an outsider's PR merged here often enough."
        if overall["authors"] < MIN_OUTSIDERS:
            strategy["summary"] = f"Too few outsiders send PRs here to go by: {overall['authors']} read, {MIN_OUTSIDERS} needed."
        strategy["focus"] = "No issue fits."
        return strategy

    # The notes, from reading a sample of what was and wasn't merged.
    merged_sample = []
    other_sample = []
    sampled = set()
    for pr in outsiders:
        login_of = pr["author"]["login"].lower()
        if login_of in sampled:
            continue
        if pr["mergedAt"] and len(merged_sample) < SAMPLE:
            merged_sample.append(pr)
            sampled.add(login_of)
        elif not pr["mergedAt"] and len(other_sample) < SAMPLE:
            other_sample.append(pr)
            sampled.add(login_of)
    details = {}
    if merged_sample or other_sample:
        details = await asyncio.to_thread(get_pr_details, owner, repo, [pr["number"] for pr in merged_sample + other_sample])
    label_counts = {}
    for pr in outsiders:
        for label in pr["labels"]["nodes"]:
            merged, total = label_counts.get(label["name"], (0, 0))
            label_counts[label["name"]] = (merged + (1 if pr["mergedAt"] else 0), total + 1)
    label_lines = [f"- {label}: {merged} of {total} merged" for label, (merged, total) in sorted(label_counts.items(), key=lambda item: -item[1][1])[:40]]

    def describe(pr: dict) -> str:
        detail = details.get(pr["number"]) or {}
        outcome = "merged after " + f"{hours(pr['createdAt'], pr['mergedAt']):.0f} h" if pr["mergedAt"] else ("closed without a merge" if pr["state"] == "CLOSED" else "still open, not merged")
        kind, severity = kinds[pr["number"]]
        labels = ", ".join(label["name"] for label in pr["labels"]["nodes"]) or "none"
        text = f"#{pr['number']} {pr['title']} ({outcome}; {kind}, {severity}; {pr['additions'] + pr['deletions']} lines; labels: {labels})\n"
        body = (detail.get("body") or "").strip()
        if body:
            text += f"Description: {body[:BODY_CHARS]}\n"
        for issue in (detail.get("closingIssuesReferences") or {}).get("nodes") or []:
            issue_labels = ", ".join(label["name"] for label in issue["labels"]["nodes"]) or "none"
            text += f"Closes issue #{issue['number']}: {issue['title']} (labels: {issue_labels})\n"
        for comment in (detail.get("comments") or {}).get("nodes") or []:
            who = (comment.get("author") or {}).get("login") or "ghost"
            text += f"Comment by {who} [{comment['authorAssociation']}]: {(comment['body'] or '')[:COMMENT_CHARS]}\n"
        return text

    table = "\n".join(
        f"- {class_name}: chance {('%.0f%%' % (100 * each['chance'])) if each['chance'] is not None else 'unknown'}, {each['merged']} of {each['prs']} PRs merged, {each['authors']} people, {each['ours']} of ours"
        for class_name, each in classes.items()
    )
    size_table = "\n".join(
        f"- up to {size} lines: chance {('%.0f%%' % (100 * each['chance'])) if each['chance'] is not None else 'unknown'}, {each['prs']} PRs" if size != "more" else f"- over 500 lines: chance {('%.0f%%' % (100 * each['chance'])) if each['chance'] is not None else 'unknown'}, {each['prs']} PRs"
        for size, each in sizes.items()
    )
    speed_text = "no merges"
    if speed["median_hours"] is not None:
        speed_text = f"median {speed['median_hours']:.0f} h from opening to merge; {100 * speed['day']:.0f}% within a day, {100 * speed['week']:.0f}% within a week"
    prompt = (
        f"We send pull requests to the GitHub project {name} as an outside contributor, a newcomer there, with AI "
        "agents that fix issues. What matters most is that our PRs get merged: we only take issues whose kind gets "
        "merged often for outsiders. Below is what happened to the outsiders' PRs there (maintainers, bots, staff and "
        "fast-lane regulars left out; spam left out; each person counts once), then a sample of merged and not merged "
        "ones to read.\n\n"
        f"Outsider PRs read: {len(outsiders)} from {len(votes)} people. Overall chance of a merge: "
        f"{('%.0f%%' % (100 * overall['chance'])) if overall['chance'] is not None else 'unknown'}. Speed: {speed_text}. "
        f"Our own record there: {our_merged} merged, {our_closed} not merged, {our_open} still open.\n"
        f"By class:\n{table}\nBy size:\n{size_table}\n"
        f"We take: {', '.join(strategy['take']) or 'none'} (any kind at {100 * BAR:.0f}% or more; in a repo that matters to "
        f"us, any kind from {100 * MATTER_ALL_BAR:.0f}% and severe bugs from {100 * MATTER_BAR:.0f}%).\n"
        f"Labels on these PRs:\n" + "\n".join(label_lines) + "\n\n"
        "Merged:\n" + "\n".join(describe(pr) for pr in merged_sample) + "\n"
        "Not merged:\n" + "\n".join(describe(pr) for pr in other_sample) + "\n"
        "Write, in plain words:\n"
        "- summary: two or three sentences on what gets outsiders' PRs merged here and what doesn't.\n"
        "- focus: one sentence telling a scan of the repo's open issues which ones to keep, for the classes we take "
        "(none taken: say no issue fits).\n"
        "- avoid: short items on what gets outsiders' PRs closed or ignored here.\n"
        "- fixer: what our PR must be like to get merged here (proof, tests, size, description, how fast the project "
        "decides, review bots and what they want), in a few sentences.\n"
        "- issue_labels: the project's own issue or PR labels that mark the classes we take (priority labels like P1, "
        "a bug label), exactly as written above; empty when no label tells them.\n"
        "- skip_labels: labels that mean an issue or PR isn't for outsiders here, exactly as written above; empty when "
        "none."
    )
    notes = await judge(prompt, NOTES_SCHEMA, "high", "strategy_notes", MODELS["repo_strategy"])
    strategy.update({key: notes[key] for key in ["summary", "focus", "avoid", "fixer", "issue_labels", "skip_labels"]})
    return strategy
