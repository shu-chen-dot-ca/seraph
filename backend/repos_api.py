"""The Repositories page's cards (frontend/src/RepositoryCards.tsx): the moves between Prioritized and Contributed, Add
to and Remove from Target, Delete (Add to Removed for a repo with PRs of yours), Add to Catalog, Target or Contributed
from Removed, Stop all on its issues in progress and Close all on its open PRs, the box over the cards that finds a repo
on GitHub (by owner too, picked from the owners it finds) and adds it to Target, the stars and contributors of repos
with no signals, and keeping the repos' signals fresh.

The list reaches the browser through /api/live (topic "repos"). The Automation fills it (backend/automation_api.py,
through Explore).

The signals (github_searcher/repo_signals.py) are read by keep_signals(), which the app runs in the background: a new
repo gets them within SIGNALS_CHECK_SECONDS, and keeps them. Signals kept from before the totals (commits, open, merged
and closed PRs, open issues) were counted get just those, with one small read each, those from before the anonymous
contributors were counted get that count again, and those from before the README's
language was checked get that, the README alone. Then every repo in the list is checked by the rules for one already
in (Explore's, with its numbers, are for letting one in): one whose AI policy says no AI, whose rules say in writing it
takes no outside PRs (not one that merged a PR of yours), that is archived, or has its issues off on GitHub goes to
Removed.
"""

import asyncio
import re
import time
from datetime import UTC, datetime

import httpx
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from backend.issues_api import auto_remove_issues
from backend.shared import agents, explore, github_account, issues, jobs, pr_tracking, repo_signals, repos
from github_searcher.github_account import SendError
from github_searcher.repo_signals import NEWCOMER_VERSION, NON_LATIN_SHARE, POLICY_VERSION
from github_searcher.repo_strategy import BAR, MATTER_BAR
from github_searcher.search import count_contributors, get_readme, get_repo_totals, get_repository
from github_searcher.token_balancer import BALANCER

router = APIRouter(prefix="/api")

# The job statuses of an issue in progress, as the page counts them (RepositoryCards.tsx OPEN_JOB).
OPEN_JOB = ["queued", "working", "waiting_on_user", "waiting_on_maintainers"]
SIGNALS_CHECK_SECONDS = 10
SIGNALS_RETRY_SECONDS = 60 * 60
# Repos whose signals are fetched at the same time in a full round.
SIGNALS_AT_ONCE = 4
# The boxes over the cards: a GitHub link to a repo ("https://github.com/owner/name/tree/main", "git@github.com:owner/name.git"),
# or its owner/name; a link to an owner; how many repos a search shows, and an owner's; and how long an owner's are kept,
# so its Repository box filters them as you type without asking GitHub again (OWNER_REPOS: by owner in lower case, when
# asked and the repos).
REPO_LINK = re.compile(r"github\.com[/:]([\w.-]+)/([\w.-]+)")
REPO_NAME = re.compile(r"^([\w.-]+)/([\w.-]+)$")
OWNER_LINK = re.compile(r"github\.com/([\w.-]+)")
FIND_RESULTS = 6
OWNERS_RESULTS = 10
OWNER_RESULTS = 100
OWNER_CACHE_SECONDS = 60
OWNER_REPOS = {}
# The stars and contributors of each repo the page asked about, by name in lower case, read once and kept as long as
# the backend runs (like a listed repo's, never read again): repos with no signals (repo_signals.py), the ones the boxes
# found and cards made from PRs alone.
REPO_COUNTS = {}


class MoveRequest(BaseModel):
    name: str
    to: str


class RepoRequest(BaseModel):
    name: str


class NamesRequest(BaseModel):
    names: list[str]


@router.post("/repos/move")
def move_repo(body: MoveRequest) -> dict:
    """Move to Prioritized or Contributed (its ⋯, or a drag), or Add to or Remove from Target, on the Repositories page:
    to "prioritized" or "target" puts the repo in that list (repo_list.py; Target from now, also again for a rejected
    one), to "contributed" takes it out of Prioritized, to "catalog" out of Target. Besides, the page moves one on from
    Target by its PRs (merged, or closed without a merge). Any name, also a repo with PRs of yours that isn't in the list:
    the page has a card for it too."""
    if body.to == "prioritized":
        repos.set_prioritized([body.name], True)
    elif body.to == "contributed":
        repos.set_prioritized([body.name], False)
    elif body.to == "target":
        repos.set_target([body.name], True)
    elif body.to == "catalog":
        repos.set_target([body.name], False)
    else:
        raise HTTPException(status_code=400, detail="A repo moves to prioritized, contributed, target or catalog.")
    return {"prioritized": repos.prioritized(), "target": repos.target()}


@router.post("/repos/restore")
def restore_repo(body: MoveRequest) -> dict:
    """Add to Catalog or Add to Target (none of your PRs there merged), or Add to Contributed (some merged), in the ⋯ of a
    card in Removed on the Repositories page: the repo leaves Removed with another chance (repo_list.py restored), so
    only its PRs closed without a merge from now on send it back there. Any name, also a repo with PRs of yours that
    isn't in the list."""
    if body.to not in ["catalog", "target", "contributed"]:
        raise HTTPException(status_code=400, detail="A repo goes back to catalog, target or contributed.")
    repos.restore([body.name])
    repos.set_target([body.name], body.to == "target")
    repos.set_prioritized([body.name], False)
    return {"restored": body.name}


@router.get("/repos/owners")
def find_owners(q: str) -> dict:
    """The Owner box over the Repositories cards, as you type: the GitHub accounts (people and organizations) whose login
    has the text in it, the one that is exactly the text first, then the most followed, the first OWNERS_RESULTS
    ("NVIDIA": NVIDIA, NVIDIA-NeMo, ...).
    {"items": [{"login", "type": "User" | "Organization"}, ...]}."""
    params = {"q": f"{q.strip()} in:login", "sort": "followers", "order": "desc", "per_page": OWNERS_RESULTS}
    response = BALANCER.request("GET", "https://api.github.com/search/users", params=params)
    # 422: GitHub can't search for that text.
    if response.status_code == 422:
        return {"items": []}
    if response.status_code != 200:
        raise HTTPException(status_code=502, detail=f"GitHub search answered {response.status_code}.")
    items = []
    for account in response.json()["items"]:
        items.append({"login": account["login"], "type": account["type"]})
    items.sort(key=lambda item: item["login"].lower() != q.strip().lower())
    return {"items": items}


@router.get("/repos/find")
def find_repos(q: str = "", owner: str = "") -> dict:
    """The Owner / Repository boxes over the Repositories cards, as you type. A GitHub link to a repo, or its owner/name,
    in Repository (q) finds that one repo. With an Owner (its name, or a link to it): its repos, the OWNER_RESULTS with
    the most stars, only those whose name has the Repository text in it (or else its repo of that exact name). Without:
    the Repository text searches GitHub's repositories (an owner/name that isn't one yet too), best match first, the first
    FIND_RESULTS. {"items": [{"full_name", "description", "stars"}, ...]}."""
    text = q.strip()
    link = REPO_LINK.search(text) or REPO_NAME.match(text)
    if link is not None:
        try:
            repo = get_repository(link.group(1), link.group(2).removesuffix(".git"))
        except httpx.HTTPStatusError:
            repo = None
        if repo is not None:
            return {"items": [{"full_name": repo["full_name"], "description": repo["description"] or "", "stars": repo["stargazers_count"]}]}
    # A link to no repo finds nothing.
    if "github.com" in text:
        return {"items": []}
    owner = owner.strip()
    owner_link = OWNER_LINK.search(owner)
    if owner_link is not None:
        owner = owner_link.group(1)
    if owner == "":
        params = {"q": text, "per_page": FIND_RESULTS}
    else:
        params = {"q": f"user:{owner}", "sort": "stars", "order": "desc", "per_page": OWNER_RESULTS}
    cached = OWNER_REPOS.get(owner.lower())
    if owner != "" and cached is not None and time.monotonic() - cached[0] < OWNER_CACHE_SECONDS:
        items = cached[1]
    else:
        response = BALANCER.request("GET", "https://api.github.com/search/repositories", params=params)
        # 422: GitHub can't search for that text, or there is no such owner.
        if response.status_code == 422:
            return {"items": []}
        if response.status_code != 200:
            raise HTTPException(status_code=502, detail=f"GitHub search answered {response.status_code}.")
        items = []
        for repo in response.json()["items"]:
            items.append({"full_name": repo["full_name"], "description": repo["description"] or "", "stars": repo["stargazers_count"]})
        if owner != "":
            OWNER_REPOS[owner.lower()] = (time.monotonic(), items)
    if owner == "":
        return {"items": items}
    matching = [item for item in items if text.lower() in item["full_name"].split("/")[1].lower()]
    if matching or text == "":
        return {"items": matching}
    # Not among its repos with the most stars: its repo of that exact name.
    try:
        repo = get_repository(owner, text)
    except httpx.HTTPStatusError:
        return {"items": []}
    return {"items": [{"full_name": repo["full_name"], "description": repo["description"] or "", "stars": repo["stargazers_count"]}]}


@router.post("/repos/counts")
async def repo_counts(body: NamesRequest) -> dict:
    """The stars and contributors (the number on its GitHub page) of each of these repos (owner/name): from its signals
    when it has them, else REPO_COUNTS, else asked of GitHub now, all at once. {name in lower case: {"stars",
    "contributors"}}, each None when not known: GitHub won't count the contributors (a huge history), or the read failed
    (then not kept: asked again next time)."""
    signals = {name.lower(): each for name, each in repo_signals.all().items()}
    answer = {}
    asking = []
    for name in body.names:
        key = name.lower()
        if key in signals:
            answer[key] = {"stars": signals[key].get("stars"), "contributors": signals[key].get("contributors_total")}
        elif key in REPO_COUNTS:
            answer[key] = REPO_COUNTS[key]
        else:
            asking.append(key)
    # Each repo's read, then each one's count, at the same time.
    calls = [asyncio.to_thread(get_repository, *key.split("/", 1)) for key in asking]
    calls += [asyncio.to_thread(count_contributors, *key.split("/", 1)) for key in asking]
    results = await asyncio.gather(*calls, return_exceptions=True)
    for index, key in enumerate(asking):
        repo = results[index]
        people = results[len(asking) + index]
        counts = {"stars": None, "contributors": None}
        if not isinstance(repo, Exception):
            counts["stars"] = repo["stargazers_count"]
        if not isinstance(people, Exception):
            counts["contributors"] = people
        if not isinstance(repo, Exception) and not isinstance(people, Exception):
            REPO_COUNTS[key] = counts
        answer[key] = counts
    return answer


@router.post("/repos/add_target")
def add_target(body: RepoRequest) -> dict:
    """A click on a repo the box over the Repositories cards found: it goes in the Repos list (repo_list.py, added by
    you; its signals come with keep_signals) if it isn't there yet, and in Target from now. One in Removed leaves it,
    with another chance (repo_list.py restored). Its automation comes on with the next round of Add issues
    (backend/repo_automation_api.py keep_adding): a repo in Target always gets worked."""
    owner, _, name = body.name.partition("/")
    try:
        repo = get_repository(owner, name)
    except httpx.HTTPStatusError as error:
        raise HTTPException(status_code=502, detail=f"GitHub answered {error.response.status_code} for {body.name}.")
    # The list's own spelling, when it has the repo already.
    full_name = repo["full_name"]
    listed = [item["full_name"] for item in repos.items() if item["full_name"].lower() == full_name.lower()]
    if listed:
        full_name = listed[0]
    else:
        item = {
            "full_name": full_name,
            "description": repo["description"] or "",
            "stars": repo["stargazers_count"],
            "default_branch": repo["default_branch"],
            "html_url": repo["html_url"],
            "note": "",
            "added_by": "user",
            "added_at": datetime.now(UTC).isoformat(),
        }
        repos.add([item])
    if full_name in repos.removed():
        repos.restore([full_name])
    repos.set_target([full_name], True)
    return {"target": full_name}


@router.post("/repos/stop_in_progress")
async def stop_in_progress(body: RepoRequest) -> dict:
    """Stop all, over a card's issues in progress on the Repositories page: every fix_issue job on the repo still open
    with no PR of yours yet stops now (Agents.stop_jobs), and its issue leaves the Issues list for good (dismissed,
    issue_list.py), so no agent takes it again."""
    pr_jobs = [pr["job"] for pr in pr_tracking.summary()["items"] if pr["relation"] == "author"]
    stopping = []
    issue_ids = []
    for job in jobs.list():
        if job["kind"] != "fix_issue" or job["status"] not in OPEN_JOB or job["id"] in pr_jobs:
            continue
        if (job["repo"] or "").lower() != body.name.lower():
            continue
        stopping.append(job["id"])
        if job["issue"] is not None:
            issue_ids.append(job["issue"])
    await agents.stop_jobs(stopping, f"Stop all on the issues in progress in {body.name}")
    issues.dismiss(issue_ids)
    return {"stopped": stopping}


@router.post("/repos/close_prs")
async def close_prs(body: RepoRequest) -> dict:
    """Close all, over a card's open PRs on the Repositories page: every open PR of yours on the repo is closed on
    GitHub, as you. Its agent is set to Off first, so nobody drafts about it, and the open jobs on it stop (the one that
    made it and its follow-ups: Agents.stop_jobs). One GitHub didn't close stays open, and the answer is an error that
    says which."""
    open_prs = []
    for pr in pr_tracking.summary()["items"]:
        if pr["relation"] == "author" and pr["state"] == "open" and pr["repo"].lower() == body.name.lower():
            open_prs.append(pr)
    ids = [pr["id"].lower() for pr in open_prs]
    pr_jobs = [pr["job"] for pr in open_prs]
    stopping = [job["id"] for job in jobs.list() if (job["thread"] or "").lower() in ids or job["id"] in pr_jobs]
    for pr in open_prs:
        pr_tracking.set_agent(pr["id"], "off", None)
    await agents.stop_jobs(stopping, f"Close all on the open pull requests in {body.name}")
    closed = []
    failed = []
    for pr in open_prs:
        try:
            await asyncio.to_thread(github_account.manage, "close", pr["repo"], pr["number"])
        except SendError as error:
            failed.append(f"#{pr['number']}: {error}")
            continue
        closed.append(pr["id"])
    pr_tracking.wanted = True
    if failed:
        raise HTTPException(status_code=502, detail=f"Not closed: {'; '.join(failed)}")
    return {"closed": closed}


@router.post("/repos/delete")
async def delete_repo(body: RepoRequest) -> dict:
    """Delete, or Add to Removed for a repo with pull requests of yours, in the ⋯ of a card on the Repositories page,
    at once, with no "are you sure?". Every agent working on the repo stops now (Agents.stop_repo). A repo with pull
    requests of yours (merged, closed or open) is kept: it moves to the page's Removed section, stopped, so no new work
    starts there (repo_list.py). Any other leaves Repos, and its issues on the Issues board's Open and Catalog go. A repo
    that isn't in Repos but has pull requests of yours (its card is made from them) goes to Removed too."""
    listed = [item["full_name"] for item in repos.items()]
    history = [pr for pr in pr_tracking.summary()["items"] if pr["relation"] == "author" and pr["repo"].lower() == body.name.lower()]
    if body.name not in listed and not history:
        raise HTTPException(status_code=404, detail=f"{body.name} is not in Repos.")
    await agents.stop_repo(body.name)
    if history:
        repos.set_removed([body.name], True)
        return {"removed": body.name}
    repos.set_prioritized([body.name], False)
    repos.set_target([body.name], False)
    repos.remove([body.name])
    auto_remove_issues()
    return {"deleted": body.name}


async def keep_signals() -> None:
    """Runs as long as the backend: fetches signals for repos that have none, once; they are kept after that.

    A repo that fails (GitHub down, the repo gone or renamed) is tried again after SIGNALS_RETRY_SECONDS.
    Signals of repos that left the list are dropped.
    """
    failed = []
    failed_since = time.monotonic()
    while True:
        if time.monotonic() - failed_since > SIGNALS_RETRY_SECONDS:
            failed = []
            failed_since = time.monotonic()
        names = [item["full_name"] for item in repos.items()]
        repo_signals.forget(names)
        known = repo_signals.all()
        todo = []
        for name in names:
            if name in failed:
                continue
            # Signals from before activity, the 30-day average merge by contributor or the newcomer verdict was counted
            # are as good as missing: every repo is read again once for them.
            if name not in known or "activity" not in known[name] or "merge_authors_30d" not in known[name] or "newcomer_verdict" not in known[name]:
                todo.append(name)
                continue
            # An AI policy read by older rules, or from fewer files, that may mean no_ai now (POLICY_VERSION): read again
            # once. A no_ai one stays.
            policy = known[name].get("ai_policy") or {}
            if policy.get("tag") != "no_ai" and policy.get("version") != POLICY_VERSION:
                todo.append(name)
                continue
            # A closed newcomer verdict from before closed meant a written rule only (NEWCOMER_VERSION): read again
            # once. A welcome one stays welcome: the new rule only makes fewer closed.
            verdict = known[name].get("newcomer_verdict") or {}
            if verdict.get("verdict") == "closed" and verdict.get("version") != NEWCOMER_VERSION:
                todo.append(name)
        for start in range(0, len(todo), SIGNALS_AT_ONCE):
            batch = todo[start:start + SIGNALS_AT_ONCE]
            results = await asyncio.gather(*[repo_signals.refresh(name) for name in batch], return_exceptions=True)
            for name, result in zip(batch, results):
                if isinstance(result, Exception):
                    failed.append(name)
                    continue
                # Claude didn't give the newcomer verdict (the one before stays): later, not on every round.
                verdict = (repo_signals.get(name) or {}).get("newcomer_verdict") or {}
                if verdict.get("verdict") == "closed" and verdict.get("version") != NEWCOMER_VERSION:
                    failed.append(name)
        # Signals from before the totals (commits, open, merged and closed PRs, open issues) were counted get them with one
        # small read each, not a whole new read (that asks Claude again).
        known = repo_signals.all()
        for name in names:
            if name in failed or name not in known or "merged_prs_total" in known[name]:
                continue
            try:
                totals = await asyncio.to_thread(get_repo_totals, name.split("/")[0], name.split("/")[1])
            except (httpx.HTTPError, ValueError):
                failed.append(name)
                continue
            repo_signals.update(name, totals)
        # Signals from before the anonymous contributors were counted (up to about 500 then: search.py count_contributors)
        # get the count again with one small read each.
        known = repo_signals.all()
        for name in names:
            if name in failed or name not in known or known[name].get("contributors_anonymous"):
                continue
            try:
                total = await asyncio.to_thread(count_contributors, name.split("/")[0], name.split("/")[1])
            except (httpx.HTTPError, ValueError):
                failed.append(name)
                continue
            repo_signals.update(name, {"contributors_total": total, "contributors_anonymous": True})
        # Signals from before the README's language was checked get it with one small read each, the README alone, as
        # repo_signals.py does it (None without a README).
        known = repo_signals.all()
        for name in names:
            if name in failed or name not in known or "readme_english" in known[name]:
                continue
            english = None
            try:
                readme = await asyncio.to_thread(get_readme, name.split("/")[0], name.split("/")[1])
                text = re.sub(r"```.*?```|`[^`]*`|https?://\S+|<[^>]+>", " ", readme, flags=re.S)
                letters = [char for char in text if char.isalpha()]
                other = [char for char in letters if ord(char) > 0x24F]
                english = len(other) <= NON_LATIN_SHARE * len(letters)
            except httpx.HTTPStatusError as error:
                if error.response.status_code != 404:
                    failed.append(name)
                    continue
            except (httpx.HTTPError, ValueError):
                failed.append(name)
                continue
            repo_signals.update(name, {"readme_english": english})
        # The rules for a repo already in the list (Explore's own, with its numbers, are for letting one in; the repos you
        # add yourself skip those): one is kept unless it says otherwise in writing. One that is against us goes to
        # Removed at once (its agents stopped, as Add to Removed does): its AI policy says no AI, its rules say it takes
        # no outside PRs (the newcomer verdict, repo_signals.py; not for one that merged a PR of yours: it is open to
        # us), it is archived, or its issues are off on GitHub (GNOME's copies there: their issues are on GitLab). Once
        # its signals are read; GitHub is read once per repo while the backend runs. Not one you took out of Removed
        # yourself (restored): you gave it another chance. Only one with PRs of yours (merged, open or closed) goes to
        # Removed; any other leaves the list, as Delete does (gone), and so does one in Removed with none (from before).
        removed = [name.lower() for name in repos.removed()]
        restored = [name.lower() for name in repos.restored()]
        target = {name.lower(): name for name in repos.target()}
        merged = [pr["repo"].lower() for pr in pr_tracking.summary()["items"] if pr["relation"] == "author" and pr["state"] == "merged"]
        history = [pr["repo"].lower() for pr in pr_tracking.summary()["items"] if pr["relation"] == "author"]
        # Closed too often by its maintainers: of our PRs there that are settled, the merged share is under the bar the
        # repo strategy takes a kind of issue at (BAR; MATTER_BAR in Prioritized). Only closes by someone else count, not
        # our own (closed_by == author). User 12-02 after odin-lang/Odin#8723 (1 merged, then 1 closed by a maintainer):
        # "i dont want to be closed too often by human maintainer". Not for Target: a close there has its own rule.
        prioritized = [name.lower() for name in repos.prioritized()]
        merged_count = {}
        closed_count = {}
        for pr in pr_tracking.summary()["items"]:
            if pr["relation"] != "author":
                continue
            if pr["state"] == "merged":
                merged_count[pr["repo"].lower()] = merged_count.get(pr["repo"].lower(), 0) + 1
            if pr["state"] == "closed" and pr.get("closed_by") is not None and pr["closed_by"] != pr["author"]:
                closed_count[pr["repo"].lower()] = closed_count.get(pr["repo"].lower(), 0) + 1
        known = repo_signals.all()
        gone = []
        for name in repos.removed():
            if name.lower() not in history:
                gone.append(name)
        for item in repos.items():
            name = item["full_name"]
            if name.lower() in removed or name.lower() in restored or name in failed or name not in known:
                continue
            why = ""
            verdict = known[name].get("newcomer_verdict") or {}
            if (known[name].get("ai_policy") or {}).get("tag") == "no_ai":
                why = "its AI policy says no AI"
            elif verdict.get("verdict") == "closed" and verdict.get("version") == NEWCOMER_VERSION and name.lower() not in merged:
                why = f"its rules say it takes no outside PRs ({verdict['reason']})"
            closed = closed_count.get(name.lower(), 0)
            if why == "" and closed > 0 and name.lower() not in target:
                bar = BAR
                if name.lower() in prioritized:
                    bar = MATTER_BAR
                settled = merged_count.get(name.lower(), 0) + closed
                if merged_count.get(name.lower(), 0) / settled < bar:
                    why = f"its maintainers closed {closed} of our {settled} settled PRs there"
            if why == "":
                try:
                    repo = await asyncio.to_thread(get_repository, name.split("/")[0], name.split("/")[1])
                except (httpx.HTTPError, ValueError):
                    failed.append(name)
                    continue
                if repo["archived"]:
                    why = "it is archived"
                elif not repo["has_issues"]:
                    why = "its issues are off on GitHub"
            if why == "":
                continue
            await agents.stop_repo(name)
            repos.set_target([target.get(name.lower(), name)], False)
            repos.set_prioritized([name], False)
            if name.lower() in history:
                print(f"[repos] {name} went to Removed: {why}.")
                repos.set_removed([name], True)
            else:
                print(f"[repos] {name} left the list: {why}.")
                gone.append(name)
                # Explore keeps it as checked, so no run finds it and adds it again (mastra-ai/mastra: added and taken
                # off 11 times in two days, a look and a newcomer read each time).
                explore.checked[name.lower()] = {"at": datetime.now(UTC).isoformat(), "reason": why}
                explore.save_checked()
        if gone:
            repos.set_removed(gone, False)
            repos.remove(gone)
            auto_remove_issues()
        await asyncio.sleep(SIGNALS_CHECK_SECONDS)
