"""Each repo's strategy (github_searcher/repo_strategy.py): which PRs count as an outsider's, the chance of each kind of
issue, the bar a kind must make (80%; in a repo that matters 70%, or 50% for severe bugs; nothing with fewer than 10
outsiders read), and the store's answers to the Issues board.

GitHub and Claude are fakes: the PR history is hand-made in the shape search.py's PR_HISTORY_QUERY gives, each PR's class
is set by its title ("crash ...", "fix ...", "add ...", "docs ..."), and "now" is fixed at NOW. The cases rebuild what
the user saw on openclaw (11-28): staff GitHub shows as CONTRIBUTOR, fast-lane regulars, people sending many PRs none of
which merged, P0/P1 fixes merging far more often than the rest. The store keeps its file in pytest's temporary folder,
never in DATA_DIR."""

import asyncio
import copy
import json
from datetime import UTC, datetime, timedelta

import pytest

from github_searcher import repo_strategy
from github_searcher.repo_strategy import BAR, MATTER_BAR, RepoStrategies, issue_class

NOW = datetime(2026, 11, 28, 12, 0, tzinfo=UTC)
COUNTER = {"number": 1000}


def stamp(days_ago: float) -> str:
    return (NOW - timedelta(days=days_ago)).strftime("%Y-%m-%dT%H:%M:%SZ")


def pr(login: str, title: str, days_ago: float, merged_after_hours: float | None = None, closed_after_hours: float | None = None,
       association: str = "CONTRIBUTOR", kind: str = "User", merged_by: str = "maya", lines: int = 40, labels: list[str] | None = None,
       draft: bool = False) -> dict:
    """One PR as the history query gives it. Merged when merged_after_hours is given, closed unmerged when
    closed_after_hours is, else open."""
    COUNTER["number"] += 1
    created = NOW - timedelta(days=days_ago)
    node = {
        "number": COUNTER["number"],
        "title": title,
        "createdAt": created.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "closedAt": None,
        "mergedAt": None,
        "state": "OPEN",
        "isDraft": draft,
        "additions": lines,
        "deletions": 0,
        "authorAssociation": association,
        "author": {"login": login, "__typename": kind},
        "mergedBy": None,
        "labels": {"nodes": [{"name": label} for label in labels or []]},
    }
    if merged_after_hours is not None:
        at = (created + timedelta(hours=merged_after_hours)).strftime("%Y-%m-%dT%H:%M:%SZ")
        node.update({"state": "MERGED", "mergedAt": at, "closedAt": at, "mergedBy": {"login": merged_by}})
    if closed_after_hours is not None:
        at = (created + timedelta(hours=closed_after_hours)).strftime("%Y-%m-%dT%H:%M:%SZ")
        node.update({"state": "CLOSED", "closedAt": at})
    return node


def kind_of(title: str) -> tuple[str, str]:
    """The fake Claude's class: by the title's first word."""
    first = title.split()[0]
    return {
        "crash": ("bug", "critical"),
        "break": ("bug", "high"),
        "fix": ("bug", "normal"),
        "polish": ("bug", "low"),
        "add": ("feature", "normal"),
        "docs": ("docs", "low"),
        "test": ("other", "low"),
    }[first]


@pytest.fixture
def github(tmp_path, monkeypatch):
    """The fakes: history["nodes"] is the repo's PR history, newest first; calls counts Claude's runs by what."""
    monkeypatch.setattr(repo_strategy, "DATA_DIR", tmp_path)
    state = {"nodes": [], "calls": {}, "prompts": []}

    def get_pr_history_page(owner, repo, before, after):
        nodes = [node for node in state["nodes"] if node["createdAt"] < before]
        nodes.sort(key=lambda node: node["createdAt"], reverse=True)
        start = int(after or 0)
        page = nodes[start:start + 100]
        return {"pageInfo": {"hasNextPage": start + 100 < len(nodes), "endCursor": str(start + 100)}, "nodes": page}

    def get_pr_details(owner, repo, numbers):
        return {number: {"number": number, "body": "A fix.", "closingIssuesReferences": {"nodes": []}, "comments": {"nodes": []}} for number in numbers}

    async def judge(prompt, schema, effort="medium", what="", model=""):
        state["calls"][what] = state["calls"].get(what, 0) + 1
        state["prompts"].append(prompt)
        if what == "strategy_classes":
            answers = []
            for line in prompt.split("\n"):
                if line.startswith("#") and ": " in line:
                    number = int(line[1:line.index(":")])
                    title = line[line.index(": ") + 2:line.index(" [labels")]
                    kind, severity = kind_of(title)
                    answers.append({"number": number, "kind": kind, "severity": severity})
            return {"prs": answers}
        return {"summary": "Crashes merge.", "focus": "Keep crashes.", "avoid": ["Docs"], "fixer": "Prove it.", "issue_labels": ["P0"], "skip_labels": []}

    monkeypatch.setattr(repo_strategy, "get_pr_history_page", get_pr_history_page)
    monkeypatch.setattr(repo_strategy, "get_pr_details", get_pr_details)
    monkeypatch.setattr(repo_strategy, "judge", judge)
    return state


def make(github, matters=False, ours=None):
    return asyncio.run(repo_strategy.make("org/repo", matters, ours or [], "me", now=NOW))


def test_staff_bots_regulars_noise_and_withdrawn_dont_count(github):
    """Only a newcomer's chances count: maintainers, staff GitHub shows as CONTRIBUTOR (they merged a PR), bots by type
    or by name, fast-lane regulars, people with 3 settled PRs and none merged, PRs closed within the hour and drafts are
    all left out."""
    nodes = []
    # Outsiders: ana merged, ben not merged (closed after 2 days).
    nodes.append(pr("ana", "crash on start", 20, merged_after_hours=10))
    nodes.append(pr("ben", "crash on exit", 20, closed_after_hours=48))
    # A maintainer, and staff shown as CONTRIBUTOR: steve merges others' PRs.
    nodes.append(pr("maya", "crash in sync", 20, merged_after_hours=1, association="MEMBER"))
    nodes.append(pr("steve", "crash in auth", 20, merged_after_hours=1))
    nodes.append(pr("cara", "crash in ui", 20, merged_after_hours=5, merged_by="steve"))
    # Bots: one by type, one by name.
    nodes.append(pr("dependabot", "fix deps", 20, merged_after_hours=1, kind="Bot"))
    nodes.append(pr("roboclaw-bot", "fix lint", 20, merged_after_hours=1))
    # A fast-lane regular: 5 merged, each within the hour.
    for day in range(5):
        nodes.append(pr("pat", "fix thing", 20 + day, merged_after_hours=0.5))
    # Noise: 3 settled, none merged.
    for day in range(3):
        nodes.append(pr("spam", "fix everything", 20 + day, closed_after_hours=30))
    # Withdrawn within the hour, and a draft.
    nodes.append(pr("dina", "fix typo", 20, closed_after_hours=0.2))
    nodes.append(pr("erin", "fix layout", 20, draft=True))
    github["nodes"] = nodes
    strategy = make(github)
    assert "pat" in strategy["read"]["regulars"]
    assert "spam" in strategy["read"]["noise"]
    # ana, ben and cara are the outsiders read: 2 of their 3 crashes merged.
    assert strategy["overall"]["prs"] == 3
    assert strategy["overall"]["merged"] == 2
    assert strategy["classes"]["critical bug"]["prs"] == 3
    assert strategy["read"]["outside_authors"] == 3


def test_young_open_prs_wait_and_old_ones_count_as_not_merged(github):
    """Only PRs opened MIN_AGE_DAYS (14) ago or more are read. An open PR younger than settle_days isn't decided yet:
    left out. One older counts as not merged, as it is for a newcomer left waiting."""
    nodes = []
    for index in range(10):
        nodes.append(pr(f"m{index}", "fix merged", 30, merged_after_hours=24))
    nodes.append(pr("fresh", "fix fresh", 5))
    nodes.append(pr("young", "fix young", 16))
    nodes.append(pr("old", "fix old", 40))
    github["nodes"] = nodes
    strategy = make(github)
    assert strategy["read"]["settle_days"] == 14
    # 10 merged, the old open one and the young one (16 days, settle 14); the fresh one isn't read.
    assert strategy["overall"]["prs"] == 12
    github["nodes"] = nodes + [pr(f"slow{index}", "fix slow", 50, merged_after_hours=24 * 20) for index in range(10)]
    strategy = make(github)
    # Merges now take up to 20 days: a 16-day-old open PR isn't decided yet.
    assert strategy["read"]["settle_days"] > 16
    assert strategy["overall"]["prs"] == 21


def test_one_vote_a_person(github):
    """One person with many PRs weighs as much as one with one: ten docs PRs from one person (2 merged) and one merged
    docs PR from each of three others make (3 + 0.2) of 4 votes, pulled towards 30% by 2 votes: 63%, not 5 of 13."""
    nodes = [pr(f"solo{each}", "docs page", 20, merged_after_hours=5) for each in range(3)]
    # 2 merged of 10: not noise (noise is none merged).
    for day in range(10):
        nodes.append(pr("busy", "docs other page", 20 + day, merged_after_hours=5 if day < 2 else None, closed_after_hours=None if day < 2 else 30))
    github["nodes"] = nodes
    strategy = make(github)
    assert strategy["overall"]["chance"] == pytest.approx((3.2 + 0.6) / 6)


def test_too_little_evidence_takes_nothing(github):
    """Two outsiders whose PRs all merged say little: no class has a chance, nothing is taken, and no notes are asked
    for (review, 11-28: empty classes took the overall chance, so a repo with 2 merged features took every kind)."""
    github["nodes"] = [pr("ana", "add one", 20, merged_after_hours=5), pr("ben", "add two", 20, merged_after_hours=5)]
    github["nodes"] += [pr(f"m{each}", "fix stuff", 20, merged_after_hours=1, association="MEMBER") for each in range(20)]
    strategy = make(github)
    assert strategy["overall"]["chance"] is None
    assert all(each["chance"] is None for each in strategy["classes"].values())
    assert strategy["take"] == []
    assert "strategy_notes" not in github["calls"]
    assert strategy["focus"] == "No issue fits."


def test_empty_class_isnt_taken(github):
    """A Target repo whose crashes merge 60% and normal bugs 33%: high bugs, features and docs have no PRs, so no chance,
    and only critical bugs are taken."""
    nodes = []
    for each in range(10):
        nodes.append(pr(f"c{each}", "crash here", 20, merged_after_hours=10 if each < 6 else None, closed_after_hours=None if each < 6 else 40))
    for each in range(20):
        nodes.append(pr(f"n{each}", "fix there", 20, merged_after_hours=10 if each < 6 else None, closed_after_hours=None if each < 6 else 40))
    github["nodes"] = nodes
    strategy = make(github, matters=True)
    assert strategy["classes"]["high bug"]["chance"] is None
    assert strategy["take"] == ["critical bug"]


def test_openclaw_like_takes_only_severe_bugs_when_it_matters(github):
    """openclaw, 11-28: P0/P1 fixes merge for outsiders about half the time, everything else about a quarter. A repo that
    matters (Target or Prioritized) takes severe bugs at 50%: critical and high bugs only. Anywhere else (80%) nothing."""
    nodes = []
    index = 0
    for each in range(20):
        index += 1
        nodes.append(pr(f"c{index}", "crash in gateway", 20, merged_after_hours=10 if each < 14 else None, closed_after_hours=None if each < 14 else 40))
        index += 1
        nodes.append(pr(f"h{index}", "break login", 20, merged_after_hours=10 if each < 12 else None, closed_after_hours=None if each < 12 else 40))
    for each in range(60):
        index += 1
        nodes.append(pr(f"n{index}", "fix label", 20, merged_after_hours=10 if each < 12 else None, closed_after_hours=None if each < 12 else 40))
        index += 1
        nodes.append(pr(f"f{index}", "add option", 20, merged_after_hours=10 if each < 10 else None, closed_after_hours=None if each < 10 else 40))
        index += 1
        nodes.append(pr(f"d{index}", "docs fix", 20, merged_after_hours=10 if each < 6 else None, closed_after_hours=None if each < 6 else 40))
    github["nodes"] = nodes
    strategy = make(github, matters=True)
    assert strategy["bar"] == MATTER_BAR
    assert strategy["take"] == ["critical bug", "high bug"]
    assert strategy["classes"]["normal bug"]["chance"] < MATTER_BAR
    strategy = make(github, matters=False)
    assert strategy["bar"] == BAR
    assert strategy["take"] == []


def test_friendly_repo_takes_everything_that_merges(github):
    """psalm, 11-28: nearly every outsider PR merges. Every class with data makes 80%."""
    nodes = []
    for each in range(30):
        nodes.append(pr(f"a{each}", "fix inference", 20, merged_after_hours=100))
        nodes.append(pr(f"b{each}", "add flag", 20, merged_after_hours=100))
    nodes.append(pr("z", "fix other", 20, closed_after_hours=50))
    github["nodes"] = nodes
    strategy = make(github)
    assert "normal bug" in strategy["take"]
    assert "feature" in strategy["take"]
    assert strategy["max_lines"] is None


def test_our_record_counts_in_its_class(github):
    """Our own settled PRs there count a vote each in their own class: 2 merged normal bugs move normal bugs a little,
    20 a lot, and crashes not at all (review, 11-28: a shift on every class let weak classes in). Our PRs we closed
    ourselves don't count, nor do young open ones; our login's PRs in the history aren't an outsider's."""
    nodes = []
    for each in range(20):
        nodes.append(pr(f"a{each}", "fix bug", 20, merged_after_hours=10 if each < 10 else None, closed_after_hours=None if each < 10 else 40))
        nodes.append(pr(f"c{each}", "crash bug", 20, merged_after_hours=10 if each < 10 else None, closed_after_hours=None if each < 10 else 40))
    nodes.append(pr("me", "fix mine", 20, closed_after_hours=40))
    github["nodes"] = nodes
    plain = make(github)
    assert plain["read"]["outside_authors"] == 40

    def ours(count):
        return [{"number": 9000 + each, "title": "fix ours", "labels": [], "additions": 10, "deletions": 0, "state": "merged", "opened_at": stamp(30), "author": "me", "closed_by": None} for each in range(count)]

    few = ours(2) + [{"number": 9900, "title": "fix closed", "labels": [], "state": "closed", "opened_at": stamp(30), "author": "me", "closed_by": "me"}]
    few.append({"number": 9901, "title": "fix open", "labels": [], "state": "open", "opened_at": stamp(2), "author": "me", "closed_by": None})
    some = make(github, ours=few)
    assert some["ours"] == {"merged": 2, "closed": 0, "open": 1, "rate": 1.0}
    many = make(github, ours=ours(20))
    assert plain["classes"]["normal bug"]["chance"] < some["classes"]["normal bug"]["chance"] < many["classes"]["normal bug"]["chance"]
    assert some["classes"]["normal bug"]["chance"] - plain["classes"]["normal bug"]["chance"] < 0.1
    assert many["classes"]["critical bug"]["chance"] == pytest.approx(plain["classes"]["critical bug"]["chance"], abs=0.02)


def test_big_prs_capped_when_they_clearly_do_worse(github):
    """hermes-agent, 11-28: under 50 lines merge, bigger ones almost never. max_lines keeps the big ones out."""
    nodes = []
    for each in range(30):
        nodes.append(pr(f"s{each}", "add plugin", 20, merged_after_hours=10, lines=20))
        nodes.append(pr(f"b{each}", "add feature", 20, closed_after_hours=60, lines=400))
    github["nodes"] = nodes
    strategy = make(github, matters=True)
    assert strategy["max_lines"] == 50


def test_store_answers_for_issues(github, tmp_path):
    """The Issues board asks the store: an issue's class from its kind and severity, its chance, and whether it may be
    taken (a class the strategy takes, not bigger than max_lines). No strategy, a failed one or an unknown severity:
    not taken."""
    assert issue_class("bug", "high") == "high bug"
    assert issue_class("bug", None) == "normal bug"
    assert issue_class("feature", None) == "feature"
    assert issue_class("question", None) == "other"
    assert issue_class(None, "high") is None
    store = RepoStrategies()
    assert not store.allows("org/repo", "bug", "high", 10)
    strategy = {
        "made_at": NOW.isoformat(),
        "version": repo_strategy.STRATEGY_VERSION,
        "overall": {"chance": 0.3, "prs": 20, "merged": 6, "authors": 20, "ours": 0},
        "classes": {name: {"chance": 0.1, "prs": 1, "merged": 0, "authors": 1} for name in repo_strategy.CLASSES},
        "sizes": {name: {"chance": 0.1, "prs": 1, "merged": 0, "authors": 1} for name, top in repo_strategy.SIZES},
        "error": None,
    }
    strategy["classes"]["high bug"]["chance"] = 0.5
    repo_strategy.decide(strategy, True)
    store.put("Org/Repo", strategy)
    assert store.allows("org/repo", "bug", "high", 10)
    assert not store.allows("org/repo", "bug", "normal", 10)
    assert not store.allows("org/repo", "bug", None, 10)
    assert store.chance("ORG/repo", "bug", "high") == 0.5
    # Out of Prioritized: the bar is 80% again, and nothing makes it.
    store.set_matters("org/repo", False)
    assert not store.allows("org/repo", "bug", "high", 10)
    # A failed one counts as none, and is tried again after an hour.
    store.put("org/other", {"made_at": NOW.isoformat(), "version": repo_strategy.STRATEGY_VERSION, "error": "GitHub failed"})
    assert store.get("org/other") is None
    assert RepoStrategies().get("org/repo") is not None


def test_history_reads_across_the_search_cap(github, monkeypatch):
    """GitHub's search gives 1,000 results a query: the read asks again from the oldest one it got, and stops at
    MAX_DAYS."""
    monkeypatch.setattr(repo_strategy, "HISTORY_PAGES", 2)
    nodes = [pr(f"p{each}", "fix many", 15 + each * 0.1, merged_after_hours=10) for each in range(450)]
    nodes.append(pr("ancient", "fix ancient", repo_strategy.MAX_DAYS + 5, merged_after_hours=10))
    github["nodes"] = nodes
    strategy = make(github)
    assert strategy["read"]["prs"] == 450


def test_a_failed_refresh_keeps_the_last_good_strategy(github, tmp_path):
    """Making a strategy again failed (Claude at its limit, GitHub down): the last good one stays in use, with when and
    why, and isn't tried again for RETRY_HOURS; with none before, an error record that counts as none (review, 11-28)."""
    store = RepoStrategies()
    github["nodes"] = [pr(f"a{each}", "crash bug", 20, merged_after_hours=10) for each in range(10)]
    good = make(github)
    store.put("org/repo", good)
    store.fail("org/repo", "Claude is at its limit")
    kept = store.get("org/repo")
    assert kept is not None and kept["take"] == good["take"]
    assert kept["last_error"] == "Claude is at its limit"
    assert not store.due("org/repo")
    store.fail("org/new", "GitHub is down")
    assert store.get("org/new") is None
    assert not store.due("org/new")


def test_moving_into_target_remakes_the_notes(github, tmp_path):
    """A repo moved into Target takes classes its notes weren't written for (they said no issue fits): it is due at
    once, so the scans get notes for what it takes now (review, 11-28)."""
    store = RepoStrategies()
    nodes = []
    for each in range(10):
        nodes.append(pr(f"c{each}", "crash here", 20, merged_after_hours=10 if each < 6 else None, closed_after_hours=None if each < 6 else 40))
    github["nodes"] = nodes
    strategy = make(github, matters=False)
    assert strategy["take"] == []
    # Made just now: made at NOW, it would be due for being older than REFRESH_DAYS once the real date passes NOW.
    strategy["made_at"] = datetime.now(UTC).isoformat()
    store.put("org/repo", strategy)
    assert not store.due("org/repo")
    store.set_matters("org/repo", True)
    assert store.get("org/repo")["take"] == ["critical bug"]
    assert store.due("org/repo")


def test_young_prs_dont_count_merged_or_not(github):
    """Merges there take up to 25 days: PRs opened 16 days ago count neither when merged nor when still open (second
    review, 11-28: their quick merges counted and their open ones didn't, so 20 of 30 read as 20 of 20)."""
    nodes = [pr(f"o{each}", "fix old", 100, merged_after_hours=25 * 24) for each in range(10)]
    nodes += [pr(f"y{each}", "fix young", 16, merged_after_hours=24 if each < 10 else None) for each in range(20)]
    github["nodes"] = nodes
    strategy = make(github)
    assert strategy["read"]["settle_days"] >= 25
    assert strategy["overall"]["prs"] == 10


def test_busy_people_count_once_in_each_class(github):
    """Four people who each sent one rejected low bug and many merged features: in low bugs each has a whole vote, so
    low bugs come out low, not near the overall chance (second review, 11-28)."""
    nodes = [pr(f"f{each}", "add solo", 20, merged_after_hours=10 if each < 14 else None, closed_after_hours=None if each < 14 else 40) for each in range(20)]
    for person in range(4):
        nodes.append(pr(f"busy{person}", "polish label", 20, closed_after_hours=40))
        nodes += [pr(f"busy{person}", "add busy", 20 + each * 0.1, merged_after_hours=10) for each in range(19)]
    github["nodes"] = nodes
    strategy = make(github, matters=True)
    assert strategy["classes"]["low bug"]["chance"] < 0.4
    assert "low bug" not in strategy["take"]


def test_where_it_matters_only_severe_bugs_get_the_lower_bar(github):
    """openclaw, 11-28 live: high bugs merge 55%, polish (low bugs) 57%, normal bugs 31%. In a repo that matters the 50%
    bar is for severe bugs only (the user: "P1 only"), so polish isn't taken; P0s, too few to have a chance of their
    own, go with the P1s."""
    nodes = []
    for each in range(40):
        nodes.append(pr(f"h{each}", "break login", 20, merged_after_hours=10 if each < 22 else None, closed_after_hours=None if each < 22 else 40))
        nodes.append(pr(f"l{each}", "polish label", 20, merged_after_hours=10 if each < 23 else None, closed_after_hours=None if each < 23 else 40))
        nodes.append(pr(f"n{each}", "fix thing", 20, merged_after_hours=10 if each < 12 else None, closed_after_hours=None if each < 12 else 40))
    nodes.append(pr("c0", "crash once", 20, merged_after_hours=10))
    github["nodes"] = nodes
    strategy = make(github, matters=True)
    assert strategy["classes"]["high bug"]["chance"] >= MATTER_BAR
    assert 0.5 < strategy["classes"]["low bug"]["chance"] < 0.7
    assert strategy["classes"]["critical bug"]["chance"] is None
    assert strategy["take"] == ["critical bug", "high bug"]


def test_where_it_matters_severe_bugs_need_half_and_the_rest_70(github):
    """In a repo that matters, severe bugs are taken from 50% and not below (the user, 11-29: never a kind where most
    outsiders' PRs get closed, even there), and any other kind from 70%: we go deep there, features too. Anywhere else
    every kind needs 80%."""
    strategy = {
        "overall": {"chance": 0.5, "prs": 40, "merged": 20, "authors": 20, "ours": 0},
        "classes": {name: {"chance": None, "prs": 0, "merged": 0, "authors": 0, "ours": 0} for name in repo_strategy.CLASSES},
        "sizes": {name: {"chance": None, "prs": 0, "merged": 0, "authors": 0, "ours": 0} for name, top in repo_strategy.SIZES},
    }
    strategy["classes"]["critical bug"]["chance"] = 0.45
    strategy["classes"]["high bug"]["chance"] = 0.45
    strategy["classes"]["feature"]["chance"] = 0.65
    repo_strategy.decide(strategy, True)
    assert strategy["take"] == []
    strategy["classes"]["critical bug"]["chance"] = 0.55
    strategy["classes"]["high bug"]["chance"] = 0.55
    strategy["classes"]["feature"]["chance"] = 0.72
    repo_strategy.decide(strategy, True)
    assert strategy["bar"] == MATTER_BAR
    assert strategy["take"] == ["critical bug", "high bug", "feature"]
    # Not a repo that matters: 80% for every kind.
    repo_strategy.decide(strategy, False)
    assert strategy["bar"] == BAR
    assert strategy["take"] == []
    strategy["classes"]["feature"]["chance"] = 0.82
    repo_strategy.decide(strategy, False)
    assert strategy["take"] == ["feature"]


def test_critical_bugs_go_with_high_bugs(github):
    """Too few critical bugs to have a chance of their own: they are taken when high bugs are, and not when they
    aren't."""
    strategy = {
        "overall": {"chance": 0.5, "prs": 40, "merged": 20, "authors": 20, "ours": 0},
        "classes": {name: {"chance": None, "prs": 0, "merged": 0, "authors": 0, "ours": 0} for name in repo_strategy.CLASSES},
        "sizes": {name: {"chance": None, "prs": 0, "merged": 0, "authors": 0, "ours": 0} for name, top in repo_strategy.SIZES},
    }
    strategy["classes"]["high bug"]["chance"] = 0.55
    repo_strategy.decide(strategy, True)
    assert strategy["take"] == ["critical bug", "high bug"]
    repo_strategy.decide(strategy, False)
    assert strategy["take"] == []


def test_too_few_outsiders_take_nothing(github):
    """A mirror, or a repo with too little outside activity to trust: with fewer than 10 outsiders read nothing is
    taken, whatever the chances and even where it matters; from 10 the chances decide. A strategy with no overall counts
    as none read."""
    strategy = {
        "overall": {"chance": 0.95, "prs": 9, "merged": 9, "authors": 9, "ours": 0},
        "classes": {name: {"chance": 0.95, "prs": 9, "merged": 9, "authors": 9, "ours": 0} for name in repo_strategy.CLASSES},
        "sizes": {name: {"chance": None, "prs": 0, "merged": 0, "authors": 0, "ours": 0} for name, top in repo_strategy.SIZES},
    }
    repo_strategy.decide(strategy, True)
    assert strategy["take"] == []
    repo_strategy.decide(strategy, False)
    assert strategy["take"] == []
    strategy["overall"]["authors"] = 10
    repo_strategy.decide(strategy, False)
    assert strategy["take"] == repo_strategy.CLASSES
    del strategy["overall"]
    repo_strategy.decide(strategy, True)
    assert strategy["take"] == []


def test_a_mirror_takes_nothing(github):
    """Nine outsiders ever got a PR in there, all merged, among the maintainers' own: too few to go by, so nothing is
    taken (even where it matters) and no notes are asked for. A tenth makes it."""
    github["nodes"] = [pr(f"a{each}", "crash here", 20, merged_after_hours=10) for each in range(9)]
    github["nodes"] += [pr(f"m{each}", "fix stuff", 20, merged_after_hours=1, association="MEMBER") for each in range(50)]
    strategy = make(github, matters=True)
    assert strategy["classes"]["critical bug"]["chance"] > 0.9
    assert strategy["take"] == []
    assert "strategy_notes" not in github["calls"]
    assert strategy["focus"] == "No issue fits."
    github["nodes"].append(pr("a9", "crash there", 20, merged_after_hours=10))
    strategy = make(github, matters=True)
    assert strategy["take"] == ["critical bug"]


def test_loading_the_store_takes_by_the_rules_of_now(github, tmp_path):
    """Strategies on disk get the rules of now when the store loads, without being made again (11-29): a Prioritized
    repo whose features merge 72% takes them and drops its high bugs at 45%, a mirror takes nothing. Each whose take
    changed no longer matches its notes, so it is due and gets made again in its turn; one whose take didn't isn't."""
    made_at = datetime.now(UTC).isoformat()
    deep = {
        "made_at": made_at,
        "version": repo_strategy.STRATEGY_VERSION,
        "overall": {"chance": 0.5, "prs": 40, "merged": 20, "authors": 20, "ours": 0},
        "classes": {name: {"chance": None, "prs": 0, "merged": 0, "authors": 0, "ours": 0} for name in repo_strategy.CLASSES},
        "sizes": {name: {"chance": None, "prs": 0, "merged": 0, "authors": 0, "ours": 0} for name, top in repo_strategy.SIZES},
        "matters": True,
        "bar": 0.4,
        "take": ["high bug"],
        "notes_take": ["high bug"],
        "max_lines": None,
        "error": None,
    }
    deep["classes"]["high bug"]["chance"] = 0.45
    deep["classes"]["feature"]["chance"] = 0.72
    steady = copy.deepcopy(deep)
    steady["matters"] = False
    steady["bar"] = BAR
    steady["classes"]["high bug"]["chance"] = 0.9
    steady["classes"]["feature"]["chance"] = None
    steady["take"] = ["critical bug", "high bug"]
    steady["notes_take"] = ["critical bug", "high bug"]
    mirror = copy.deepcopy(steady)
    mirror["overall"]["authors"] = 5
    failed = {"made_at": made_at, "version": repo_strategy.STRATEGY_VERSION, "error": "GitHub failed"}
    everything = {"org/deep": deep, "org/steady": steady, "org/mirror": mirror, "org/failed": failed}
    (tmp_path / "repo_strategy.json").write_text(json.dumps(everything))
    store = RepoStrategies()
    assert store.get("org/deep")["take"] == ["feature"]
    assert store.due("org/deep")
    assert store.get("org/mirror")["take"] == []
    assert store.due("org/mirror")
    assert store.get("org/steady")["take"] == ["critical bug", "high bug"]
    assert not store.due("org/steady")
    assert store.get("org/failed") is None
