"""Your PRs and issues on GitHub, how each one stands, and which agent follows each one, for the GitHub tab
(frontend/src/GitHub.tsx).

Which ones: every PR the Inbox's Approve sent (a draft's "sent", github_account.py), and, with your GitHub account
connected, four searches on other people's projects: every PR you opened (author:<you>, up to GitHub's 1000, a page of
100 at a time), and the 50 most recently updated of the PRs you only commented on (commenter:<you> -author:<you>), the
issues you opened and the issues you only commented on. So the ones you sent by hand are there too, and none of yours
drops out of the Dashboard's counts (only the 50 newest were read before 11-21: older ones sent by hand went, and
Merged said 115 of 121). Read with the search tokens (token_balancer.py), never your own.

It keeps, in DATA_DIR/pr_tracking.json, by "owner/name#number", each PR in "prs":

    {"id", "repo", "number", "title", "url", "author",
     "state": "open" | "merged" | "closed", "draft": bool (GitHub's draft PR),
     "opened_at", "updated_at", "closed_at": str | None, "merged_by": str | None,
     "closed_by": who closed it (login) | None (open, merged, or read before 11-24): the author closing their own PR
     (a duplicate, Close all) is no rejection (RepositoryCards.tsx, backend/issues_api.py),
     "labels": [name, ...],
     "checks": "waiting" | "running" | "passed" | "failed" | "none",
     "waiting_runs": int, "failed_checks": [name, ...], "head_at": when its newest commit was made | None,
     "review": "approved" | "changes_requested" | "commented" | "none",
     "reviewers": [{"login", "state", "at", "role"}, ...] (each reviewer's latest review),
     "comments": int, "last_comment": {"login", "role", "at", "text"} | None,
     "issues": [{"number", "title", "url", "state": "open" | "closed", "reason", "assignees"}, ...] (the issues it
     closes, then the ones it says it is related to that the app follows),
     "relation": "author" | "commented",
     "head": {"repo": "you/name", "branch", "sha"} | None, "base": the branch it goes into,
     "mergeable": "yes" | "conflicts" | "unknown",
     "additions": int, "deletions": int, "changed_files": int (the lines it adds and removes, the files it changes),
     "last_activity": {"login", "at", "what": "comment" | "review"} | None, "your_last_at": str | None,
     "bot_activity": {"login", "at", "what"} | None,
     "signals": {"state", "draft", "title", "head", "checks", "mergeable", "labels", "bot_at"},
     "draft_id": "draft_..." | None, "job": "job_..." | None,
     "agent": "<agent id>" | None, "agent_mode": "drafts" | "off",
     "action": {"needs", "reasons", "detail", "status", "state"} | None (your open PR only, update_actions),
     "checked_at", "error": str | None}

and each issue in "issues":

    {"id", "repo", "number", "title", "url", "author", "state": "open" | "closed",
     "reason": "completed" | "not_planned" | "duplicate" | None (closed only),
     "opened_at", "updated_at", "closed_at", "labels", "assignees": [login, ...],
     "comments", "last_comment", "relation", "last_activity", "your_last_at", "agent", "agent_mode",
     "checked_at", "error"}

checks is the newest commit's checks: waiting when any of the project's GitHub Actions runs on it waits for a
maintainer to approve it (GitHub does that for a first-time contributor: nothing runs until someone clicks
Approve, and the checks list shows nothing), else running, passed or failed, or none when the project has no
checks. review weighs each reviewer's latest review: approved (and nobody asks for changes), changes_requested,
commented, or none. issues are the issues the PR says it fixes. role is GitHub's word for the person (MEMBER,
COLLABORATOR, OWNER, CONTRIBUTOR, NONE, or BOT). relation: author (you opened it) or commented (you only commented).
head is the PR's branch and newest commit, None once the branch is deleted. mergeable says whether it conflicts with
base (unknown while GitHub works it out, e.g. right after a push). last_activity is the newest comment or review there
by someone other than you, your_last_at your newest; bots never count there (GitHub's Bot accounts, or logins ending in
[bot]): bot_activity is a bot's newest instead. A PR's last_activity never goes back to an older one: a read sees only
its newest 10 comments, and one that fell out of them still counts. signals is what its agent hears a change of. draft_id and job link a
PR the app sent to its draft.

Agents: each PR or issue has two modes. drafts: its agent drafts a reply or a fix when someone else writes there or
(your PR) its checks fail, and you approve each in the Inbox; off: no drafts. Nothing goes to GitHub without your
approval. "agent_settings" keeps, by id, {"mode": "drafts" | "off" | None, "agent", "answered_at", "failed_sha",
"told"}: mode and agent are what you picked (set_agent, the thread pop-up's Agent setting; None: you never did; the
app picks one for a PR of yours that has none, backend/github_api.py), answered_at the last activity an agent was
already given, failed_sha the newest commit whose failed checks it was given, and told the signals it was last told
of (the first read's, or the ones when its agent was picked: it hears what changes after). agent and agent_mode on
each record are what holds: your pick, else drafts with the agent of the first draft that went there (a PR Approve
sent, or a comment the app posted on it), else off.

action is what your open PR needs from us now (update_actions, called by backend/github_api.py every few seconds):
needs (the Issues board's Needs action) when reasons isn't empty. Rules give some: Merge conflicts (only when GitHub
says CONFLICTING), CLA not signed (a failed check about a Contributor License Agreement), Not sent (a draft for it you
approved without sending), Changes requested (a reviewer's, newer than our newest commit and comment). Until Claude
reads what happened since our newest step, it gives New comment, New review, Bot review or Checks failing (failures on
a commit or of checks it didn't see), also New comment for a comment on an issue it fixes that the app follows, unless
that issue's own agent was given it (it is the issue's follow-up, not the PR's). Claude's
judgment (set_judgment, from judge_prs in backend/github_api.py) adds its own reasons and detail (what to do) when it
says action is needed: Draft only from there (a GitHub draft the project waits for us to make ready; not one its gate or
a maintainer holds), and never Merge conflicts unless GitHub says so. "judgments" keeps it by PR id: {"key", "needs",
"reasons", "detail", "judged_at", "head", "failed_checks", "version"}, where key (judgment_key) is what it was made on,
so it is made again once that changes. Every need is the agents' to settle (a CLA too: its agent finds out whether it
really blocks the merge, and asks you on the Dashboard's Blockers page before it signs one). status is how it waits otherwise, as GitHub says it: Ready to merge (approved,
checks passed, no conflicts), Awaiting CI (checks running or waiting for a maintainer's OK), else Awaiting approval.
state is the PR as others left it: its newest commit, checks, failed checks, a conflict (GitHub's word), the draft
state, labels, the newest comment or review by someone else (a bot's too) and the newest comment on an issue it fixes.
agent_settings also keeps "action_base", "action_key", "action_state", "action_tries", "action_repeats" and
"action_version" (mark_action_given): what its agent was last given of that, the state then, how many times on the same
newest commit, how many times again with that state unchanged, and the JUDGMENT_VERSION it was given under. Once that
job ended with the state unchanged, the agent has decided: it did what we can, or found nothing for us to do, and the PR
waits for others (Waiting approval) until the state changes. Unless Claude's judgment, made after that job ended (it
reads what the job said and did), still finds something we can do: that goes to the agent again, up to ACTION_REPEATS
times, but never when the agent ended its newest job on the PR as cancelled (it can't be done). So Needs action only has PRs an agent is on, or is about to be given.

needs_reply() lists the open threads in drafts mode with an agent where someone else wrote after you and after
answered_at, or (your PR) the checks failed on a newest commit no agent was given yet, or anything else changed on
your PR since told: merged, closed or reopened, made a draft or ready for review, a new title, a new commit nobody
drafted here (you or a maintainer pushed), its checks passed or wait for a maintainer, it conflicts with its base
branch now (or no longer), labels added or removed, a bot wrote. backend/github_api.py gives each to its agent as a
follow_up job, then calls mark_answered(). A closed or merged thread only has its end to hear about, once, and
someone else writing there after it (not a bot, a label or a title): agents.follow_up gives those to the closed PRs
agent, not the thread's own.

refresh() reads them all again, one GraphQL query each (and one Actions call per PR); a merged or closed one whose
updated_at in the search didn't change isn't read again. The backend calls it every few minutes, soon after something
was sent or you commented, and on Check now (backend/github_api.py). One that fails to read keeps its last status,
with the error. error at the top is why a search failed. version goes up on every change.

stale_prs() picks the PRs of ours that nobody else answered for some days, which the Automation closes
(backend/automation_api.py).
"""

import copy
import json
import os
import re
import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path


from github_searcher.search import get_action_runs, get_issue_status, get_pr_status, search_issues

PROJECT_ROOT = Path(__file__).resolve().parent.parent

DATA_DIR = PROJECT_ROOT / os.environ.get("DATA_DIR", str(Path.home() / "seraph" / "data"))
# How much of the latest comment is kept.
COMMENT_CHARS = 300
ROLLUP = {"SUCCESS": "passed", "FAILURE": "failed", "ERROR": "failed", "PENDING": "running", "EXPECTED": "running"}
AGENT_MODES = ["drafts", "off"]
# A check that a Contributor License Agreement is signed: only the user can sign one.
CLA = re.compile(r"\bcla\b|cla[-_]|license/cla|contributor license", re.IGNORECASE)
# The labels of what a PR of yours needs from us (update_actions), in the order they show.
# Judgments made by older rules are dropped when the file is read (1 told Claude about conflicts the wrong way round, 2
# didn't keep the commit and failed checks it saw, 3 left part of it to you and counted a review bot's nitpicks, 4 to 6 let a
# rating bot's asks go when it found no bug: openclaw's ClawSweeper rated ours below what maintainers look at and
# nothing acted on it), and so is what their agent was given under them: it is given again under these.
JUDGMENT_VERSION = 7
# How many more times a PR nobody else touched goes to its agent when a judgment made after its last job still finds
# something we can do (action_of).
ACTION_REPEATS = 2
ACTION_LABELS = ["Merge conflicts", "CLA not signed", "Not sent", "Changes requested", "Checks failing", "Reply needed", "Draft",
                 "Rebase needed", "Description out of date", "New comment", "New review", "Bot review", "Other"]


class PRTracking:
    def __init__(self, inbox, github_account):
        self.inbox = inbox
        self.github_account = github_account
        self.path = DATA_DIR / "pr_tracking.json"
        self.lock = threading.Lock()
        # One refresh at a time: Check now and the background one.
        self.refresh_lock = threading.Lock()
        self.refreshing = False
        # Something changed on GitHub here (you commented): backend/github_api.py reads them all again soon.
        self.wanted = False
        self.version = 0
        self.data = {"prs": {}, "issues": {}, "agent_settings": {}, "judgments": {}, "checked_at": None, "error": None}
        if self.path.exists():
            self.data = json.loads(self.path.read_text())
        # Files from before issues, agent settings and judgments.
        self.data.setdefault("issues", {})
        self.data.setdefault("agent_settings", {})
        self.data.setdefault("judgments", {})
        self.data["judgments"] = {pr_id: each for pr_id, each in self.data["judgments"].items() if each.get("version") == JUDGMENT_VERSION}
        for setting in self.data["agent_settings"].values():
            if setting.get("action_state") is not None and setting.get("action_version") != JUDGMENT_VERSION:
                setting["action_state"] = None
        # PRs read before these were kept have them from their next read on.
        for pr in self.data["prs"].values():
            pr.setdefault("relation", "author")
            pr.setdefault("head", None)
            pr.setdefault("last_activity", None)
            pr.setdefault("your_last_at", None)
            pr.setdefault("agent_mode", "drafts" if pr["agent"] is not None else "off")
            pr.setdefault("base", None)
            pr.setdefault("mergeable", "unknown")
            pr.setdefault("bot_activity", None)
            pr.setdefault("signals", None)
            pr.setdefault("failed_checks", [])
            pr.setdefault("head_at", None)
            pr.setdefault("action", None)

    def save(self) -> None:
        """Write to disk. Called with the lock held, after every change."""
        self.version += 1
        self.path.parent.mkdir(parents=True, exist_ok=True)
        # Write, then rename: a crash never leaves half a file.
        temporary = self.path.with_name(self.path.name + ".tmp")
        temporary.write_text(json.dumps(self.data))
        temporary.replace(self.path)

    def summary(self) -> dict:
        """For the live feed: every PR and every issue, the newest change first."""
        with self.lock:
            items = sorted(self.data["prs"].values(), key=lambda pr: pr["updated_at"], reverse=True)
            issues = sorted(self.data["issues"].values(), key=lambda issue: issue["updated_at"], reverse=True)
            return {
                "items": copy.deepcopy(items),
                "issues": copy.deepcopy(issues),
                "checked_at": self.data["checked_at"],
                "error": self.data["error"],
                "refreshing": self.refreshing,
            }

    def set_agent(self, thread_id: str, mode: str, agent_id: str | None) -> dict:
        """Your pick for one PR or issue: "drafts" with agent_id, or "off" (no agent then). Returns {"mode", "agent"}."""
        if mode not in AGENT_MODES:
            raise ValueError(f"Unknown mode {mode!r}, use drafts or off")
        agent = agent_id
        if mode == "off":
            agent = None
        with self.lock:
            empty = {"mode": None, "agent": None, "answered_at": None, "failed_sha": None, "told": None}
            setting = self.data["agent_settings"].setdefault(thread_id, empty)
            setting["mode"] = mode
            setting["agent"] = agent
            if thread_id in self.data["prs"]:
                self.data["prs"][thread_id]["agent"] = agent
                self.data["prs"][thread_id]["agent_mode"] = mode
                # Its agent hears what changes from now on, and about a conflict it has already.
                setting["told"] = copy.deepcopy(self.data["prs"][thread_id].get("signals"))
                if setting["told"] is not None:
                    setting["told"]["mergeable"] = "unknown"
            if thread_id in self.data["issues"]:
                self.data["issues"][thread_id]["agent"] = agent
                self.data["issues"][thread_id]["agent_mode"] = mode
            self.save()
        return {"mode": mode, "agent": agent}

    def needs_reply(self) -> list[dict]:
        """The open threads whose agent should follow up now: drafts mode with an agent, and someone else wrote after
        you and after what an agent was given already, or (your PR) its checks failed on a newest commit no agent was
        given yet, or anything else changed on your PR since its agent was last told (the module docstring). Each:
        {"id", "kind": "pr" | "issue", "relation": "author" | "commented", "state", "title", "url", "agent", "reason",
        "at": activity time | None, "failed_sha": sha | None, "head": {"repo", "branch", "sha"} | None, "base",
        "signals": what to keep as told | None}."""
        threads = []
        with self.lock:
            for pr in self.data["prs"].values():
                threads.append(("pr", copy.deepcopy(pr)))
            for issue in self.data["issues"].values():
                threads.append(("issue", copy.deepcopy(issue)))
            settings = copy.deepcopy(self.data["agent_settings"])

        # What the app itself sent to each PR: a commit of its own there, or a title its agent changed, is no news to it.
        sent_commits = []
        sent_titles = {}
        for draft in self.inbox.list():
            sent = draft["sent"]
            if sent is None:
                continue
            if sent["kind"] == "pr":
                sent_commits.append(sent["commit"])
            if sent["kind"] == "edit":
                sent_titles.setdefault(f"{sent['repo']}#{sent['number']}", []).append(sent["title"])

        entries = []
        for kind, record in threads:
            if record["agent_mode"] != "drafts" or record["agent"] is None:
                continue
            setting = settings.get(record["id"], {})
            told = setting.get("told")
            signals = record.get("signals")
            # Your PR's other changes since its agent was last told.
            changes = []
            if kind == "pr" and record["relation"] == "author" and told is not None and signals is not None:
                if signals["state"] != told["state"] and signals["state"] == "merged":
                    changes.append(f"it was merged by @{record['merged_by']}")
                if signals["state"] != told["state"] and signals["state"] == "closed":
                    changes.append("it was closed without being merged")
                if signals["state"] != told["state"] and signals["state"] == "open":
                    changes.append("it was reopened")
                if signals["draft"] != told["draft"] and signals["draft"]:
                    changes.append("it was turned into a draft")
                if signals["draft"] != told["draft"] and not signals["draft"]:
                    changes.append("it was marked ready for review")
                if signals["title"] != told["title"] and signals["title"] not in sent_titles.get(record["id"], []):
                    changes.append(f"its title was changed to \"{signals['title']}\"")
                if signals["head"] != told["head"] and signals["head"] is not None and signals["head"] not in sent_commits:
                    changes.append(f"its branch has a new commit, {signals['head'][:10]}, that no draft here made (the user or a maintainer pushed it)")
                # The checks of a new newest commit are news too, even when the last ones had passed as well.
                checks_changed = signals["checks"] != told["checks"] or signals["head"] != told["head"]
                if checks_changed and signals["checks"] == "passed":
                    changes.append("its checks passed")
                if checks_changed and signals["checks"] == "waiting":
                    changes.append("its checks wait for a maintainer to approve them")
                if signals["mergeable"] == "conflicts" and told["mergeable"] != "conflicts":
                    changes.append(f"it conflicts with {record['base']} now")
                if signals["mergeable"] == "yes" and told["mergeable"] == "conflicts":
                    changes.append(f"it no longer conflicts with {record['base']}")
                added = [label for label in signals["labels"] if label not in told["labels"]]
                removed = [label for label in told["labels"] if label not in signals["labels"]]
                if added:
                    changes.append("it got the label " + ", ".join(added))
                if removed:
                    changes.append("it lost the label " + ", ".join(removed))
                if signals["bot_at"] != told["bot_at"] and record["bot_activity"] is not None:
                    changes.append(f"@{record['bot_activity']['login']} {record['bot_activity']['what']}")
            # A closed or merged thread only has its end to hear about, once, and someone else writing there (below), not a
            # bot, a label or a title. agents.follow_up gives them to the closed PRs agent.
            if record["state"] != "open":
                changes = [change for change in changes if change.startswith("it was merged") or change.startswith("it was closed")]
            answered_at = setting.get("answered_at")
            activity = record["last_activity"]
            reasons = []

            # Someone else wrote last, and no agent was given it yet.
            at = None
            if activity is not None and (record["your_last_at"] is None or activity["at"] > record["your_last_at"]):
                at = activity["at"]
            if at is not None and answered_at is not None and at <= answered_at:
                at = None
            if at is not None and activity["what"] == "comment":
                reasons.append(f"@{activity['login']} commented")
            if at is not None and activity["what"] == "review":
                # That reviewer's latest review is this one.
                states = {reviewer["login"]: reviewer["state"] for reviewer in record.get("reviewers", [])}
                what = f"@{activity['login']} reviewed it"
                if states.get(activity["login"]) == "changes_requested":
                    what += " (changes requested)"
                if states.get(activity["login"]) == "approved":
                    what += " (approved)"
                reasons.append(what)

            # Your PR's checks failed on its newest commit, and no agent was given that commit yet.
            failed_sha = None
            if kind == "pr" and record["relation"] == "author" and record["state"] == "open" and record["checks"] == "failed" and record["head"] is not None:
                failed_sha = record["head"]["sha"]
            if failed_sha is not None and failed_sha == setting.get("failed_sha"):
                failed_sha = None
            if failed_sha is not None:
                reasons.append("its checks failed")

            reasons.extend(changes)
            if not reasons:
                continue
            entries.append({
                "id": record["id"],
                "kind": kind,
                "relation": record["relation"],
                "state": record["state"],
                "title": record["title"],
                "url": record["url"],
                "agent": record["agent"],
                "reason": " and ".join(reasons),
                "at": at,
                "failed_sha": failed_sha,
                "head": record.get("head"),
                "base": record.get("base"),
                "signals": signals,
            })
        return entries

    def mark_answered(self, thread_id: str, at: str | None, failed_sha: str | None, signals: dict | None = None) -> None:
        """An agent was given the thread's activity up to at, the failed checks of the commit failed_sha, and the PR as
        signals has it (None: not given that part)."""
        with self.lock:
            empty = {"mode": None, "agent": None, "answered_at": None, "failed_sha": None, "told": None}
            setting = self.data["agent_settings"].setdefault(thread_id, empty)
            if at is not None:
                setting["answered_at"] = at
            if failed_sha is not None:
                setting["failed_sha"] = failed_sha
            if signals is not None:
                told = copy.deepcopy(signals)
                # Unknown is GitHub still working it out: what it was told about a conflict holds until it knows.
                if told["mergeable"] == "unknown" and setting.get("told") is not None:
                    told["mergeable"] = setting["told"]["mergeable"]
                setting["told"] = told
            self.save()

    def judgment_key(self, pr: dict, jobs: list[dict]) -> str:
        """What a judgment of the PR (set_judgment) was made on: it is made again once this changes. Its last change on
        GitHub, its newest commit, conflicts and checks, the newest change of the issues it fixes that the app follows, and
        when a job on it last ended."""
        linked = [f"{pr['repo']}#{issue['number']}".lower() for issue in pr["issues"]]
        ended = ""
        for job in jobs:
            if job["status"] in ["done", "cancelled"] and (job["thread"] == pr["id"] or (job["issue"] or "").lower() in linked or (job["thread"] or "").lower() in linked):
                ended = max(ended, job["updated_at"])
        issues = ""
        with self.lock:
            for issue_id, issue in self.data["issues"].items():
                if issue_id.lower() in linked:
                    issues = max(issues, issue["updated_at"])
        head = pr["head"]["sha"] if pr["head"] is not None else ""
        return "|".join([pr["updated_at"], head, pr["mergeable"], pr["checks"], ",".join(sorted(pr.get("failed_checks", []))), issues, ended])

    def set_judgment(self, pr_id: str, judgment: dict) -> None:
        """Claude's judgment of what the PR needs from us (backend/github_api.py judge_prs): {"key", "needs", "reasons",
        "detail", "judged_at", "head", "failed_checks"} (head and failed_checks: the newest commit and its failed checks
        it saw)."""
        with self.lock:
            self.data["judgments"][pr_id] = {**judgment, "version": JUDGMENT_VERSION}
            self.save()

    def mark_action_given(self, pr_id: str, base: str, key: str, state: list | None = None) -> None:
        """Its agent was given what the PR needs (backend/github_api.py): base is the newest commit, key the reasons, that
        commit and the judgment, state the PR as others left it then (its action's state); tries counts the gives on the
        same base."""
        with self.lock:
            empty = {"mode": None, "agent": None, "answered_at": None, "failed_sha": None, "told": None}
            setting = self.data["agent_settings"].setdefault(pr_id, empty)
            if setting.get("action_base") != base:
                setting["action_tries"] = 0
            # Given again with nothing changed on it (action_of): counted, so it stops after ACTION_REPEATS.
            if state is not None and setting.get("action_state") == state:
                setting["action_repeats"] = setting.get("action_repeats", 0) + 1
            else:
                setting["action_repeats"] = 0
            setting["action_base"] = base
            setting["action_key"] = key
            setting["action_state"] = state
            setting["action_tries"] = setting.get("action_tries", 0) + 1
            setting["action_version"] = JUDGMENT_VERSION
            self.save()

    def update_actions(self, jobs: list[dict]) -> None:
        """What each open PR of yours needs from us now, or how it waits: its "action" (the module docstring). Saved only
        when one changed, so the live feed isn't sent again for nothing."""
        # Drafts for a PR of yours that you approved without sending them (Publish on the Pull requests page sends them).
        unsent = [draft for draft in self.inbox.list() if draft["kind"] in ["pr", "comment", "edit"] and draft["status"] == "approved" and draft["sent"] is None]
        with self.lock:
            changed = False
            for pr in self.data["prs"].values():
                action = None
                if pr["relation"] == "author" and pr["state"] == "open":
                    action = self.action_of(pr, jobs, unsent)
                if pr.get("action") != action:
                    pr["action"] = action
                    changed = True
            if changed:
                self.save()

    def action_of(self, pr: dict, jobs: list[dict], unsent: list[dict]) -> dict:
        """One open PR of yours, with the lock held: {"needs", "reasons", "detail", "status", "state"}. unsent: the drafts
        you approved without sending."""
        judgment = self.data["judgments"].get(pr["id"])
        judged_at = judgment["judged_at"] if judgment is not None else ""
        # Our newest step there: a comment or review of yours, or the newest commit (ours: maintainers rarely push to it).
        ours = max(pr["your_last_at"] or "", pr.get("head_at") or "")
        failed = pr.get("failed_checks", [])
        reasons = []
        # What the rules see, whatever the judgment says: GitHub won't merge it, or a reviewer waits for changes.
        if pr["mergeable"] == "conflicts":
            reasons.append("Merge conflicts")
        if [name for name in failed if CLA.search(name)]:
            reasons.append("CLA not signed")
        for reviewer in pr["reviewers"]:
            if reviewer["role"] != "BOT" and reviewer["state"] == "changes_requested" and reviewer["at"] > ours:
                reasons.append("Changes requested")
        # A GitHub draft isn't a rule: only reading the thread tells whether the project waits for us to make it ready, or
        # its gate or a maintainer holds it (opencodex#8556: the gate bot kept it a draft while its runs waited for a
        # maintainer's OK, and the agents got "Draft" again and again with nothing they could do). Claude's judgment says.
        # A new version for it you approved but didn't send (one made on its newest commit), or a comment or new title.
        head = pr["head"]["sha"] if pr["head"] is not None else ""
        for draft in unsent:
            if (draft.get("update_of") or draft.get("target")) != pr["id"]:
                continue
            if draft["kind"] != "pr" or draft.get("base_sha") == head:
                reasons.append("Not sent")
        # What happened since our newest step and since the judgment: it needs action until Claude reads it.
        activity = pr["last_activity"]
        if activity is not None and activity["at"] > ours and activity["at"] > judged_at:
            states = {reviewer["login"]: reviewer["state"] for reviewer in pr["reviewers"]}
            if activity["what"] == "comment":
                reasons.append("New comment")
            elif states.get(activity["login"]) != "approved":
                reasons.append("New review")
        bot = pr["bot_activity"]
        if bot is not None and bot["at"] > ours and bot["at"] > judged_at:
            reasons.append("Bot review")
        seen = judgment is not None and judgment["head"] == head and set(failed) <= set(judgment["failed_checks"])
        if [name for name in failed if not CLA.search(name)] and not seen:
            reasons.append("Checks failing")
        linked = [f"{pr['repo']}#{issue['number']}".lower() for issue in pr["issues"]]
        for issue_id, issue in self.data["issues"].items():
            other = issue["last_activity"]
            if issue_id.lower() not in linked or other is None:
                continue
            # One the issue's own agent was given already (needs_reply) is that issue's follow-up, not the PR's
            # (openmed#5516 got a job for a maintainer's comment on #5427, which #5427's own job had answered).
            answered = self.data["agent_settings"].get(issue_id, {}).get("answered_at") or ""
            if other["at"] > (issue["your_last_at"] or "") and other["at"] > judged_at and other["at"] > answered:
                reasons.append("New comment")
        # Claude's judgment: what only reading the thread tells. Whether it conflicts is GitHub's to say (mergeable
        # CONFLICTING, the rule above), never Claude's reading: not while GitHub still works it out, nor for a branch that
        # is only behind (reticle#2221: a rebase was asked for a PR GitHub showed as MERGEABLE). A judgment left with
        # nothing else is no judgment, and its detail goes with it.
        detail = ""
        kept = []
        if judgment is not None and judgment["needs"]:
            kept = [reason for reason in judgment["reasons"] if reason != "Merge conflicts" or pr["mergeable"] == "conflicts"]
        if kept:
            reasons += kept
            detail = judgment["detail"]
        reasons = [label for label in ACTION_LABELS if label in reasons]
        # The PR as others left it (our own replies don't count): its agent is given what it needs again only once this
        # changed (backend/github_api.py).
        issues_at = ""
        for issue_id, issue in self.data["issues"].items():
            if issue_id.lower() in linked and issue["last_activity"] is not None:
                issues_at = max(issues_at, issue["last_activity"]["at"])
        state = [
            head, pr["checks"], sorted(set(failed)), pr["mergeable"] == "conflicts", pr["draft"],
            sorted(pr["labels"]), (pr["last_activity"] or {}).get("at"), (pr["bot_activity"] or {}).get("at"), issues_at,
        ]
        # Its agent was given what it needs with the PR as it is now, and that job ended: the agent decided. It did what
        # we can, or found nothing for us to do (a CLA the project merges without, a review bot's nitpick, failures it
        # explained on the PR as not ours, a draft only the project's gate can lift), so the PR waits for others until
        # something changes on it. Needs action has no PR that nobody works on (openchoreo#5419 and tabularis#1542 sat
        # there for a day after their agents found only a bot's nitpick, xerj#3062 for a CLA signed in another PR).
        setting = self.data["agent_settings"].get(pr["id"], {})
        open_jobs = []
        for job in jobs:
            if job["status"] not in ["queued", "working", "waiting_on_user", "paused"]:
                continue
            if job["thread"] == pr["id"] or (job["issue"] or "").lower() in linked or (job["thread"] or "").lower() in linked:
                open_jobs.append(job)
        # Unless Claude read it again after that job ended (its notes, our commits and edits) and still finds something we
        # can do: then it goes to the agent again, up to ACTION_REPEATS times on the same state (openclaw#206134: its agent
        # put the proof in the description but never asked the rating bot for a new review, and it sat at gold shrimp).
        given_at = (setting.get("action_key") or "").split("|")[-1]
        again = judgment is not None and judgment["needs"] and judged_at > given_at
        if setting.get("action_repeats", 0) >= ACTION_REPEATS:
            again = False
        # Nor when its agent ended its newest job on it as cancelled: what it was given can't be done (a tool of ours
        # refuses it, or the project has no way to do it), and giving it again made the same job three times in a row
        # (vimeo/psalm#16419 and #16544). It comes again once something changes on it.
        ended = [job for job in jobs if job["thread"] == pr["id"] and job["status"] in ["done", "cancelled"]]
        ended.sort(key=lambda job: job.get("updated_at") or "")
        if ended and ended[-1]["status"] == "cancelled":
            again = False
        if reasons and setting.get("action_state") == state and not open_jobs and not again:
            reasons = []
            detail = ""
        # How it waits otherwise, in GitHub's words.
        status = "Awaiting approval"
        if pr["checks"] in ["running", "waiting"]:
            status = "Awaiting CI"
        if pr["review"] == "approved" and pr["checks"] in ["passed", "none"] and pr["mergeable"] == "yes":
            status = "Ready to merge"
        return {"needs": len(reasons) > 0, "reasons": reasons, "detail": detail, "status": status, "state": state}

    def refresh(self) -> None:
        """Read every PR and issue to follow from GitHub again. Runs in a thread; a second call waits for the first."""
        with self.refresh_lock:
            with self.lock:
                self.refreshing = True
                self.version += 1
            try:
                self.read_all()
            finally:
                with self.lock:
                    self.refreshing = False
                    self.version += 1

    def read_all(self) -> None:
        # The PRs the app sent, with their drafts, and the agents of the comments it posted. inbox.list() is newest
        # first, so the first draft that went to a thread is the one that stays.
        follow_prs = {}
        follow_issues = {}
        commented_by = {}
        for draft in self.inbox.list():
            sent = draft["sent"]
            if sent is None:
                continue
            thread_id = f"{sent['repo']}#{sent['number']}"
            if sent["kind"] == "pr":
                follow_prs[thread_id] = {"relation": "author", "updated": None, "draft_id": draft["id"], "job": draft["job"], "agent": draft["agent"]}
            if sent["kind"] == "comment":
                commented_by[thread_id] = draft["agent"]

        # Yours on other people's projects, also the ones sent by hand: the ones you opened first, then the ones you
        # only commented on.
        error = None
        you = None
        account = self.github_account.status()
        if account["connected"]:
            you = account["login"]
        searches = []
        if you is not None:
            searches = [
                ("pr", "author", f"is:pr author:{you} -user:{you}"),
                ("pr", "commented", f"is:pr commenter:{you} -author:{you} -user:{you}"),
                ("issue", "author", f"is:issue author:{you} -user:{you}"),
                ("issue", "commented", f"is:issue commenter:{you} -author:{you} -user:{you}"),
            ]
        for kind, relation, query in searches:
            # Your own PRs page after page, all of them; the others, the first page only.
            pages = 1
            per_page = 50
            if kind == "pr" and relation == "author":
                pages = 10
                per_page = 100
            items = []
            for page in range(1, pages + 1):
                try:
                    result = search_issues(query, sort="updated", per_page=per_page, page=page)
                except Exception as problem:
                    error = f"Could not search GitHub for your PRs and issues: {problem}"
                    break
                items += result["items"]
                if len(result["items"]) < per_page or len(items) >= result["total_count"]:
                    break
            follow = follow_prs
            if kind == "issue":
                follow = follow_issues
            for item in items:
                repo = item["repository_url"].removeprefix("https://api.github.com/repos/")
                thread_id = f"{repo}#{item['number']}"
                if thread_id in follow:
                    follow[thread_id]["updated"] = item["updated_at"]
                    continue
                follow[thread_id] = {"relation": relation, "updated": item["updated_at"], "draft_id": None, "job": None, "agent": commented_by.get(thread_id)}

        for pr_id, link in follow_prs.items():
            repo = pr_id.split("#")[0]
            owner = repo.split("/")[0]
            name = repo.split("/")[1]
            number = int(pr_id.split("#")[1])
            now = datetime.now(UTC).isoformat()

            # Who follows it: the agent you picked for it, else the one whose draft went there.
            agent = link["agent"]
            agent_mode = "off"
            if agent is not None:
                agent_mode = "drafts"
            with self.lock:
                setting = self.data["agent_settings"].get(pr_id)
                if setting is not None and setting["mode"] is not None:
                    agent = setting["agent"]
                    agent_mode = setting["mode"]
                known = {"relation": link["relation"], "draft_id": link["draft_id"], "job": link["job"], "agent": agent, "agent_mode": agent_mode}
                # A merged or closed PR that didn't change since it was last read isn't read again.
                old = self.data["prs"].get(pr_id)
                unchanged = old is not None and old["state"] != "open" and old["error"] is None and old["updated_at"] == link["updated"]
                if unchanged:
                    old.update(known)
            if unchanged:
                continue

            try:
                pull = get_pr_status(owner, name, number)
                if pull is None:
                    raise ValueError("GitHub has no such PR anymore.")
                runs = []
                if pull["commits"]["nodes"]:
                    runs = get_action_runs(owner, name, pull["commits"]["nodes"][0]["commit"]["oid"])
            except Exception as problem:
                with self.lock:
                    if pr_id in self.data["prs"]:
                        self.data["prs"][pr_id].update(known)
                        self.data["prs"][pr_id]["error"] = str(problem)
                        self.data["prs"][pr_id]["checked_at"] = now
                        self.save()
                continue

            # The newest commit's checks; runs waiting for a maintainer's approval show nowhere else.
            checks = "none"
            rollup = None
            if pull["commits"]["nodes"]:
                rollup = pull["commits"]["nodes"][0]["commit"]["statusCheckRollup"]
            if rollup is not None:
                checks = ROLLUP.get(rollup["state"], "running")
            waiting_runs = len([run for run in runs if run["conclusion"] == "action_required"])
            if waiting_runs > 0:
                checks = "waiting"
            # Each check of the newest commit that failed, by name, also while others wait for a maintainer's approval;
            # and when that commit was made.
            failed_checks = []
            head_at = None
            if pull["commits"]["nodes"]:
                head_at = pull["commits"]["nodes"][0]["commit"]["committedDate"]
            if rollup is not None:
                for context in rollup["contexts"]["nodes"]:
                    if context["__typename"] == "CheckRun" and context["conclusion"] in ["FAILURE", "TIMED_OUT", "STARTUP_FAILURE"]:
                        failed_checks.append(context["name"])
                    if context["__typename"] == "StatusContext" and context["state"] in ["FAILURE", "ERROR"]:
                        failed_checks.append(context["context"])

            # Each reviewer's latest review, not the PR's author's own.
            author = pull["author"]["login"] if pull["author"] else "ghost"
            latest = {}
            for review in pull["reviews"]["nodes"]:
                if review["author"] is None or review["state"] == "PENDING":
                    continue
                login = review["author"]["login"]
                if login == author:
                    continue
                role = review["authorAssociation"]
                if review["author"]["__typename"] == "Bot":
                    role = "BOT"
                latest[login] = {"login": login, "state": review["state"].lower(), "at": review["submittedAt"], "role": role}
            states = [reviewer["state"] for reviewer in latest.values()]
            review = "none"
            if "commented" in states:
                review = "commented"
            if "changes_requested" in states:
                review = "changes_requested"
            elif pull["reviewDecision"] == "APPROVED" or "approved" in states:
                review = "approved"

            # The comments come oldest first: the newest is the last.
            last_comment = None
            if pull["comments"]["nodes"]:
                comment = pull["comments"]["nodes"][-1]
                login = comment["author"]["login"] if comment["author"] else "ghost"
                role = comment["authorAssociation"]
                if comment["author"] is not None and comment["author"]["__typename"] == "Bot":
                    role = "BOT"
                text = " ".join(comment["body"].split())
                if len(text) > COMMENT_CHARS:
                    text = text[:COMMENT_CHARS - 1] + "…"
                last_comment = {"login": login, "role": role, "at": comment["createdAt"], "text": text}

            # The newest comment or review by someone other than you, and your newest. Bots never count. Without
            # your account connected, only the PRs the app sent are here: you are their author.
            me = you
            if me is None:
                me = author
            last_activity = None
            your_last_at = None
            # A bot's newest (a review bot's findings, a CI note): a change its agent hears about, kept apart.
            bot_activity = None
            for comment in pull["comments"]["nodes"]:
                if comment["author"] is None:
                    continue
                login = comment["author"]["login"]
                at = comment["createdAt"]
                bot = comment["author"]["__typename"] == "Bot" or login.endswith("[bot]")
                if bot and (bot_activity is None or at > bot_activity["at"]):
                    bot_activity = {"login": login, "at": at, "what": "commented"}
                if bot:
                    continue
                if login == me and (your_last_at is None or at > your_last_at):
                    your_last_at = at
                if login != me and (last_activity is None or at > last_activity["at"]):
                    last_activity = {"login": login, "at": at, "what": "comment"}
            for each in pull["reviews"]["nodes"]:
                if each["author"] is None or each["state"] == "PENDING":
                    continue
                login = each["author"]["login"]
                at = each["submittedAt"]
                bot = each["author"]["__typename"] == "Bot" or login.endswith("[bot]")
                if bot and (bot_activity is None or at > bot_activity["at"]):
                    bot_activity = {"login": login, "at": at, "what": "reviewed it"}
                if bot:
                    continue
                if login == me and (your_last_at is None or at > your_last_at):
                    your_last_at = at
                if login != me and (last_activity is None or at > last_activity["at"]):
                    last_activity = {"login": login, "at": at, "what": "review"}

            # Its branch, for an agent's fix to go on top of. Gone once the branch is deleted.
            head = None
            if pull["headRepository"] is not None and pull["headRef"] is not None:
                head = {"repo": pull["headRepository"]["nameWithOwner"], "branch": pull["headRefName"], "sha": pull["headRefOid"]}
            mergeable = "unknown"
            if pull["mergeable"] == "MERGEABLE":
                mergeable = "yes"
            if pull["mergeable"] == "CONFLICTING":
                mergeable = "conflicts"
            labels = [label["name"] for label in pull["labels"]["nodes"]]
            # Who closed it without a merge (GitHub's last closed event).
            closed_by = None
            closes = pull["timelineItems"]["nodes"]
            if pull["state"] == "CLOSED" and closes and closes[-1]["actor"] is not None:
                closed_by = closes[-1]["actor"]["login"]

            # What its agent hears a change of (needs_reply).
            signals = {
                "state": pull["state"].lower(),
                "draft": pull["isDraft"],
                "title": pull["title"],
                "head": head["sha"] if head is not None else None,
                "checks": checks,
                "mergeable": mergeable,
                "labels": sorted(labels),
                "bot_at": bot_activity["at"] if bot_activity is not None else None,
            }

            issues = []
            for issue in pull["closingIssuesReferences"]["nodes"]:
                reason = None
                if issue["stateReason"] is not None:
                    reason = issue["stateReason"].lower()
                issues.append({
                    "number": issue["number"],
                    "title": issue["title"],
                    "url": issue["url"],
                    "state": issue["state"].lower(),
                    "reason": reason,
                    "assignees": [person["login"] for person in issue["assignees"]["nodes"]],
                })
            # A PR that fixes only part of an issue says "Related to #n" (or "Related: #n") and doesn't close it, but it
            # is still that issue's PR: its judgment reads the issue's newest comments and the jobs on it, so the rest of
            # the issue stays work (openclaw#205767 sat at a partial-fix rating while #205202 got a lead to the rest).
            # Only an issue the app follows (one we commented on), which has what the list needs.
            for found in re.findall(r"\brelated(?: to)?:?\s+#(\d+)", pull["body"] or "", re.I):
                with self.lock:
                    followed = self.data["issues"].get(f"{repo}#{found}")
                if followed is None or int(found) in [issue["number"] for issue in issues]:
                    continue
                issues.append({
                    "number": int(found),
                    "title": followed["title"],
                    "url": followed["url"],
                    "state": followed["state"],
                    "reason": followed["reason"],
                    "assignees": followed["assignees"],
                })

            record = {
                "id": pr_id,
                "repo": repo,
                "number": number,
                "title": pull["title"],
                "url": pull["url"],
                "author": author,
                "state": pull["state"].lower(),
                "draft": pull["isDraft"],
                "opened_at": pull["createdAt"],
                "updated_at": pull["updatedAt"],
                "closed_at": pull["closedAt"],
                "merged_by": pull["mergedBy"]["login"] if pull["mergedBy"] else None,
                "closed_by": closed_by,
                "labels": labels,
                "checks": checks,
                "waiting_runs": waiting_runs,
                "failed_checks": failed_checks,
                "head_at": head_at,
                "review": review,
                "reviewers": list(latest.values()),
                "comments": pull["comments"]["totalCount"],
                "last_comment": last_comment,
                "issues": issues,
                "additions": pull["additions"],
                "deletions": pull["deletions"],
                "changed_files": pull["changedFiles"],
                "relation": link["relation"],
                "head": head,
                "base": pull["baseRefName"],
                "mergeable": mergeable,
                "last_activity": last_activity,
                "your_last_at": your_last_at,
                "bot_activity": bot_activity,
                "signals": signals,
                "draft_id": link["draft_id"],
                "job": link["job"],
                "agent": agent,
                "agent_mode": agent_mode,
                "checked_at": now,
                "error": None,
            }
            with self.lock:
                # What it needs keeps until update_actions works it out again, a moment later.
                record["action"] = (self.data["prs"].get(pr_id) or {}).get("action")
                # Someone else's word, once seen, is kept: GitHub gives only the newest 10 comments, so a maintainer's
                # falls out after 10 of ours and bots', and stale_prs would close a PR they answered days ago.
                old = (self.data["prs"].get(pr_id) or {}).get("last_activity")
                if old is not None and (record["last_activity"] is None or old["at"] > record["last_activity"]["at"]):
                    record["last_activity"] = old
                self.data["prs"][pr_id] = record
                # The first read is where its agent starts from: it only hears what changes after. A conflict it has
                # already is still news: it has to be settled before the PR can be merged.
                empty = {"mode": None, "agent": None, "answered_at": None, "failed_sha": None, "told": None}
                setting = self.data["agent_settings"].setdefault(pr_id, empty)
                if setting.get("told") is None:
                    setting["told"] = copy.deepcopy(signals)
                    setting["told"]["mergeable"] = "unknown"
                self.save()

        for issue_id, link in follow_issues.items():
            repo = issue_id.split("#")[0]
            owner = repo.split("/")[0]
            name = repo.split("/")[1]
            number = int(issue_id.split("#")[1])
            now = datetime.now(UTC).isoformat()

            # Who follows it: the agent you picked for it, else the one whose comment the app posted there.
            agent = link["agent"]
            agent_mode = "off"
            if agent is not None:
                agent_mode = "drafts"
            with self.lock:
                setting = self.data["agent_settings"].get(issue_id)
                if setting is not None and setting["mode"] is not None:
                    agent = setting["agent"]
                    agent_mode = setting["mode"]
                known = {"relation": link["relation"], "agent": agent, "agent_mode": agent_mode}
                # A closed issue that didn't change since it was last read isn't read again.
                old = self.data["issues"].get(issue_id)
                unchanged = old is not None and old["state"] != "open" and old["error"] is None and old["updated_at"] == link["updated"]
                if unchanged:
                    old.update(known)
            if unchanged:
                continue

            try:
                issue = get_issue_status(owner, name, number)
                if issue is None:
                    raise ValueError("GitHub has no such issue anymore.")
            except Exception as problem:
                with self.lock:
                    if issue_id in self.data["issues"]:
                        self.data["issues"][issue_id].update(known)
                        self.data["issues"][issue_id]["error"] = str(problem)
                        self.data["issues"][issue_id]["checked_at"] = now
                        self.save()
                continue

            # The comments come oldest first: the newest is the last.
            last_comment = None
            if issue["comments"]["nodes"]:
                comment = issue["comments"]["nodes"][-1]
                login = comment["author"]["login"] if comment["author"] else "ghost"
                role = comment["authorAssociation"]
                if comment["author"] is not None and comment["author"]["__typename"] == "Bot":
                    role = "BOT"
                text = " ".join(comment["body"].split())
                if len(text) > COMMENT_CHARS:
                    text = text[:COMMENT_CHARS - 1] + "…"
                last_comment = {"login": login, "role": role, "at": comment["createdAt"], "text": text}

            # The newest comment by someone other than you, and your newest. Bots never count.
            last_activity = None
            your_last_at = None
            for comment in issue["comments"]["nodes"]:
                if comment["author"] is None or comment["author"]["__typename"] == "Bot" or comment["author"]["login"].endswith("[bot]"):
                    continue
                login = comment["author"]["login"]
                at = comment["createdAt"]
                if login == you and (your_last_at is None or at > your_last_at):
                    your_last_at = at
                if login != you and (last_activity is None or at > last_activity["at"]):
                    last_activity = {"login": login, "at": at, "what": "comment"}

            # Why it was closed: completed, not_planned or duplicate. GitHub also says reopened on a reopened one.
            reason = None
            if issue["state"] == "CLOSED" and issue["stateReason"] is not None:
                reason = issue["stateReason"].lower()

            record = {
                "id": issue_id,
                "repo": repo,
                "number": number,
                "title": issue["title"],
                "url": issue["url"],
                "author": issue["author"]["login"] if issue["author"] else "ghost",
                "state": issue["state"].lower(),
                "reason": reason,
                "opened_at": issue["createdAt"],
                "updated_at": issue["updatedAt"],
                "closed_at": issue["closedAt"],
                "labels": [label["name"] for label in issue["labels"]["nodes"]],
                "assignees": [person["login"] for person in issue["assignees"]["nodes"]],
                "comments": issue["comments"]["totalCount"],
                "last_comment": last_comment,
                "relation": link["relation"],
                "last_activity": last_activity,
                "your_last_at": your_last_at,
                "agent": agent,
                "agent_mode": agent_mode,
                "checked_at": now,
                "error": None,
            }
            with self.lock:
                self.data["issues"][issue_id] = record
                self.save()

        with self.lock:
            # Only the ones still followed: one the searches no longer find goes too, unless a search failed.
            for pr_id in list(self.data["prs"]):
                if pr_id not in follow_prs and error is None:
                    del self.data["prs"][pr_id]
            for issue_id in list(self.data["issues"]):
                if issue_id not in follow_issues and error is None:
                    del self.data["issues"][issue_id]
            self.data["checked_at"] = datetime.now(UTC).isoformat()
            self.data["error"] = error
            self.save()


def stale_prs(prs: list[dict], jobs: list[dict], opened: list[str], now: datetime, days: int) -> list[dict]:
    """The PRs of ours that nobody else answered for days calendar days, which the Automation closes
    (backend/automation_api.py). Of prs (summary()'s items): the open ones we opened from a draft (never one you opened
    by hand) where nobody but us and bots said anything since it was opened, or since someone else's newest comment or
    review (last_activity). Not an approved one: it waits for its merge. Not one with an open job on it or on an issue it
    fixes (jobs: the Jobs list), and never one for an issue our agents opened (opened: their ids, "owner/name#n" in
    lower case): we never give one up."""
    job_issue = {job["id"]: job["issue"] for job in jobs}
    cutoff = now - timedelta(days=days)
    stale = []
    for pr in prs:
        if pr["relation"] != "author" or pr["state"] != "open" or pr["draft_id"] is None or pr["review"] == "approved":
            continue
        last = datetime.fromisoformat(pr["opened_at"])
        if pr["last_activity"] is not None and datetime.fromisoformat(pr["last_activity"]["at"]) > last:
            last = datetime.fromisoformat(pr["last_activity"]["at"])
        if last > cutoff:
            continue
        # The issues it fixes, and its job's.
        fixes = [f"{pr['repo']}#{issue['number']}".lower() for issue in pr["issues"]]
        if job_issue.get(pr["job"]) is not None:
            fixes.append(job_issue[pr["job"]].lower())
        if any(issue_id in opened for issue_id in fixes):
            continue
        busy = [job for job in jobs if job["status"] in ["queued", "working", "waiting_on_user", "paused"] and (job["thread"] == pr["id"] or (job["thread"] or "").lower() in fixes or (job["issue"] or "").lower() in fixes)]
        if busy:
            continue
        stale.append(pr)
    return stale
