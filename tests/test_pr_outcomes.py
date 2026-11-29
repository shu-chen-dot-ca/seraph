"""What became of our merged PRs (github_searcher/pr_outcomes.py): the review rounds a PR took before its merge, what
reverted it, which later PRs may be follow-up fixes and what Claude said of them, when a PR is read again, and the
Insights table's numbers (GET /api/insights).

The timeline items are fakes in get_pr_timeline's shape; our PR is acme/tool#42 by shu, merged on Nov 5. No network:
GitHub and Claude are fakes too. The file is kept in pytest's temporary folder, never in DATA_DIR."""

import asyncio
from datetime import UTC, datetime, timedelta

import pytest

from github_searcher import pr_outcomes
from github_searcher.pr_outcomes import PROutcomes, outcomes_of

SHU = {"login": "shu", "__typename": "User"}
MAYA = {"login": "maya", "__typename": "User"}
CODERABBIT = {"login": "coderabbitai", "__typename": "Bot"}
# Our PR as pr_tracking keeps it.
PR = {
    "id": "acme/tool#42", "repo": "acme/tool", "number": 42, "title": "Fix the crash on empty input",
    "url": "https://github.com/acme/tool/pull/42", "author": "shu", "relation": "author", "state": "merged",
    "opened_at": "2026-11-01T09:00:00Z", "closed_at": "2026-11-05T09:00:00Z",
}
MERGE = {"__typename": "MergedEvent", "createdAt": "2026-11-05T09:00:00Z"}
# The commit it was first sent with, and our pushes after it.
FIRST_COMMIT = {"__typename": "PullRequestCommit", "commit": {"committedDate": "2026-11-01T09:00:00Z", "committer": {"user": {"login": "shu"}}}}
OUR_COMMIT = {"__typename": "PullRequestCommit", "commit": {"committedDate": "2026-11-02T12:00:00Z", "committer": {"user": {"login": "shu"}}}}
OUR_FORCE_PUSH = {"__typename": "HeadRefForcePushedEvent", "createdAt": "2026-11-03T12:00:00Z", "actor": {"login": "shu"}}
MAYA_REVIEW = {"__typename": "PullRequestReview", "state": "CHANGES_REQUESTED", "submittedAt": "2026-11-02T09:00:00Z", "author": MAYA}
MAYA_COMMENT = {"__typename": "IssueComment", "createdAt": "2026-11-03T09:00:00Z", "author": MAYA}
BOT_REVIEW = {"__typename": "PullRequestReview", "state": "COMMENTED", "submittedAt": "2026-11-02T09:00:00Z", "author": CODERABBIT}
OUR_COMMENT = {"__typename": "IssueComment", "createdAt": "2026-11-02T09:00:00Z", "author": SHU}
# A PR that mentions ours, merged a week after it: each test changes what it needs.
LATER_PR = {
    "__typename": "PullRequest", "number": 50, "title": "Handle empty input in the parser too",
    "url": "https://github.com/acme/tool/pull/50", "body": "Follow-up to #42: it missed the parser.", "merged": True,
    "mergedAt": "2026-11-12T09:00:00Z", "repository": {"nameWithOwner": "acme/tool"},
}
REVERT_COMMIT = {
    "__typename": "ReferencedEvent", "createdAt": "2026-11-12T09:00:00Z", "commitRepository": {"nameWithOwner": "acme/tool"},
    "referencingCommit": {"url": "https://github.com/acme/tool/commit/abc", "messageHeadline": 'Revert "Fix the crash on empty input (#42)"', "associatedPullRequests": {"nodes": [{"merged": True}]}},
}


def mention(source: dict) -> dict:
    return {"__typename": "CrossReferencedEvent", "createdAt": "2026-11-10T09:00:00Z", "source": source}


# Review rounds.


@pytest.mark.parametrize(
    "nodes, rounds",
    [
        # Merged as first sent.
        ([FIRST_COMMIT, MERGE], 0),
        # A review, then a push of ours.
        ([FIRST_COMMIT, MAYA_REVIEW, OUR_COMMIT, MERGE], 1),
        # Two of them: a commit after the review, a force push after the comment.
        ([FIRST_COMMIT, MAYA_REVIEW, OUR_COMMIT, MAYA_COMMENT, OUR_FORCE_PUSH, MERGE], 2),
        # A review and a comment before one push: one round.
        ([FIRST_COMMIT, MAYA_REVIEW, MAYA_COMMENT, OUR_FORCE_PUSH, MERGE], 1),
        # A bot's review is no round, nor our own comment.
        ([FIRST_COMMIT, BOT_REVIEW, OUR_COMMIT, MERGE], 0),
        ([FIRST_COMMIT, OUR_COMMENT, OUR_COMMIT, MERGE], 0),
        # Pushes before anyone wrote don't count, nor a review nobody pushed after.
        ([FIRST_COMMIT, OUR_COMMIT, OUR_FORCE_PUSH, {**MAYA_COMMENT, "createdAt": "2026-11-04T09:00:00Z"}, MERGE], 0),
    ],
)
def test_review_rounds(nodes, rounds):
    assert outcomes_of(PR, nodes)["rounds"] == rounds


def test_a_maintainers_push_after_a_review_is_no_round():
    maya_commit = {"__typename": "PullRequestCommit", "commit": {"committedDate": "2026-11-02T12:00:00Z", "committer": {"user": {"login": "maya"}}}}
    # Our commit as her rebase remade it (Update branch, or a rebase and a force push): we're still its author, but
    # she or GitHub (web-flow) is its committer.
    rebased = {"__typename": "PullRequestCommit", "commit": {"committedDate": "2026-11-04T10:00:00Z", "committer": {"user": {"login": "web-flow"}}}}
    maya_force_push = {"__typename": "HeadRefForcePushedEvent", "createdAt": "2026-11-04T10:00:00Z", "actor": MAYA}

    assert outcomes_of(PR, [FIRST_COMMIT, MAYA_REVIEW, maya_commit, MERGE])["rounds"] == 0
    assert outcomes_of(PR, [FIRST_COMMIT, MAYA_REVIEW, rebased, MERGE])["rounds"] == 0
    assert outcomes_of(PR, [FIRST_COMMIT, MAYA_REVIEW, maya_force_push, {**rebased, "commit": {**rebased["commit"], "committer": {"user": {"login": "maya"}}}}, MERGE])["rounds"] == 0


def test_a_push_after_the_merge_is_no_round():
    late_push = {**OUR_FORCE_PUSH, "createdAt": "2026-11-06T09:00:00Z"}

    assert outcomes_of(PR, [FIRST_COMMIT, MAYA_REVIEW, MERGE, late_push])["rounds"] == 0


# Reverts.


def test_a_revert_pr_merged_after_ours_reverted_it():
    revert = {**LATER_PR, "title": 'Revert "Fix the crash on empty input"', "url": "https://github.com/acme/tool/pull/51"}

    outcome = outcomes_of(PR, [MERGE, mention(revert)])

    assert outcome["reverted"] == [{"url": "https://github.com/acme/tool/pull/51", "title": 'Revert "Fix the crash on empty input"', "at": "2026-11-12T09:00:00Z"}]
    assert outcome["candidates"] == []


def test_a_revert_pr_merged_before_ours_did_not():
    revert = {**LATER_PR, "title": 'Revert "Fix the crash on empty input"', "mergedAt": "2026-11-04T09:00:00Z"}

    assert outcomes_of(PR, [MERGE, mention(revert)])["reverted"] == []


def test_a_revert_pr_not_merged_or_in_another_repo_did_not():
    open_revert = {**LATER_PR, "title": "Revert the empty input fix", "merged": False, "mergedAt": None}
    fork_revert = {**LATER_PR, "title": "Revert the empty input fix", "repository": {"nameWithOwner": "someone/tool"}}

    assert outcomes_of(PR, [MERGE, mention(open_revert), mention(fork_revert)])["reverted"] == []


def test_a_revert_commit_reverted_it():
    outcome = outcomes_of(PR, [MERGE, REVERT_COMMIT])

    assert outcome["reverted"] == [{"url": "https://github.com/acme/tool/commit/abc", "title": 'Revert "Fix the crash on empty input (#42)"', "at": "2026-11-12T09:00:00Z"}]


def test_a_revert_commit_of_a_revert_pr_not_merged_did_not():
    in_open_pr = {**REVERT_COMMIT, "referencingCommit": {**REVERT_COMMIT["referencingCommit"], "associatedPullRequests": {"nodes": [{"merged": False}]}}}
    # Its revert PR closed without a merge, or a Revert branch nobody opened a PR for: GitHub lists no PR then.
    no_pr = {**REVERT_COMMIT, "referencingCommit": {**REVERT_COMMIT["referencingCommit"], "associatedPullRequests": {"nodes": []}}}
    before = {**REVERT_COMMIT, "createdAt": "2026-11-04T09:00:00Z"}
    other_commit = {**REVERT_COMMIT, "referencingCommit": {**REVERT_COMMIT["referencingCommit"], "messageHeadline": "Handle empty input in the parser (#42)"}}

    assert outcomes_of(PR, [MERGE, in_open_pr, no_pr, before, other_commit])["reverted"] == []


# Follow-up fix candidates.


def test_a_later_merged_pr_that_mentions_ours_is_a_candidate():
    outcome = outcomes_of(PR, [MERGE, mention(LATER_PR), mention(LATER_PR)])

    assert outcome["candidates"] == [{
        "url": "https://github.com/acme/tool/pull/50", "title": "Handle empty input in the parser too",
        "at": "2026-11-12T09:00:00Z", "body": "Follow-up to #42: it missed the parser.",
    }]


def test_what_is_no_candidate():
    not_merged = {**LATER_PR, "merged": False, "mergedAt": None}
    merged_before = {**LATER_PR, "mergedAt": "2026-11-04T09:00:00Z"}
    other_repo = {**LATER_PR, "repository": {"nameWithOwner": "acme/website"}}
    issue = {"__typename": "Issue"}

    assert outcomes_of(PR, [MERGE, mention(not_merged), mention(merged_before), mention(other_repo), mention(issue)])["candidates"] == []


# Reading and judging.


@pytest.fixture
def outcomes(tmp_path, monkeypatch):
    """PROutcomes with its file in pytest's temporary folder. GitHub answers with timelines[number] (read: the PRs read,
    in order; types: what each read asked for), Claude with fixes (by the later PR's URL) or fails; asked keeps every
    prompt."""
    monkeypatch.setattr(pr_outcomes, "DATA_DIR", tmp_path)
    fake = {"timelines": {}, "read": [], "types": [], "fixes": {}, "judge_fails": False, "asked": []}

    def get_pr_timeline(owner, name, number, types):
        fake["read"].append(number)
        fake["types"].append(types)
        return {"body": "Fixes #41.", "nodes": fake["timelines"][number]}

    async def judge(prompt, schema, effort, what):
        fake["asked"].append(prompt)
        if fake["judge_fails"]:
            raise RuntimeError("Claude is down")
        answers = []
        urls = [line for line in prompt.splitlines() if line.startswith("https://github.com/acme/tool/pull/5")]
        for number, url in enumerate(urls, start=1):
            answers.append({"id": number, "fixes_ours": fake["fixes"].get(url, False)})
        return {"answers": answers}

    monkeypatch.setattr(pr_outcomes, "get_pr_timeline", get_pr_timeline)
    monkeypatch.setattr(pr_outcomes, "judge", judge)
    store = PROutcomes()
    store.fake = fake
    return store


def test_new_candidates_of_a_round_are_judged_at_once(outcomes):
    other = {**PR, "id": "acme/tool#43", "number": 43, "url": "https://github.com/acme/tool/pull/43"}
    extends = {**LATER_PR, "number": 52, "url": "https://github.com/acme/tool/pull/52", "title": "Add a --strict flag"}
    outcomes.fake["timelines"] = {42: [FIRST_COMMIT, MAYA_REVIEW, OUR_COMMIT, MERGE, mention(LATER_PR)], 43: [MERGE, mention(extends)]}
    outcomes.fake["fixes"] = {"https://github.com/acme/tool/pull/50": True}

    assert asyncio.run(outcomes.update([PR, other])) == 2

    assert len(outcomes.fake["asked"]) == 1
    record = outcomes.data["acme/tool#42"]
    assert record["rounds"] == 1
    assert record["follow_ups"] == [{"url": "https://github.com/acme/tool/pull/50", "title": "Handle empty input in the parser too", "at": "2026-11-12T09:00:00Z"}]
    assert record["judged"] == {"https://github.com/acme/tool/pull/50": True}
    assert record["read_at"] is not None
    assert outcomes.data["acme/tool#43"]["follow_ups"] == []
    assert outcomes.data["acme/tool#43"]["judged"] == {"https://github.com/acme/tool/pull/52": False}
    # Kept on disk.
    assert PROutcomes().data == outcomes.data


def test_a_later_read_asks_only_for_mentions_and_never_judges_twice(outcomes):
    outcomes.fake["timelines"] = {42: [FIRST_COMMIT, MAYA_REVIEW, OUR_COMMIT, MERGE, mention(LATER_PR)]}
    outcomes.fake["fixes"] = {"https://github.com/acme/tool/pull/50": True}
    asyncio.run(outcomes.update([PR]))
    outcomes.data["acme/tool#42"]["read_at"] = "2026-11-10T09:00:00+00:00"
    # The later read has no reviews in it: the rounds stay.
    outcomes.fake["timelines"] = {42: [MERGE, mention(LATER_PR)]}

    asyncio.run(outcomes.update([PR]))

    assert outcomes.fake["types"] == [pr_outcomes.ALL_TYPES, pr_outcomes.MENTION_TYPES]
    assert len(outcomes.fake["asked"]) == 1
    assert outcomes.data["acme/tool#42"]["rounds"] == 1
    assert len(outcomes.data["acme/tool#42"]["follow_ups"]) == 1


def test_a_failed_judgment_keeps_the_rest_and_reads_it_again(outcomes):
    outcomes.fake["timelines"] = {42: [FIRST_COMMIT, MAYA_REVIEW, OUR_COMMIT, MERGE, mention(LATER_PR)]}
    outcomes.fake["judge_fails"] = True

    asyncio.run(outcomes.update([PR]))

    record = outcomes.data["acme/tool#42"]
    assert record["rounds"] == 1
    assert record["judged"] == {}
    assert record["read_at"] is None
    # Not before RETRY_SECONDS.
    assert asyncio.run(outcomes.update([PR])) == 0
    outcomes.failed_at = {}
    assert asyncio.run(outcomes.update([PR])) == 1


def test_which_prs_are_read(outcomes):
    now = datetime.now(UTC)
    read_today = {**PR, "id": "acme/tool#1", "number": 1}
    read_days_ago = {**PR, "id": "acme/tool#2", "number": 2}
    never_read = {**PR, "id": "acme/tool#3", "number": 3}
    # Its last read was made 90 days after its merge: never read again.
    done = {**PR, "id": "acme/tool#4", "number": 4, "closed_at": (now - timedelta(days=200)).isoformat()}
    still_open = {**PR, "id": "acme/tool#5", "number": 5, "state": "open", "closed_at": None}
    commented = {**PR, "id": "acme/tool#6", "number": 6, "relation": "commented"}
    read = {"rounds": 0, "reverted": [], "follow_ups": [], "judged": {}}
    outcomes.data = {
        "acme/tool#1": {**read, "read_at": (now - timedelta(hours=8)).isoformat()},
        "acme/tool#2": {**read, "read_at": (now - timedelta(days=3)).isoformat()},
        "acme/tool#4": {**read, "read_at": (now - timedelta(days=100)).isoformat()},
    }
    outcomes.fake["timelines"] = {number: [MERGE] for number in range(1, 7)}

    asyncio.run(outcomes.update([read_today, read_days_ago, never_read, done, still_open, commented]))

    # The one never read first, then the one read longest ago.
    assert outcomes.fake["read"] == [3, 2]


# The Insights table.


def test_insights_numbers(outcomes):
    prs = [
        {**PR, "id": "acme/tool#1", "opened_at": "2026-11-01T00:00:00Z", "closed_at": "2026-11-01T10:00:00Z"},
        {**PR, "id": "acme/tool#2", "opened_at": "2026-11-01T00:00:00Z", "closed_at": "2026-11-01T20:00:00Z"},
        {**PR, "id": "acme/tool#3", "opened_at": "2026-11-01T00:00:00Z", "closed_at": "2026-11-03T12:00:00Z"},
        {**PR, "id": "acme/tool#4", "state": "open", "closed_at": None},
        {**PR, "id": "acme/tool#5", "state": "closed"},
        {**PR, "id": "zeta/app#1", "repo": "zeta/app", "opened_at": "2026-11-01T00:00:00Z", "closed_at": "2026-11-01T05:00:00Z"},
        {**PR, "id": "beta/lib#1", "repo": "beta/lib", "state": "open", "closed_at": None},
        # Only commented on: not ours.
        {**PR, "id": "other/repo#1", "repo": "other/repo", "relation": "commented"},
    ]
    outcomes.data = {
        "acme/tool#1": {"rounds": 0, "reverted": [{"url": "u", "title": "Revert", "at": "t"}], "follow_ups": []},
        "acme/tool#2": {"rounds": 2, "reverted": [], "follow_ups": [{"url": "u", "title": "Fix", "at": "t"}]},
        "acme/tool#3": {"rounds": None, "reverted": [], "follow_ups": []},
        "zeta/app#1": {"rounds": 1, "reverted": [], "follow_ups": []},
    }

    insights = outcomes.insights(prs)

    assert insights["total"] == {
        "repo": None, "merged": 4, "open": 2, "closed": 1, "median_hours_to_merge": 15.0, "median_rounds": 1,
        "reverted": 1, "follow_ups": 1, "revert_rate": 0.25,
    }
    assert [row["repo"] for row in insights["rows"]] == ["acme/tool", "zeta/app", "beta/lib"]
    acme = insights["rows"][0]
    assert acme["merged"] == 3
    assert acme["open"] == 1
    assert acme["closed"] == 1
    assert acme["median_hours_to_merge"] == 20.0
    assert acme["median_rounds"] == 1
    assert acme["reverted"] == 1
    assert acme["follow_ups"] == 1
    assert acme["revert_rate"] == pytest.approx(1 / 3)
    # Nothing merged: no medians, no rate.
    beta = insights["rows"][2]
    assert beta["merged"] == 0
    assert beta["median_hours_to_merge"] is None
    assert beta["median_rounds"] is None
    assert beta["revert_rate"] is None
