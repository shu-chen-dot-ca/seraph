"""Our PRs that nobody else answered for a long time (github_searcher/pr_tracking.py stale_prs), which the Automation
closes (backend/automation_api.py stale_days, 28 days): only an open PR of ours made from a draft where nobody but us
and bots said anything for that long. Never an approved one, one an agent is working on, one you opened by hand, or
one for an issue our agents opened. Until 11-29 an agent made such a PR again fresh instead, which closed the old one
too and lowered the merge rate.

The PRs and jobs are hand-made in the shape pr_tracking.py's summary() and jobs.py give, and "now" is fixed at NOW."""

from datetime import UTC, datetime, timedelta

import pytest

from github_searcher.pr_tracking import stale_prs

NOW = datetime(2026, 11, 29, 12, 0, tzinfo=UTC)
DAYS = 28
# The job whose draft sent the PR, long done.
FIX_JOB = {"id": "job_1", "kind": "fix_issue", "status": "done", "issue": "acme/tool#41", "thread": None}


def stamp(days_ago: float) -> str:
    return (NOW - timedelta(days=days_ago)).strftime("%Y-%m-%dT%H:%M:%SZ")


def make_pr(days_ago: float, **changes) -> dict:
    """Our PR acme/tool#42, opened days_ago from the draft of FIX_JOB to fix acme/tool#41: open, no review, nobody else
    wrote there. changes replaces any of it."""
    pr = {
        "id": "acme/tool#42",
        "repo": "acme/tool",
        "number": 42,
        "relation": "author",
        "state": "open",
        "review": "none",
        "opened_at": stamp(days_ago),
        "last_activity": None,
        "issues": [{"number": 41}],
        "draft_id": "draft_1",
        "job": "job_1",
        "agent": "agent_1",
    }
    pr.update(changes)
    return pr


def test_a_pr_nobody_else_answered_in_29_days_is_closed():
    pr = make_pr(29)
    assert stale_prs([pr], [FIX_JOB], [], NOW, DAYS) == [pr]


def test_a_pr_nobody_else_answered_in_27_days_stays():
    assert stale_prs([make_pr(27)], [FIX_JOB], [], NOW, DAYS) == []


def test_a_maintainers_comment_counts_from_when_it_was_made():
    recent = make_pr(60, last_activity={"login": "maya", "at": stamp(5), "what": "comment"})
    assert stale_prs([recent], [FIX_JOB], [], NOW, DAYS) == []
    old = make_pr(60, last_activity={"login": "maya", "at": stamp(30), "what": "review"})
    assert stale_prs([old], [FIX_JOB], [], NOW, DAYS) == [old]


def test_an_approved_pr_waits_for_its_merge():
    assert stale_prs([make_pr(40, review="approved")], [FIX_JOB], [], NOW, DAYS) == []


@pytest.mark.parametrize("job", [
    # A follow-up on the PR itself.
    {"id": "job_2", "kind": "follow_up", "status": "working", "issue": None, "thread": "acme/tool#42"},
    # A follow-up on the issue it fixes.
    {"id": "job_2", "kind": "follow_up", "status": "queued", "issue": None, "thread": "acme/tool#41"},
    # Its own job, still going.
    {"id": "job_1", "kind": "fix_issue", "status": "waiting_on_user", "issue": "acme/tool#41", "thread": None},
])
def test_a_pr_with_an_open_job_on_it_stays(job):
    jobs = [job]
    if job["id"] != "job_1":
        jobs.append(FIX_JOB)
    assert stale_prs([make_pr(40)], jobs, [], NOW, DAYS) == []


def test_a_finished_job_on_it_does_not_hold_it():
    done = {"id": "job_2", "kind": "follow_up", "status": "done", "issue": None, "thread": "acme/tool#42"}
    pr = make_pr(40)
    assert stale_prs([pr], [FIX_JOB, done], [], NOW, DAYS) == [pr]


def test_a_pr_you_opened_by_hand_stays():
    assert stale_prs([make_pr(40, draft_id=None, job=None, agent=None)], [], [], NOW, DAYS) == []


def test_a_pr_for_an_issue_our_agents_opened_stays():
    # The issue it says it fixes.
    assert stale_prs([make_pr(40)], [FIX_JOB], ["acme/tool#41"], NOW, DAYS) == []
    # Its job's issue, when the PR names none.
    assert stale_prs([make_pr(40, issues=[])], [FIX_JOB], ["acme/tool#41"], NOW, DAYS) == []


@pytest.mark.parametrize("state", ["merged", "closed"])
def test_a_merged_or_closed_pr_is_not_closed_again(state):
    assert stale_prs([make_pr(40, state=state)], [FIX_JOB], [], NOW, DAYS) == []


def test_a_pr_we_only_commented_on_stays():
    assert stale_prs([make_pr(40, relation="commented")], [FIX_JOB], [], NOW, DAYS) == []
