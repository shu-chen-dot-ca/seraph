"""A reviewer agent's tools (github_searcher/agent/review_tools.py): what review_read shows of a PR draft.

A big draft comes in parts, its text first (vimeo/psalm#15023's 78,000 characters were more than one tool answer may
be), and the user's own words on the draft's PR or job come with it (openclaw/openclaw#205130 was sent back for doing what
the user asked in chat). Read before the VM, it says to read it again there, where the diff goes in a file
(vimeo/psalm#15023). The Inbox and the jobs are kept in pytest's temporary folder, never in DATA_DIR; no VM is held,
so nothing runs in one."""

import asyncio
import json
from types import SimpleNamespace

import pytest

from github_searcher import inbox as inbox_module
from github_searcher import jobs as jobs_module
from github_searcher.agent.review_tools import REVIEW_PART_CHARS, ReviewTools
from github_searcher.inbox import Inbox
from github_searcher.jobs import Jobs

PR = "owner/proj#40"


@pytest.fixture
def agents(tmp_path, monkeypatch):
    """The Inbox and the jobs in a temporary folder, the author agent-1 (with its chat) and the reviewer agent-2, no
    AI policy known, and no VM held."""
    monkeypatch.setattr(jobs_module, "DATA_DIR", tmp_path)
    monkeypatch.setattr(jobs_module, "EVIDENCE_DIR", tmp_path / "evidence")
    monkeypatch.setattr(inbox_module, "DATA_DIR", tmp_path)
    monkeypatch.setattr(inbox_module, "ACTIONS_FILE", tmp_path / "actions.json")
    author = SimpleNamespace(name="agent-1", history=[])
    return SimpleNamespace(
        jobs=Jobs(),
        inbox=Inbox(),
        agents={"agent_1": author},
        repo_signals=SimpleNamespace(get=lambda repo: None),
    )


@pytest.fixture
def reviewer(agents):
    return ReviewTools(agents, {"id": "agent_2", "role": "reviewer", "target_vm": None})


def draft_for_review(agents, diff, instructions=""):
    """A new version of the user's PR #40 by agent-1, from its follow_up job, waiting for agent-2's review."""
    job = agents.jobs.create("follow_up", "Follow up on owner/proj#40", "agent_1", "user", thread=PR, instructions=instructions, agent_name="agent-1")
    draft = agents.inbox.create("pr", "agent_1", "fix: recover replies", "Now the XML form too.", job=job["id"], repo="owner/proj", target=PR, update_of=PR, diff=diff)
    agents.inbox.set_review(draft["id"], {"state": "waiting", "agent": "agent_2", "job": None, "notes": "", "at": "2026-11-27T02:00:00+00:00"})
    return draft["id"], job["id"]


def test_psalm_15023_a_big_draft_comes_in_parts_its_text_first(agents, reviewer):
    diff = "".join(f"diff --git a/src/file{number}.php b/src/file{number}.php\n+" + "x" * 3000 + "\n" for number in range(30))
    draft_id, _ = draft_for_review(agents, diff)

    first = asyncio.run(reviewer.review_read({"draft_id": draft_id}))
    text = first["content"][0]["text"]
    report = json.loads(text.split("\n\nThe diff:\n")[0])

    assert len(text) < REVIEW_PART_CHARS + 200
    assert report["body"] == "Now the XML form too."
    assert "it comes in 3 parts, read on with review_read and part 2" in text

    rest = ""
    for part in [2, 3]:
        answer = asyncio.run(reviewer.review_read({"draft_id": draft_id, "part": part}))
        assert len(answer["content"][0]["text"]) < REVIEW_PART_CHARS + 200
        rest += answer["content"][0]["text"].split("\n", 1)[1].split("\n\n[The diff goes on")[0]
    assert text.split("\n\nThe diff:\n")[1].split("\n\n[The diff goes on")[0] + rest == diff

    assert asyncio.run(reviewer.review_read({"draft_id": draft_id, "part": 4}))["is_error"] is True


def test_openclaw_205130_the_reviewer_sees_what_the_user_asked_in_chat(agents, reviewer):
    # The user asked agent-1 in chat for the inline XML form as a new version of the PR; its reviewer, who never saw that,
    # sent the draft back: "Nobody on the PR asked for it".
    asked = "Fix the XML form too, as a new version of owner/proj#40, then ask for one re-review."
    agents.agents["agent_1"].history = [
        {"type": "user", "text": "How is it going with the other repo?", "time": "2026-11-26T15:00:00+00:00"},
        {"type": "user", "text": asked, "time": "2026-11-26T15:21:25+00:00"},
        {"type": "system", "text": "New job on owner/proj#40", "time": "2026-11-27T01:19:38+00:00"},
    ]
    draft_id, job_id = draft_for_review(agents, "diff --git a/a.py b/a.py\n+fixed\n", instructions="Keep the PR's title.")

    answer = asyncio.run(reviewer.review_read({"draft_id": draft_id}))
    report = json.loads(answer["content"][0]["text"].split("\n\nThe diff:\n")[0])

    assert [each["text"] for each in report["user_asked"]] == ["Keep the PR's title.", asked]


def test_psalm_15023_a_draft_read_before_the_vm_says_to_read_it_again_there(agents, reviewer):
    # Its reviewer read the draft before it held a desktop, as it should, and never again: the diff file it would check the
    # author's folder with was never put in place.
    draft_id, _ = draft_for_review(agents, "diff --git a/a.py b/a.py\n+fixed\n")

    text = asyncio.run(reviewer.review_read({"draft_id": draft_id}))["content"][0]["text"]

    assert text.endswith(f"Once you hold a desktop, review_read again: the whole diff goes in ~/review-{draft_id}.diff there.")
