"""The tags the app puts on issues: free or assigned, whether a pull
request from us would get merged (or out of scope), what kind, about how many lines the fix changes.

GitHub's own labels are spelled differently in every repo ("good first issue", "good-first-issue", "help wanted",
"effort/small", "kind/bug", ...) and are mostly noise to the user, so the pages don't show them. Claude reads
each issue instead and gives it tags we define. One JSON file, DATA_DIR/issue_tags.json, by issue id:

    {"owner/name#n": {"status": "free" | "assigned" | "waiting" | "fixed",
                      "merge": "likely" | "fixed" | "out of scope" | "claimed" | "maintainers only" | "waiting" |
                               "no outside prs" | "large feature" | "big change" | "can't validate",
                      "checks": {"belongs", "linux", "not_excluded", "open", "any_contributor", "ai_ok", "modest",
                                 "validatable": bool} | None,
                      "kind": "bug" | "feature" | "docs" | "question" | None, "lines": int | None,
                      "name": str | None, "name_version": int, "rules_version": int, "complexity": "easy" | "medium" | "hard" | None, "scope_clear": bool | None,
                      "severity": "critical" | "high" | "normal" | "low" | None,
                      "reason", "updated_at", "judged_at"}, ...}

status weighs everything about who may take it: assignees, open pull requests that would close it, the labels
(good first issue, help wanted and the like invite outside contributors), what the issue template says about the
author fixing it themselves ("Are you willing to submit a PR?"), the author saying they will send the PR (also once a
maintainer confirms), claims in the comments, and whether the maintainers want it done. A fix posted in the issue or
a comment, even with no pull request (a branch in someone's fork, a patch, the whole change or its test, "my account
can't open PRs, a maintainer can open one from it"), counts as someone on it: we don't build on or race another
person's fix. So does a problem found in code that only someone else's open pull request or unmerged feature branch has
(a QA finding on it, its environment that branch): the fix belongs in that pull request, and main has nothing to fix
(open-mercato#8416 and its siblings, all on #8268). free: the user can take it up now. assigned: someone else is on it. The user's own claims, assignment
and pull requests (and our agents', made as the user) never count: status is about other people, so the user's own work
in progress stays free. rules_version is RULES_VERSION when it was read: when these rules change it goes up, and every
issue is read again once.
waiting: nobody is, but it isn't ready (it needs a decision, a design, more information; a feature request no
maintainer has said yes to, by a comment or a label like help wanted, is waiting too; so is one that builds on a pull
request still open, a follow-up from its review, one that builds on another issue still open (tabularis#1410 reuses
what #1409's open pull request adds), and one whose triage note leaves questions for the maintainers; so is one whose
fix needs a release of a dependency or upstream project that isn't out yet (dioxus#6063), a maintainer's follow-up to
their own work still in progress (openchoreo#5371: their open pull request reworks the same code), one that leaves the
approach open for the maintainers to pick, and a fresh one a maintainer opened days ago as their own to-do with nothing
inviting others (openinference#4288 went to the team hours after its lead opened it). A label
that says it still waits for the maintainers' triage or approval (TRIAGE: "status: needs triage", "needs approval",
"untriaged") makes a free one waiting whatever Claude says; one Claude found assigned or fixed stays so (claimed and
fixed come before waiting in merge anyway). So does being opened by someone else less than FRESH_HOURS ago: its author, a
core developer or the project's bot often fix a fresh one within hours, while our agent works on it, so it waits until
then and is read again. fixed: a merged pull request
or a commit on the default branch already does what it asks, and it only needs closing (GitHub leaves an issue open
when the PR said "Addresses #n" instead of "Fixes #n"; the commits that mention it show that, see search.py; it doesn't
tie every PR that says "Closes #n" either, so the PRs that name its number are looked up too: WeKnora#4655; and a
closed PR whose last comment says the fix is already in points at the merged ones that did it: runanywhere-sdks#1181).

merge is whether a pull request from us would get merged: not how hard the code is (our agent writes hard code), but
what stood in the way of the ones that went badly. It is decided by fixed rules, not by Claude's feel: from Claude's
yes / no answers to CHECKS (checks), the status, the repo's numbers (repo_signals.py) and how many of the user's pull
requests the repo merged. The first that holds:
    fixed             status fixed: already done, it only needs closing
    out of scope      it is something the user excludes (in the issue or in what the repo is for: the Explore dialog's
                      Exclude, in their own words, DATA_DIR/explore_profile.json, never in the code), it isn't a pull request to this repo
                      for its own users (a plugin or add-on for a third-party product's users, a separate repository
                      the project wants, a fix that lives in a prebuilt image or package built elsewhere: bambuddy#3524),
                      or it can't be seen on
                      Linux (it is about how something looks or behaves on Windows, macOS, a phone or other hardware,
                      even when its files can be edited on Linux: we have no way to validate it)
    claimed           someone is on it (status assigned)
    maintainers only  the maintainers keep it for themselves, or for first-time contributors while the user already
                      has a merged pull request in the repo (DeskcommCRM#4410: "if you already contribute, leave this
                      one to a newcomer")
    waiting           it isn't ready to pick up (status waiting)
    no outside prs    the repo doesn't merge outsiders' pull requests: its AI policy says no AI, or the newcomer
                      verdict (repo_signals.py) is closed: its contributing guide, PR template or maintainers say so in
                      writing (mastra: pull requests disabled for outside contributors); the numbers alone never count
                      (since 11-24). Or this issue's maintainers closed a pull request for it that looked AI-made
                      (hydro#3281): ours would be too. For a repo in Target (repo_list.py), or one that merged a PR of
                      the user's, only its AI policy counts.
    large feature     a new subsystem, integration, driver or the like the maintainers would have to keep up
    big change        over BIG_LINES lines while the user has no merged pull request in the repo yet
    can't validate    our agent can't prove the fix works in its VM (long builds and tests are fine)
    likely            none of these
Agents only pick likely ones. Nobody can assign one that is fixed, out of scope or can't validate, nor one with no
merge yet (backend/issues_api.py): a job we can't prove ends with nothing to show. merge is worked out again every time an issue is read, so a claim, a change in the
repo's numbers or the user's first merged PR there shows at the next read. reason is Claude's plain sentence on the
status, then "Merge: <label>, <why>." An issue with an assignee on GitHub is claimed without asking Claude; its checks
and kind stay None. So is one with someone else's open pull request that says it closes it (GitHub's closing reference),
updated in the last TAKEN_PR_DAYS days: its maintainers don't want a second fix. An older one may be abandoned: Claude
weighs that. open_prs (in memory, not in the file) is what each issue's last read found of other people's open pull
requests tied to it, updated in that time, the ones that only mention it too ("owner/name#n by login"): an agent with a
job on the issue hears of each one at once (backend/issues_api.py, Agents.issue_taken), whatever the status says.

Issues go in batches, not one Claude run each: up to BATCH issues of one repo take one GitHub call, and as many
of them as fit in CHARS_PER_RUN take one Claude run, the repo said once; AT_ONCE batches run at the same time.
Claude reads the comments before deciding: all of them up to 30, else the first 5 and the last 30, each cut to
COMMENT_CHARS (a bot's to BOT_CHARS) by keeping its start and its end, where a conclusion often is ("Not implementing
until a maintainer accepts the direction"). It also sees every pull request tied to the issue, open, closed or merged:
the ones that say they close it, and the ones that only mention it or were linked by hand, each with its last
comment (often why it was closed), and the pull requests and issues its description mentions (search.py MENTION), with
their state (an issue's with the open pull requests that would close it), and the pull requests its comments name, with
who named them (a triage bot or a maintainer often points there to the open one that fixes it, which never linked it). Without those, a claim followed by a pull request that was then rejected
looked like a claim with no pull request at all. Each pull request shows its title; the ones GitHub didn't tie to it that
name its number in their text (search.py NAMED_LIMIT, GitHub's best matches) show the start of their description too
(PULL_BODY_CHARS): most name the number for something else, and Claude counts one only when it is about this issue.
Claude is told today's date, so it can tell a fresh issue from an old one. Bodies are cut to BODY_CHARS, but the
template's part about the author fixing it themselves (WILLING finds it) is always kept, and so is the body's end
(BODY_END_CHARS), where an author often says they send the fix themselves. updated_at is the issue's last change on GitHub when it
was tagged: when that changes, the backend tags it again, and a free one every hour anyway (backend/issues_api.py).
The checks are kept once given: they and the kind stay from one read to the next while the issue hasn't changed on
GitHub (Claude is told, and the old ones are kept even if it answers otherwise), so the background's reads don't flip
the merge; only the status is judged afresh every time. Not across a change of the rules: answers from before
RULES_VERSION went up are given afresh, by the questions as they are now. A forced read (force: the pages' Refresh and Tag again) keeps
nothing: Claude answers everything afresh, with no word of the old answers. When the issue changed, Claude sees the old answers and keeps
them unless what is new shows otherwise. lines is Claude's rough guess of the fix's size: the lines its pull request
adds and removes together, tests included (0 when there is nothing to change); it is kept like the checks, and is
None when the issue is assigned on GitHub. Tags from before merge (with a level: easy, medium or hard) are read again
once, by the backend on its own, and so are tags from before a check was added: their answers to checks still in
CHECKS are kept like any others, a new check takes Claude's new answer.
name is the issue's short name for the Dashboard's Issues board, one line: what our agent has to do, as a short
command starting with a verb ("Fix SQL query logic", "Add compact table view"), in general software words any engineer
understands without knowing the project: no names of the project's own features, components or products; no "Bug:" or
"Feat:" in front. NAME_EXAMPLES show Claude the style. Once given it stays (a forced read names it again), so a card keeps its name. name_version is
NAME_VERSION when it was given: when the naming rules change NAME_VERSION goes up, and every name from before is made
again, once. None when the issue is assigned on GitHub (the board shows the GitHub title then).
complexity (easy, medium or hard: how hard the fix is for a capable programmer new to the project) and scope_clear
(whether what to change and what done looks like are clear) are for the board's cards too. Both stay while the issue
hasn't changed on GitHub (a forced read asks again), and are None when it is assigned on GitHub; tags from before
them are read again once for them.
severity is how much the issue hurts the project's users (critical: a crash, hang, data loss, security hole or
regression; high: a main feature broken; normal: a bug with a workaround, a side feature, a small improvement; low:
polish), the maintainers' priority label (P0, P1, "priority: high") over Claude's own guess. With kind it gives the
issue's class, which the repo's strategy (repo_strategy.py) says the chance of: issues are only taken where that chance
makes the bar. It stays like complexity, is None when assigned on GitHub, and tags from before it are read again once,
only the ones still on the board's Open or Catalog (backend/issues_api.py keep_tags).
Cost isn't a concern here: Claude reads at high effort, CHARS_PER_RUN of issues a run. judged_at is when it was last
read.

Kept apart from the lists on purpose, like issue_facts.py: undo/redo of a list shouldn't undo tags, and an issue
that comes back with an undo keeps its tags. version goes up on every change.

At scale (some 90,000 issues, a 49 MB file) two things would stall the backend, so they don't happen:
- all() gives a new dict of the same tags, not a deep copy of them (0.7 s each time, and the background asks every few
  seconds). Each issue's tags are only ever replaced whole, never changed in place, so nobody can see one change half
  way; whoever reads them must never change one either.
- The file isn't written on every change: flush() writes it at most every SAVE_SECONDS (backend/issues_api.py keep_tags
  calls it every round) and once more when the backend stops. A crash loses at most that much, and those issues are
  tagged again.
forget_closed() drops the tags of a repo's issues that aren't open any more (backend/repo_automation_api.py add_issues
reads every repo's open issues), and forget_repos() those of repos no longer in Repos, so the file only holds what can
still be worked on.
"""

import asyncio
import json
import os
import re
import threading
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

from dotenv import load_dotenv

from github_searcher.claude_judge import judge
from github_searcher.search import MENTION, get_issues_for_tags

PROJECT_ROOT = Path(__file__).resolve().parent.parent
# override: the backend reloads itself on code changes, and .env changes should apply then too.
load_dotenv(PROJECT_ROOT / ".env", override=True)

DATA_DIR = PROJECT_ROOT / os.environ["DATA_DIR"]
# Where our agent fixes an issue (sandbox/): the prompt says so, since the checks are about this setup.
SANDBOX = (
    "Our agent (Claude Code) fixes the issue inside a sandbox VM: a Linux desktop (Ubuntu, Debian or Fedora) with a "
    "shell, mouse and keyboard, a browser, Docker and internet, 2 to 16 CPUs, up to 32 GB of RAM, and an NVIDIA GPU when "
    "one is handed in. Other agents work in the same VM at the same time, each on its own desktop, so it may not change "
    "the VM's machine-wide setup (its firewall, kernel, network or system services). It clones the repo, reproduces the "
    "problem, writes the fix, runs the project's tests before and after, and takes screenshots or command output as proof."
)
# The yes / no questions merge is decided from (with the status, the repo's numbers and the user's merged pull
# requests there): (key, question).
CHECKS = [
    (
        "belongs",
        "Does the work belong in this repo as a pull request, for the project's own users? No when it is a plugin, "
        "extension, integration, theme or add-on meant for the users of a third-party product, or when the project wants "
        "it as a new, separate repository (a plugin, driver or port it keeps outside its main code). No too when the fix "
        "lives outside this repo's code: in a prebuilt image, package or binary the repo only pulls in, built from another "
        "repository or by a script only the maintainers run, so no pull request here can change it.",
    ),
    (
        "linux",
        "Can the problem and the fix be seen on Linux, in our VM? No when it is about how something looks or behaves on "
        "Windows, macOS, a phone or hardware other than one NVIDIA GPU (a Windows taskbar or installer icon, a macOS menu, "
        "a phone layout, a Windows-only path or setting), even when the files it changes can be edited or looked at on "
        "Linux: seeing the file isn't seeing the effect.",
    ),
    (
        # {exclude} becomes the user's Exclude (DATA_DIR/explore_profile.json) when the question is asked.
        "not_excluded",
        "Is it free of everything the user excludes, in the issue and in what the repo is for? What they exclude, in their "
        "own words: {exclude}",
    ),
    (
        "open",
        "Is it open to an outside contributor: no sign the maintainers keep it for themselves? No when a maintainer said "
        "they or the core team will do it, it is a roadmap item one of them owns, it is labeled for maintainers or "
        "internal work, or the maintainers said they don't want outside pull requests for it. Someone who acts for the "
        "project (triages, labels or assigns its issues, answers for it) counts as a maintainer even when their role shows "
        "CONTRIBUTOR or NONE: an organization's members often keep that hidden. So 'this will be handled by the internal "
        "team' from them is a no, unless a maintainer opened it to others later.",
    ),
    (
        "any_contributor",
        "Is it for any contributor, not kept for first-time contributors? No when the issue or the project's rules keep it "
        "for people who have no merged pull request in the repo yet ('first-timers only', 'if you already contribute here, "
        "leave this one to a newcomer'). A 'good first issue' label alone doesn't: only words that keep it for them. Yes "
        "when nothing says so.",
    ),
    (
        "ai_ok",
        "Would its maintainers take a pull request for it that an AI agent wrote? No when a maintainer closed a pull request "
        "for this issue because it looked AI-made or agent-made ('appears to be an autonomously generated PR', 'AI slop'), "
        "or said in the issue or its pull requests that they don't want such pull requests: ours would be closed the same way. "
        "Yes when nothing says so.",
    ),
    (
        "modest",
        "Is it a fix or a modest change, not a large new feature? No when it adds a new subsystem, integration, driver, "
        "backend, file format or major screen that the maintainers would have to keep up after it lands.",
    ),
    (
        "validatable",
        "Can our agent fix the whole issue (every behavior it reports) in this repo and prove it in its VM: build the "
        "project, see the problem (an error or wrong output, a wrong screen) or the missing behavior the way its users meet "
        "it, then show it fixed the same way, by running the program, its server or its public functions, not only with "
        "a test? Long builds and long test suites are fine. No when it needs a paid service, an account or an API key, or "
        "several machines, when part of it can only be fixed in another repo, or when nothing it can run or look at would "
        "show that it works. No too when the problem only shows under a "
        "machine-wide setting the agent may not change in a VM other agents share (a default-deny host firewall, kernel or "
        "network settings, system services).",
    ),
]
# Lines over which a change is big for someone with no merged pull request in the repo yet.
BIG_LINES = 200
# Someone else's open pull request that says it closes an issue, updated in this many days, means someone is on it.
TAKEN_PR_DAYS = 30
# An issue someone else opened less than this many hours ago waits: its author, the maintainers or the project's own bot
# often fix a fresh one themselves within hours, before GitHub's search even finds their pull request.
FRESH_HOURS = 24
# How each merge value reads, in the reason (the pages have the same labels).
MERGE_LABEL = {
    "likely": "Likely",
    "fixed": "Fixed",
    "out of scope": "Out of scope",
    "claimed": "Claimed",
    "maintainers only": "Maintainers only",
    "waiting": "Waiting",
    "no outside prs": "No outside PRs",
    "large feature": "Large feature",
    "big change": "Big change",
    "can't validate": "Can't validate",
}
# Issues of one repo per GitHub call; the text of as many as fit in CHARS_PER_RUN goes in one Claude run.
BATCH = 20
CHARS_PER_RUN = 50_000
# Batches tagged at the same time.
AT_ONCE = 3
BODY_CHARS = 2000
# The end of a body longer than BODY_CHARS, shown too: the author's last words are often what they do next ("Proposed
# fix: ... PR to follow.").
BODY_END_CHARS = 500
COMMENT_CHARS = 1000
BOT_CHARS = 200
PULL_COMMENT_CHARS = 400
# The start of the description of a pull request that names an issue's number without GitHub tying it to the issue.
PULL_BODY_CHARS = 500
REASON_CHARS = 240
# The short name: at most this long, and how it should read: general words, nothing only the project's people know.
NAME_CHARS = 60
NAME_EXAMPLES = [
    "Fix SQL query logic",
    "Fix retry on server overload",
    "Fix crash on JSON array input",
    "Fix project detection in setup",
    "Fix audio label timing",
    "Add compact table view",
    "Add text editing for binary fields",
    "Add settings via HTTP headers",
    "Add OAuth sign-in to web UI",
    "Update install docs",
]
# Goes up when the naming rules change: every name from before is made again, once.
NAME_VERSION = 3
# Goes up when the status rules change: every issue is read again, once (3: an author who says they will send the PR, or
# a fix posted in the issue's description, is someone on it; mcp-memory-service#1910. 4: waiting for triage or approval
# is waiting, and a closed newcomer verdict is no outside prs; mastra#28528. 5: the pull requests its description mentions,
# a long comment's end, a follow-up to an open pull request and a triage note's open questions are waiting;
# runanywhere-sdks#1191, oh-my-pi#17037. 6: a problem in code only an open pull request has is someone on it, an issue
# that builds on another open issue is waiting, and the internal team taking it is maintainers only, whatever the
# speaker's role shows; open-mercato#8416, tabularis#1410, kestra#14059. 7: the pull requests that name its number without
# GitHub tying them, and every pull request's title; a fix that needs an upstream release not out yet, a maintainer's
# follow-up to their own open work or fresh to-do, and an approach left open are waiting; the checks any_contributor and
# ai_ok, a fix that lives in an image built elsewhere and a host setting a shared VM can't change; and the old checks are
# answered afresh; WeKnora#4652, runanywhere-sdks#1181, dioxus#6063, openchoreo#5371, openinference#4288,
# DeskcommCRM#4410, hydro#3281, bambuddy#3524, openchoreo#5129. 8: the user's own Exclude in place of the fixed
# politics and games checks).
RULES_VERSION = 8
EFFORT = "high"
# A line where an issue template asks whether the author will fix it themselves: "Are you willing to submit a PR?",
# "Would you like to work on this?", "I'm interested in implementing this", ... The line and the next few (the answer) are kept.
WILLING = re.compile(
    r"willing|submit a (pr|pull request|fix)|open a (pr|pull request)|work on (this|it)|implement(ing)? (this|it)|contribut\w* a (fix|pr)",
    re.IGNORECASE,
)
# The <!-- hints --> issue templates (and bots' comments) are full of: they say nothing about the issue.
TEMPLATE_HINT = re.compile(r"<!--.*?-->", re.DOTALL)
# A label that says an issue still waits for the maintainers' triage or approval ("status: needs triage", "needs-approval",
# "untriaged"): mastra's bot asks for no PR until it is removed (mastra#28528).
TRIAGE = re.compile(r"\b(needs?|awaiting|pending)[\s:_-]*(triage|approval)\b|\buntriaged\b|\btriage[\s:_-]*needed\b", re.IGNORECASE)
SCHEMA = {
    "type": "object",
    "properties": {
        "issues": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "number": {"type": "integer"},
                    "status": {"type": "string", "enum": ["free", "assigned", "waiting", "fixed"]},
                    "kind": {"type": "string", "enum": ["bug", "feature", "docs", "question"]},
                    "lines": {"type": "integer"},
                    "name": {"type": "string"},
                    "complexity": {"type": "string", "enum": ["easy", "medium", "hard"]},
                    "scope_clear": {"type": "boolean"},
                    "severity": {"type": "string", "enum": ["critical", "high", "normal", "low"]},
                    "reason": {"type": "string"},
                    "belongs": {"type": "boolean"},
                    "linux": {"type": "boolean"},
                    "not_excluded": {"type": "boolean"},
                    "open": {"type": "boolean"},
                    "any_contributor": {"type": "boolean"},
                    "ai_ok": {"type": "boolean"},
                    "modest": {"type": "boolean"},
                    "validatable": {"type": "boolean"},
                },
                "required": ["number", "status", "kind", "lines", "name", "complexity", "scope_clear", "severity", "reason", "belongs", "linux", "not_excluded", "open", "any_contributor", "ai_ok", "modest", "validatable"],
            },
        }
    },
    "required": ["issues"],
}
# The tags file is written at most this often (flush).
SAVE_SECONDS = 120


class IssueTags:
    def __init__(self, repo_signals, github_account):
        # merge reads the repo's numbers, and how many pull requests of the user's (by their login) the repo merged.
        self.repo_signals = repo_signals
        self.github_account = github_account
        # The Repos list (repo_list.py), set by backend/shared.py: its Target repos are judged by their AI policy alone.
        self.repos = None
        self.path = DATA_DIR / "issue_tags.json"
        self.lock = threading.Lock()
        self.version = 0
        self.tags = {}
        if self.path.exists():
            self.tags = json.loads(self.path.read_text())
        # Changed since the file was written, and when it was (flush).
        self.dirty = False
        self.saved_at = 0.0
        # What the last read of each issue found of other people's open pull requests tied to it (see the top of this
        # file), "owner/name#n by login": backend/issues_api.py tells an agent with a job on it of each one. In memory only.
        self.open_prs = {}

    def save(self) -> None:
        """Called with the lock held, after every change: flush() writes it to disk later (see the top of this file)."""
        self.version += 1
        self.dirty = True

    def flush(self, now: bool = False) -> None:
        """Write the tags to disk when they changed and SAVE_SECONDS went by since the last write, or at once with now
        (the backend stopping). In a thread when it can: the whole file is written."""
        with self.lock:
            if not self.dirty or (not now and time.monotonic() - self.saved_at < SAVE_SECONDS):
                return
            self.dirty = False
            self.saved_at = time.monotonic()
            # A new dict of the same tags: they are replaced whole, never changed (see the top of this file).
            tags = dict(self.tags)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        # Write, then rename: a crash never leaves half a file.
        temporary = self.path.with_name(self.path.name + ".tmp")
        temporary.write_text(json.dumps(tags))
        temporary.replace(self.path)

    def all(self) -> dict:
        """Every issue's tags, by id. A new dict, but the tags in it are the store's own: read them, never change one."""
        with self.lock:
            return dict(self.tags)

    def forget_closed(self, repo: str, open_ids: list[str], keep: list[str]) -> None:
        """Drops the tags of repo's issues that aren't in open_ids (its open issues, as GitHub just said) nor in keep
        (the Issues list's)."""
        prefix = repo.lower() + "#"
        wanted = set(issue_id.lower() for issue_id in open_ids + keep)
        with self.lock:
            gone = [issue_id for issue_id in self.tags if issue_id.lower().startswith(prefix) and issue_id.lower() not in wanted]
            for issue_id in gone:
                del self.tags[issue_id]
            if gone:
                self.save()

    def forget_repos(self, repos: list[str], keep: list[str]) -> None:
        """Drops the tags of every repo not in repos (Repos' list), but the issues in keep (the Issues list's)."""
        names = set(name.lower() for name in repos)
        wanted = set(issue_id.lower() for issue_id in keep)
        with self.lock:
            gone = [issue_id for issue_id in self.tags if issue_id.split("#")[0].lower() not in names and issue_id.lower() not in wanted]
            for issue_id in gone:
                del self.tags[issue_id]
            if gone:
                self.save()

    async def tag(self, ids: list[str], force: bool = False) -> list[str]:
        """Tag these issues ("owner/name#n", any repos) and keep the tags. Returns the ids tagged. With force nothing
        from before is kept: every answer is Claude's new one.

        By repo, BATCH at a time, AT_ONCE batches at the same time; each batch is kept as soon as it is done.
        An issue is left out of the result when its batch failed (GitHub or Claude), it is gone, or Claude skipped it.
        """
        # {"owner/name": [number, ...]}
        by_repo = {}
        for issue_id in ids:
            name = issue_id.split("#")[0]
            if name not in by_repo:
                by_repo[name] = []
            by_repo[name].append(int(issue_id.split("#")[1]))
        batches = []
        for name, numbers in by_repo.items():
            for start in range(0, len(numbers), BATCH):
                batches.append((name, numbers[start:start + BATCH]))

        tagged = []
        for start in range(0, len(batches), AT_ONCE):
            group = batches[start:start + AT_ONCE]
            results = await asyncio.gather(*[self.tag_batch(name, numbers, force) for name, numbers in group], return_exceptions=True)
            for result in results:
                if not isinstance(result, Exception):
                    tagged.extend(result)
        return tagged

    async def tag_batch(self, full_name: str, numbers: list[int], force: bool = False) -> list[str]:
        """Tag some issues of one repo ("owner/name", at most BATCH numbers) and keep the tags. Returns the ids tagged.

        Raises httpx.HTTPError or ValueError when GitHub fails, JudgeError when Claude gives no usable answer
        (the Claude runs done before it are kept).
        """
        owner = full_name.split("/")[0]
        repo = full_name.split("/")[1]
        login = self.github_account.status().get("login")
        data = await asyncio.to_thread(get_issues_for_tags, owner, repo, numbers, login)
        now = datetime.now(UTC).isoformat()
        # The user's merged pull requests here: none known without a GitHub account.
        merged = data["yourMerged"] or 0
        # Why the repo doesn't merge outsiders' pull requests, "" when it does or its numbers aren't in yet.
        closed = ""
        # A repo in Target is one the user picked to take on: only its AI policy keeps it closed.
        target = []
        if self.repos is not None:
            target = [name.lower() for name in self.repos.target()]
        signals = self.repo_signals.get(full_name)
        if signals is not None:
            # A repo already in the list counts as open unless it says otherwise in writing (the newcomer verdict,
            # repo_signals.py): its numbers decided whether it got in (Explore), not what is taken there now. And one
            # that merged a PR of ours is open to us, whatever it says about newcomers.
            if signals["ai_policy"]["tag"] == "no_ai":
                closed = "the project doesn't accept AI-made contributions"
            elif full_name.lower() in target or merged > 0:
                closed = ""
            elif (signals.get("newcomer_verdict") or {}).get("verdict") == "closed":
                closed = "the project's own rules say it doesn't take outside contributors' pull requests"
        found = {}
        texts = []
        updated = {}
        # {number: (checks, kind, lines)}: read before and unchanged since, so those stay.
        kept = {}
        # {number: label}: a label that says it still waits for the maintainers' triage or approval.
        triage = {}
        # The ones someone else opened less than FRESH_HOURS ago (GitHub's times compare as text).
        fresh = []
        fresh_since = (datetime.now(UTC) - timedelta(hours=FRESH_HOURS)).strftime("%Y-%m-%dT%H:%M:%SZ")
        for number in numbers:
            issue = data.get(f"i{number}")
            if issue is None:
                continue
            issue_id = f"{full_name}#{number}"
            # Someone else has it on GitHub: no need to ask. Assigned only to the user is theirs: Claude reads it.
            assignees = [user["login"] for user in issue["assignees"]["nodes"]]
            others = [name for name in assignees if login is None or name.lower() != login.lower()]
            reason = ""
            if others:
                reason = f"Assigned on GitHub to {', '.join(others)}."
            # Or someone else's open pull request says it closes it, and isn't abandoned: no second fix.
            recent = (datetime.now(UTC) - timedelta(days=TAKEN_PR_DAYS)).strftime("%Y-%m-%dT%H:%M:%SZ")
            for pull in issue["closedByPullRequestsReferences"]["nodes"]:
                pull_author = pull["author"]["login"] if pull["author"] else "ghost"
                if reason or pull["state"] != "OPEN" or pull["updatedAt"] < recent:
                    continue
                if login is None or pull_author.lower() != login.lower():
                    reason = f"Open pull request #{pull['number']} by {pull_author} says it closes it."
            # Every open pull request of someone else's tied to it, not abandoned: the ones that say they close it, and the
            # ones that only mention it, were linked to it by hand or have a commit that mentions it. An agent with a job on
            # it hears of each at once, also while the issue stays free (DeskcommCRM#4511 only said "Refs #4495", and our
            # agent ran five more hours of checks on a fix nobody wanted).
            tied = list(issue["closedByPullRequestsReferences"]["nodes"])
            for event in issue["timelineItems"]["nodes"]:
                if event["__typename"] == "ReferencedEvent" and event["commit"] is not None:
                    tied += event["commit"]["associatedPullRequests"]["nodes"]
                    continue
                pull = event.get("source") or event.get("subject")
                if pull is not None and pull.get("__typename") == "PullRequest":
                    tied.append(pull)
            prs = []
            for pull in tied:
                pull_author = pull["author"]["login"] if pull["author"] else "ghost"
                where = f"{pull['repository']['nameWithOwner']}#{pull['number']} by {pull_author}"
                if where in prs or pull["state"] != "OPEN" or pull["updatedAt"] < recent:
                    continue
                if login is None or pull_author.lower() != login.lower():
                    prs.append(where)
            with self.lock:
                self.open_prs[issue_id] = prs
            if reason:
                found[issue_id] = {
                    "status": "assigned",
                    "merge": "claimed",
                    "checks": None,
                    "kind": None,
                    "lines": None,
                    "name": None,
                    "name_version": NAME_VERSION,
                    "rules_version": RULES_VERSION,
                    "complexity": None,
                    "scope_clear": None,
                    "severity": None,
                    "reason": reason,
                    "updated_at": issue["updatedAt"],
                    "judged_at": now,
                }
                continue
            updated[number] = issue["updatedAt"]

            author = issue["author"]["login"] if issue["author"] else "ghost"
            labels = ", ".join(label["name"] for label in issue["labels"]["nodes"]) or "none"
            for label in issue["labels"]["nodes"]:
                if TRIAGE.search(label["name"]):
                    triage[number] = label["name"]
            if issue["createdAt"] > fresh_since and (login is None or author.lower() != login.lower()):
                fresh.append(number)
            body = TEMPLATE_HINT.sub("", issue["body"] or "").strip()
            body = re.sub(r"\n\s*\n+", "\n\n", body)
            text = f"=== #{number}: {issue['title']} ===\nOpened {issue['createdAt'][:10]} by {author} ({issue['authorAssociation']}). Labels: {labels}.\n"
            if issue["state"] != "OPEN":
                text += "It is closed.\n"

            # Every pull request tied to it, once each: the ones that say they close it, then the ones that mention it,
            # were linked to it by hand, or have a commit that mentions it (a squash merge's "(#822)"). By repo and
            # number: a PR in another repo can mention it too. A commit with no pull request (pushed straight to a
            # branch) is listed on its own.
            pulls = {}
            commits = []
            for pull in issue["closedByPullRequestsReferences"]["nodes"]:
                pulls[(pull["repository"]["nameWithOwner"], pull["number"])] = (pull, "says it closes it")
            for event in issue["timelineItems"]["nodes"]:
                if event["__typename"] == "ReferencedEvent":
                    if event["commit"] is None:
                        continue
                    if not event["commit"]["associatedPullRequests"]["nodes"]:
                        commits.append(event)
                        continue
                    pull = event["commit"]["associatedPullRequests"]["nodes"][0]
                    how = f"has a commit that mentions it (\"{event['commit']['messageHeadline']}\")"
                else:
                    pull = event.get("source") or event.get("subject")
                    if pull is None or pull["__typename"] != "PullRequest":
                        continue
                    how = "mentions it"
                    if event["__typename"] == "ConnectedEvent":
                        how = "was linked to it"
                if (pull["repository"]["nameWithOwner"], pull["number"]) not in pulls:
                    pulls[(pull["repository"]["nameWithOwner"], pull["number"])] = (pull, how)
            # Then the ones that name its number in their text but that GitHub didn't tie to it (search.py): a merged one
            # may have done it (WeKnora#4655 said "Closes #4652", was merged and never tied), but most name the number for
            # something else.
            for pull in data["named"].get(number, []):
                if (pull["repository"]["nameWithOwner"], pull["number"]) not in pulls:
                    how = "names its number in its text, but GitHub didn't tie it to the issue (count it only when its title and description show it is about this issue)"
                    pulls[(pull["repository"]["nameWithOwner"], pull["number"])] = (pull, how)
            if not pulls and not commits:
                text += "No pull request or commit is tied to it.\n"
            for event in commits:
                where = ""
                if event["commitRepository"]["nameWithOwner"] != full_name:
                    where = f" in {event['commitRepository']['nameWithOwner']}"
                text += f"Commit {event['commit']['abbreviatedOid']}{where} mentions it, {event['createdAt'][:10]}: \"{event['commit']['messageHeadline']}\"\n"
            for (pull_repo, pull_number), (pull, how) in pulls.items():
                where = f"#{pull_number}"
                if pull_repo != full_name:
                    where = f"{pull_repo}#{pull_number}"
                pull_author = pull["author"]["login"] if pull["author"] else "ghost"
                text += f"Pull request {where} (\"{pull['title']}\") by {pull_author} {how}: opened {pull['createdAt'][:10]}, "
                if pull["state"] == "OPEN":
                    text += f"still open, last updated {pull['updatedAt'][:10]}."
                elif pull["state"] == "MERGED":
                    text += f"merged {(pull['closedAt'] or '')[:10]}."
                else:
                    text += f"closed without merging {(pull['closedAt'] or '')[:10]}."
                # A named one's description (only those come with it): whether it is about this issue, and what it did.
                if pull.get("body") is not None:
                    words = " ".join(TEMPLATE_HINT.sub("", pull["body"]).split())
                    text += f" Its description starts: {words[:PULL_BODY_CHARS]}"
                for comment in pull["comments"]["nodes"]:
                    commenter = comment["author"]["login"] if comment["author"] else "ghost"
                    words = " ".join(comment["body"].split())
                    text += f" Its last comment, by {commenter} ({comment['authorAssociation']}): {words[:PULL_COMMENT_CHARS]}"
                text += "\n"
            # The pull requests and issues its description mentions (#723) and not listed above: one still open that it
            # builds on (a follow-up from its review, a change to code only that pull request adds, the work of another
            # issue that isn't done yet) makes it waiting.
            said = []
            # mention, not found: found is the tags of the ones assigned on GitHub, kept below.
            for mention in MENTION.findall(issue["body"] or ""):
                pull = data["mentioned"].get(int(mention))
                if pull is None or int(mention) in said or int(mention) == number or (full_name, int(mention)) in pulls:
                    continue
                said.append(int(mention))
                if pull["__typename"] == "Issue":
                    state = "still open"
                    if pull["state"] == "CLOSED":
                        state = "closed"
                    for closing in pull["closedByPullRequestsReferences"]["nodes"]:
                        closing_author = closing["author"]["login"] if closing["author"] else "ghost"
                        if closing["state"] == "OPEN":
                            state += f", and pull request #{closing['number']} by {closing_author} that would close it is still open, not merged"
                    text += f"Its description mentions issue #{mention} (\"{pull['title']}\"): {state}.\n"
                    continue
                state = "still open, not merged"
                if pull["state"] == "MERGED":
                    state = "merged"
                elif pull["state"] == "CLOSED":
                    state = "closed without merging"
                text += f"Its description mentions pull request #{mention} (\"{pull['title']}\"): {state}.\n"
            # The pull requests its comments name (#723, or their link) and not listed above: a maintainer or the project's
            # triage bot names the open one that fixes it there, often one that never links the issue (it was given out
            # while the triage bot's comment said to complete another person's pull request).
            link = re.compile(rf"github\.com/{re.escape(full_name)}/(?:pull|issues)/(\d+)", re.IGNORECASE)
            for comment in issue["earliest"]["nodes"] + issue["latest"]["nodes"]:
                commenter = comment["author"]["login"] if comment["author"] else "ghost"
                for mention in MENTION.findall(comment["body"]) + link.findall(comment["body"]):
                    pull = data["mentioned"].get(int(mention))
                    if pull is None or pull["__typename"] != "PullRequest" or int(mention) in said or int(mention) == number:
                        continue
                    if (full_name, int(mention)) in pulls:
                        continue
                    said.append(int(mention))
                    pull_author = (pull.get("author") or {}).get("login", "ghost")
                    state = f"still open, last updated {(pull.get('updatedAt') or '')[:10]}"
                    if pull["state"] == "MERGED":
                        state = "merged"
                    elif pull["state"] == "CLOSED":
                        state = "closed without merging"
                    text += f"A comment by {commenter} names pull request #{mention} (\"{pull['title']}\") by {pull_author}: {state}.\n"
            text += "\n" + (body[:BODY_CHARS] if body else "(no description)")
            # The template's part about the author fixing it, when the cut left it out.
            if len(body) > BODY_CHARS:
                text += " […cut]"
                lines = body.splitlines()
                for index, line in enumerate(lines):
                    if WILLING.search(line):
                        text += "\n\nFrom the rest of the template:\n" + "\n".join(lines[index:index + 4])
                # And its end, where the author said they send the fix themselves ("PR to follow."): someone is on it. It was
                # cut off, and the issue went to our agent as free.
                text += "\n\nIts end:\n" + body[max(BODY_CHARS, len(body) - BODY_END_CHARS):]

            # Every comment up to 30; past that the first 5 and the last 30, and how many were left out between them.
            latest = issue["latest"]["nodes"]
            total = issue["latest"]["totalCount"]
            skipped = total - len(latest)
            earliest = issue["earliest"]["nodes"][:skipped]
            if total == 0:
                text += "\n\nNo comments."
            elif skipped == 0:
                text += f"\n\nAll {total} comments:"
            else:
                text += f"\n\n{total} comments, the first {len(earliest)} and the last {len(latest)}:"
            for index, comment in enumerate(earliest + latest):
                if index == len(earliest) and skipped > len(earliest):
                    text += f"\n[… {skipped - len(earliest)} comments left out here …]"
                commenter = "ghost"
                limit = COMMENT_CHARS
                if comment["author"] is not None:
                    commenter = comment["author"]["login"]
                    if comment["author"]["__typename"] == "Bot":
                        commenter += ", a bot"
                        limit = BOT_CHARS
                words = TEMPLATE_HINT.sub("", comment["body"]).strip()
                # Too long: its start and its end, where a conclusion often is (oh-my-pi#17037's triage note ended
                # with "Not implementing until a maintainer accepts the direction").
                if len(words) > limit:
                    words = words[:limit * 2 // 3] + " […] " + words[-(limit // 3):]
                text += f"\n--- {commenter} ({comment['authorAssociation']}), {comment['createdAt'][:10]}:\n{words}"

            # Read before by the rules: its checks and kind stay while nothing changed on GitHub, so the merge doesn't
            # flip between reads. Only the checks still in CHECKS: the ones from before merge are gone. Not when forced,
            # nor when the rules changed since (RULES_VERSION): the questions may ask more now (a fix in an image built
            # elsewhere doesn't belong, bambuddy#3524), and an old answer would keep the old mistake.
            with self.lock:
                before = self.tags.get(issue_id)
            if before is not None and before.get("checks") and not force and before.get("rules_version") == RULES_VERSION:
                old = {}
                for key, question in CHECKS:
                    if key in before["checks"]:
                        old[key] = before["checks"][key]
                answers = ", ".join(f"{key} {'yes' if value else 'no'}" for key, value in old.items())
                answers += f"; kind {before['kind']}"
                if before.get("lines") is not None:
                    answers += f"; lines {before['lines']}"
                if before["updated_at"] == issue["updatedAt"]:
                    kept[number] = (old, before["kind"], before.get("lines"))
                    text += f"\n\nRead before: {answers}. Nothing changed since: give the same answers."
                else:
                    text += f"\n\nRead before: {answers}. It changed since: keep those answers unless what is new shows otherwise."
            texts.append(text)

        # As many issues per Claude run as fit in CHARS_PER_RUN.
        runs = []
        run = []
        size = 0
        for text in texts:
            if run and size + len(text) > CHARS_PER_RUN:
                runs.append(run)
                run = []
                size = 0
            run.append(text)
            size += len(text)
        if run:
            runs.append(run)

        # The ones assigned on GitHub are kept at once, each run's answers as soon as they come.
        with self.lock:
            self.tags.update(found)
            self.save()
        language = data["primaryLanguage"]["name"] if data["primaryLanguage"] else "an unknown language"
        # Whose work doesn't count as someone else being on it.
        yours = ""
        if login is not None:
            yours = (
                f"We work for the GitHub user {login}. Their own claims, assignment and pull requests (and ours, made as them) "
                "never count as someone being on it: status is about other people only, so an issue only they are on is free.\n"
            )
        # What the user excludes, for the not_excluded check: theirs, in the data, never in the code.
        exclude = ""
        profile_path = DATA_DIR / "explore_profile.json"
        if profile_path.exists():
            exclude = json.loads(profile_path.read_text()).get("exclude", "")
        for run in runs:
            prompt = (
                f"Below are {len(run)} issues of the GitHub project {data['nameWithOwner']} ({data['stargazerCount']} stars, "
                f"written in {language}): {data['description'] or 'no description'}\n"
                f"Today is {now[:10]}.\n\n"
                "Tag each one for a capable programmer who is new to the project and is looking for an issue to fix. "
                "Read each issue's comments to the end before deciding: they often change the answer.\n\n"
                "status: who may take it. " + yours + "Weigh everything together: the labels ('good first issue', 'help wanted' and the like "
                "invite outside contributors, but they are a hint, not the answer); who opened it; what the issue template says "
                "about the author fixing it themselves (a checked 'I am willing to submit a PR' or a 'Yes' there means the author "
                "means to do it); what the comments say (someone asking to take it or saying they are on it, a maintainer handing "
                "it out or turning people down, a pull request mentioned, a maintainer saying it isn't wanted); and the "
                "pull requests tied to it, listed under the issue with their state and last comment.\n"
                "- assigned: someone else is on it: the author said they will fix it or send the pull request themselves (also when "
                "they wait for a maintainer to confirm first, or say they will /claim it then), a commenter claimed it and was not "
                "turned down, a maintainer gave it to someone, a label says someone is working on it (in progress, WIP, claimed, the "
                "project's own bot's active or working label), or one of its pull requests is open and alive. A claim in the comments holds for "
                "about two months even with no pull request yet, unless that person gave up or a maintainer opened it to others; "
                "an open pull request untouched for months doesn't count, unless a maintainer or the project's triage bot points to "
                "it as the way to fix this issue. An open pull request a comment names as its fix or the way to fix it (listed "
                "under the issue: 'complete #n', 'fixed by #n', 'resolve the conflicts in #n first'), even one that never links "
                "the issue, is someone on it too.\n"
                "  A fix posted in the issue's description or in a comment counts too, even with no pull request of theirs tied "
                "to the issue: a branch or commit in someone's fork, a patch, the whole change or its test pasted ('my account is "
                "blocked', 'happy for a maintainer to open a PR from it'). Someone did the work, and a newcomer shouldn't build on it or race it: assigned, like a "
                "claim, unless a maintainer turned that fix down.\n"
                "  So does a problem found in code that only someone else's open pull request or unmerged feature branch has: "
                "a review or QA finding on that pull request, an issue whose environment or version is that branch or pull "
                "request, or one that pull request's comments name as its to-do. The fix belongs in that pull request, by its "
                "author, and the default branch has nothing to fix: assigned, until that pull request is merged.\n"
                "  A pull request closed without merging ends its author's claim: read its last comment for why (for example "
                "closed under the project's AI policy, or the approach was turned down) and say so in the reason when it matters. "
                "Never say that no pull request came when the issue lists one.\n"
                "- free: nobody is on it and a newcomer could start now: it is a real, accepted problem or a wanted change, the "
                "outcome wanted is clear, and nothing waits on the maintainers.\n"
                "  A feature request (new behavior or an improvement) is wanted only when a maintainer showed it: one of them "
                "(OWNER, MEMBER or COLLABORATOR) opened it, said yes to it in a comment, or labeled it as invited or accepted "
                "(help wanted, good first issue, accepted, planned and the like). A label the issue template puts on by itself "
                "('feature request', 'enhancement') doesn't count, and neither do other users asking for it or thumbs up. A bug "
                "that clearly happens needs no such yes.\n"
                "- waiting: nobody is on it, but it isn't ready to pick up: it needs a maintainer's decision or a design, more "
                "information or a reproduction, or the maintainers keep it for themselves. So is one that still waits for "
                "the maintainers' triage or approval (a label like 'status: needs triage', a bot or maintainer saying not to "
                "open a pull request until then), even when a maintainer opened it. So is one that builds on a pull request "
                "that is still open (a follow-up from that pull request's review, or a change to code only it adds; the ones "
                "its description mentions are listed under it with their state): it waits until that one is merged. So is one "
                "that builds on another issue that is still open (it says it reuses, extends or follows the work of that "
                "issue, listed under it with the pull requests that would close it): it waits until that work is merged. And one "
                "where a maintainer, a collaborator or the project's triage bot left questions for the maintainers or said to "
                "wait for their go-ahead before anyone implements it, until a maintainer answered. A feature request no "
                "maintainer has said yes to is waiting, however clear it is and however long it has sat.\n"
                "  So is one whose fix needs a release that isn't out yet, of a dependency or the upstream project it builds on "
                "(the change is merged there, but the version this project uses doesn't have it): it waits for that release. So "
                "is a maintainer's or core developer's follow-up to their own work still in progress (their open pull request or "
                "branch reworks the same code), and one that leaves the approach open between options for the maintainers to "
                "pick. And a fresh one a maintainer opened only days ago as their own planned work, with nothing inviting others "
                "to take it (no label like help wanted, no call for contributors): a project's lead often opens issues as their "
                "own to-do and takes them within days.\n"
                "- fixed: it is open, but a merged pull request or a commit on the default branch already does what it asks, "
                "and it only needs closing. GitHub leaves an issue open when the pull request said \"Addresses #n\" or "
                "\"Part of #n\" instead of \"Fixes #n\", or when it didn't tie the pull request to the issue at all, so read "
                "the merged pull requests and commits listed under it, also the ones that only name its number, and judge by "
                "what they did: when one did only part of what it asks, it isn't fixed. A pull request closed because the fix "
                "was already in (its last comment says redundant, already on main, superseded) points at the merged ones that "
                "did it: when those, listed under it, cover what it asks, it is fixed.\n\n"
                f"The checks, for whether a pull request from us would get merged. {SANDBOX} Answer each one yes (true) or no "
                "(false) on its own, from what the issue and its comments say; when it is unclear, answer no.\n"
                + "".join(f"- {key}: {question.replace('{exclude}', exclude or 'nothing')}\n" for key, question in CHECKS)
                + "\n"
                "kind: bug, feature (new behavior or an improvement), docs, or question (a support question, nothing to fix).\n\n"
                "lines: a rough guess of how many lines the fix's pull request changes: the lines added and removed together, "
                "as GitHub counts them, its tests included. 0 when there is nothing to change.\n\n"
                "name: the issue's short name on a board card, one line: what has to be done to close it, as a short command "
                "that starts with a verb (Fix, Add, Update, Remove, Speed up, ...), in a few plain words, at most 6. No 'Bug:' or "
                "'Feat:' in front, no issue number, no file or function names, no quotes, no period. Use general software words "
                "any engineer understands without knowing this project: say what kind of thing it is (crash, button, table view, "
                "API, config, CLI command, login, retry, docs, ...), never the project's own names for its features, components, "
                "modes or products, nor the names of the services it talks to. Like these:\n"
                + "".join(f"- {example}\n" for example in NAME_EXAMPLES)
                + "\n"
                "complexity: how hard the fix is for a capable programmer new to the project. easy: a small, local change "
                "with an obvious approach. medium: several places to change, or some digging to find the cause. hard: a deep "
                "cause, a tricky design, or a lot to learn about the project first.\n\n"
                "scope_clear: is it clear what to change and what done looks like (expected behavior, steps to reproduce for "
                "a bug, the wanted outcome for a feature)? No when it is vague, open-ended, or still being argued about.\n\n"
                "severity: how much it hurts the project's users, from what the issue and its comments show. critical: a "
                "crash, hang, data loss or corruption, a security hole, or a regression (it worked in an earlier release). "
                "high: a main feature broken or giving wrong results, with no easy way around it. normal: a bug with a "
                "workaround or in a side feature, or a small improvement. low: polish: wording, looks, typos, docs, a nicer "
                "message. A priority or severity label the maintainers put on it outweighs your own guess (P0 is critical, "
                "P1 high, P2 normal, P3 low, and the like).\n\n"
                "reason: one short, plain sentence on why it has that status, at most 160 characters (no file or function "
                "names).\n\n"
                "Answer for every issue, by its number.\n\n" + "\n\n".join(run)
            )
            answer = await judge(prompt, SCHEMA, EFFORT, "issue_tags")
            answered = {}
            for item in answer["issues"]:
                # Only the issues asked about.
                if item["number"] not in updated:
                    continue
                reason = item["reason"].strip()
                if len(reason) > REASON_CHARS:
                    reason = reason[:REASON_CHARS - 1].rstrip() + "…"
                checks = {}
                for key, question in CHECKS:
                    checks[key] = item[key]
                kind = item["kind"]
                lines = max(item["lines"], 0)
                # The short name: one line, no period at the end, cut to NAME_CHARS. Once given it stays, unless forced.
                name = " ".join(item["name"].split()).rstrip(".")
                if len(name) > NAME_CHARS:
                    name = name[:NAME_CHARS - 1].rstrip() + "…"
                before = self.tags.get(f"{full_name}#{item['number']}")
                if before is not None and before.get("name") and before.get("name_version") == NAME_VERSION and not force:
                    name = before["name"]
                # Complexity and whether the scope is clear stay while the issue hasn't changed, unless forced.
                complexity = item["complexity"]
                scope_clear = item["scope_clear"]
                unchanged = before is not None and not force and before["updated_at"] == updated[item["number"]]
                if unchanged and before.get("complexity"):
                    complexity = before["complexity"]
                if unchanged and before.get("scope_clear") is not None:
                    scope_clear = before["scope_clear"]
                severity = item.get("severity")
                if unchanged and before.get("severity"):
                    severity = before["severity"]
                if item["number"] in kept:
                    # The answers from before stay; a check added since (not among them) takes the new answer, and so
                    # do lines when there were none.
                    checks.update(kept[item["number"]][0])
                    kind = kept[item["number"]][1]
                    if kept[item["number"]][2] is not None:
                        lines = kept[item["number"]][2]
                # A label that says it still waits for the maintainers' triage or approval: waiting, whoever opened it.
                if item["status"] == "free" and item["number"] in triage:
                    item["status"] = "waiting"
                    reason = f"It still waits for the maintainers' triage or approval (its label {triage[item['number']]})."
                # Fresh: it waits until it is FRESH_HOURS old, and is read again then. A fresh one was fixed by its author,
                # a core developer or the project's bot within the hour, again and again, while our agent worked on it.
                elif item["status"] == "free" and item["number"] in fresh:
                    item["status"] = "waiting"
                    reason = (
                        f"Opened less than {FRESH_HOURS} hours ago: its author or the project's people often fix a fresh issue "
                        "themselves within hours, so it waits until then."
                    )
                # The merge by the rules (see the top of this file): the first that holds.
                merge = "likely"
                why = "nothing stands in the way"
                if item["status"] == "fixed":
                    merge = "fixed"
                    why = "a merged pull request or commit already does what it asks; it only needs closing"
                elif not checks["not_excluded"]:
                    merge = "out of scope"
                    why = "it is something you exclude"
                elif not checks["belongs"]:
                    merge = "out of scope"
                    why = "it isn't a pull request to this repo for its own users, or its fix lives outside this repo's code"
                elif not checks["linux"]:
                    merge = "out of scope"
                    why = "it can only be seen on Windows, macOS, a phone or other hardware, so we can't validate it in our Linux VM"
                elif item["status"] == "assigned":
                    merge = "claimed"
                    why = "someone else is on it"
                elif not checks["open"]:
                    merge = "maintainers only"
                    why = "the maintainers keep it for themselves"
                elif not checks["any_contributor"] and merged > 0:
                    # Kept for people with no merged pull request here, and the user has one: their bot asked us to give
                    # back two of three such issues our agents claimed at once (DeskcommCRM#4410, #4411, #4412).
                    merge = "maintainers only"
                    why = "it is kept for first-time contributors, and you already have a merged pull request in this repo"
                elif item["status"] == "waiting":
                    merge = "waiting"
                    why = "it isn't ready to pick up"
                elif closed != "":
                    merge = "no outside prs"
                    why = closed
                elif not checks["ai_ok"]:
                    merge = "no outside prs"
                    why = "its maintainers closed a pull request for it that looked AI-made, and ours would be too"
                elif not checks["modest"]:
                    merge = "large feature"
                    why = "a large new feature the maintainers would have to keep up"
                elif lines > BIG_LINES and merged == 0:
                    merge = "big change"
                    why = f"about {lines} lines, and you have no merged pull request in this repo yet"
                elif not checks["validatable"]:
                    merge = "can't validate"
                    why = "our agent can't prove the fix works in its VM"
                reason += f" Merge: {MERGE_LABEL[merge]}, {why}."
                answered[f"{full_name}#{item['number']}"] = {
                    "status": item["status"],
                    "merge": merge,
                    "checks": checks,
                    "kind": kind,
                    "lines": lines,
                    "name": name,
                    "name_version": NAME_VERSION,
                    "rules_version": RULES_VERSION,
                    "complexity": complexity,
                    "scope_clear": scope_clear,
                    "severity": severity,
                    "reason": reason,
                    "updated_at": updated[item["number"]],
                    "judged_at": datetime.now(UTC).isoformat(),
                }
            with self.lock:
                self.tags.update(answered)
                self.save()
            found.update(answered)
        return list(found)
