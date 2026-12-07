"""Your GitHub profile's README (the repository github.com/<you>/<you>, shown on your profile page) and Seraph's own
(projects.SELF_REPO, its Merged upstream part): a table of your merged pull requests, kept up to date in both as long as
Seraph runs (backend/github_api.py's keep_profile_readme()).

update(your_repositories) searches GitHub, as you, for every pull request of yours merged into a public repository
that isn't yours (is:pr is:merged is:public author:<you> -user:<you>), and writes how many there are, in how many
repositories and the merge rate, merged ÷ (merged + closed without a merge), open ones left out, and how many are open
and closed without a merge ("Seraph has merged 12 PRs across 8 repositories with a merge rate of 80% (2 open, 3
closed)", Seraph a link to SELF_REPO, and each of the three counts a link to its GitHub search, so they match it), then
a table: one row per
repository with its stars, the most starred first, with a link to each pull request and, in a column of their own, its
lines added (green) and removed (red). Pull requests of fewer than MIN_LINES lines (added and removed together) are left
out of the table, but the totals count them (all of them, closed ones too), so the number matches GitHub's search. The
table stops after MAX_SHOWN pull requests, in its own order; below it, a line says how many more there are (the small
ones too), with a link to them on GitHub's search and then to the full list: FULL_LIST in Seraph's own repository, the
same totals and table with every merged pull request in it, small ones too (not when Seraph's repository isn't
known).

Pull requests someone else merged with a commit that credits you as co-author ("Co-authored-by: ... <your noreply
address>"), in a repository where you have a pull request closed without a merge (a maintainer closed yours and merged
the fix themselves, with your credit), are in the table too, in their repository's row, marked "(co-author)", and the
totals line ends "and co-authored N more". They don't change the three counts or the merge rate, which match GitHub's
search. Only the
part between START and END changes; everything else in README.md
stays as you wrote it. When nothing changed, nothing is committed. A README.md without both markers is left alone.
Both, and the full list, are committed on the repository's default branch, as you: pull before you push Seraph's own.

The first time, when your profile repository isn't there yet, it is made, public, with a README.md that is FIRST_TEXT
and the markers with the table between them.
"""

import base64
from urllib.parse import quote_plus

from github_searcher.projects import SELF_REPO

START = "<!-- merged-prs:start -->"
END = "<!-- merged-prs:end -->"
FIRST_TEXT = "Hi, I'm Shu.\n\n"
# GitHub's search gives at most 1000, 100 a page.
MAX_PAGES = 10
# The table shows this many pull requests at most.
MAX_SHOWN = 50
# Smaller pull requests (lines added and removed together) are left out of the table, not of the totals.
MIN_LINES = 10
# The full list, in Seraph's own repository.
FULL_LIST = "docs/merged-prs.md"

SEARCH_QUERY = """
query($query: String!, $after: String) {
  search(query: $query, type: ISSUE, first: 100, after: $after) {
    issueCount
    pageInfo { hasNextPage endCursor }
    nodes {
      ... on PullRequest {
        number url mergedAt additions deletions
        repository { nameWithOwner url stargazerCount }
      }
    }
  }
}
"""


def table(your_repositories, login: str, email: str) -> tuple[str, str]:
    """The totals line and the table, in Markdown: one row per repository with its stars, the most starred first, each
    one's pull requests newest first. email is your noreply address, for the ones you co-authored. Returns the README's
    part and the full list (FULL_LIST)."""
    query = f"is:pr is:merged is:public author:{login} -user:{login}"
    nodes = []
    after = None
    for _ in range(MAX_PAGES):
        search = your_repositories.graphql(SEARCH_QUERY, {"query": query, "after": after})["search"]
        nodes.extend(search["nodes"])
        if not search["pageInfo"]["hasNextPage"]:
            break
        after = search["pageInfo"]["endCursor"]
    every_repo = []
    for node in nodes:
        if node["repository"]["nameWithOwner"] not in every_repo:
            every_repo.append(node["repository"]["nameWithOwner"])

    # The ones closed without a merge, for the merge rate. Open ones aren't decided yet: they don't count.
    closed_query = f"is:pr is:closed is:unmerged is:public author:{login} -user:{login}"
    closed = []
    after = None
    for _ in range(MAX_PAGES):
        search = your_repositories.graphql(SEARCH_QUERY, {"query": closed_query, "after": after})["search"]
        closed.extend(search["nodes"])
        if not search["pageInfo"]["hasNextPage"]:
            break
        after = search["pageInfo"]["endCursor"]

    # The ones you co-authored: someone else's merged pull request with a commit that credits you ("Co-authored-by:"
    # with your noreply address), in a repository where you have one closed without a merge. That leaves out a mirror
    # of the repository and a squash that only carried an old commit of yours along.
    closed_repos = []
    for node in closed:
        closed_repos.append(node["repository"]["nameWithOwner"])
    commits = []
    with your_repositories.client() as client:
        for page in range(1, MAX_PAGES + 1):
            response = client.get("/search/commits", params={"q": f'"{email}" is:public', "per_page": 100, "page": page})
            response.raise_for_status()
            items = response.json()["items"]
            # Your own commits are your own pull requests, already counted.
            for item in items:
                if item["author"] is None or item["author"]["login"] != login:
                    commits.append(item)
            if len(items) < 100:
                break
        # The pull requests that merged those commits, each once.
        pull_urls = []
        for item in commits:
            repo = item["repository"]["full_name"]
            if repo not in closed_repos:
                continue
            response = client.get(f"/repos/{repo}/commits/{item['sha']}/pulls")
            response.raise_for_status()
            for pull in response.json():
                if pull["merged_at"] is None or pull["user"]["login"] == login or pull["base"]["repo"]["full_name"] != repo:
                    continue
                if pull["url"] not in pull_urls:
                    pull_urls.append(pull["url"])
        # Each one read in full for its lines, in the same shape as the search's.
        coauthored = []
        for url in pull_urls:
            response = client.get(url)
            response.raise_for_status()
            pull = response.json()
            repository = {
                "nameWithOwner": pull["base"]["repo"]["full_name"],
                "url": pull["base"]["repo"]["html_url"],
                "stargazerCount": pull["base"]["repo"]["stargazers_count"],
            }
            coauthored.append({
                "number": pull["number"],
                "url": pull["html_url"],
                "mergedAt": pull["merged_at"],
                "additions": pull["additions"],
                "deletions": pull["deletions"],
                "repository": repository,
                "coauthor": True,
            })

    # The table and the full list have yours and the ones you co-authored, newest first; the totals only have yours.
    # The table only has the ones of MIN_LINES lines or more; the totals have all of them.
    rows = nodes + coauthored
    rows.sort(key=lambda node: node["mergedAt"], reverse=True)
    big = [node for node in rows if node["additions"] + node["deletions"] >= MIN_LINES]

    # By repository, each one's pull requests newest first.
    repos = {}
    for node in big:
        name = node["repository"]["nameWithOwner"]
        if name not in repos:
            repos[name] = {"url": node["repository"]["url"], "stars": node["repository"]["stargazerCount"], "links": [], "lines": []}
        link = f"[#{node['number']}]({node['url']})"
        if node.get("coauthor"):
            link = link + " (co-author)"
        repos[name]["links"].append(link)
        # Lines added in green, removed in red: GitHub's Markdown has no colors, only its math ($`...`$) does.
        added = "$`\\color{green}\\textsf{+" + f"{node['additions']:,}" + "}`$"
        removed = "$`\\color{red}\\textsf{-" + f"{node['deletions']:,}" + "}`$"
        repos[name]["lines"].append(added + " " + removed)

    # The same for the full list, with every one of them.
    full = {}
    for node in rows:
        name = node["repository"]["nameWithOwner"]
        if name not in full:
            full[name] = {"url": node["repository"]["url"], "stars": node["repository"]["stargazerCount"], "links": [], "lines": []}
        link = f"[#{node['number']}]({node['url']})"
        if node.get("coauthor"):
            link = link + " (co-author)"
        full[name]["links"].append(link)
        added = "$`\\color{green}\\textsf{+" + f"{node['additions']:,}" + "}`$"
        removed = "$`\\color{red}\\textsf{-" + f"{node['deletions']:,}" + "}`$"
        full[name]["lines"].append(added + " " + removed)

    if not nodes:
        return "No merged pull requests yet.", "# Merged pull requests\n\nNo merged pull requests yet.\n"
    # Above the table, the totals of all of them, not only the ones shown. The empty line keeps the table from running
    # into it.
    seraph = "Seraph"
    if SELF_REPO != "":
        seraph = f"[Seraph](https://github.com/{SELF_REPO})"
    prs = f"{len(nodes):,} PRs"
    if len(nodes) == 1:
        prs = "1 PR"
    # Each count links to its GitHub search, so it can be checked there: the merged, open and closed ones.
    open_query = f"is:pr is:open is:public author:{login} -user:{login}"
    open_count = your_repositories.graphql(SEARCH_QUERY, {"query": open_query, "after": None})["search"]["issueCount"]
    merged_url = "https://github.com/search?q=" + quote_plus(query) + "&type=pullrequests"
    open_url = "https://github.com/search?q=" + quote_plus(open_query) + "&type=pullrequests"
    closed_url = "https://github.com/search?q=" + quote_plus(closed_query) + "&type=pullrequests"
    repositories = f"{len(every_repo):,} repositories"
    if len(every_repo) == 1:
        repositories = "1 repository"
    rate = round(len(nodes) * 100 / (len(nodes) + len(closed)))
    totals = f"{seraph} has merged [{prs}]({merged_url}) across {repositories} with a merge rate of {rate}% ([{open_count:,} open]({open_url}), [{len(closed):,} closed]({closed_url}))"
    # The ones you co-authored, on their own: the counts above stay GitHub's.
    if coauthored:
        totals = totals + f" and co-authored {len(coauthored):,} more"
    lines = [totals, ""]
    lines.append("| Repository 🚀 | Stars 🌟 | Merged PR | Lines changed |")
    lines.append("| --- | --- | --- | --- |")
    # The most starred first, until MAX_SHOWN pull requests are in the table.
    shown = 0
    for name, repo in sorted(repos.items(), key=lambda item: item[1]["stars"], reverse=True):
        if shown >= MAX_SHOWN:
            break
        room = MAX_SHOWN - shown
        shown += len(repo["links"][:room])
        # A table cell can't hold a new line in Markdown: <br> puts each pull request on its own line.
        links = "<br>".join(repo["links"][:room])
        changed = "<br>".join(repo["lines"][:room])
        lines.append(f"| [{name}]({repo['url']}) 🚀 | {repo['stars']:,} 🌟 | {links} | {changed} |")
    # Below the table, how many more there are, and the link to the full list. The empty line keeps it out of the table.
    more = len(rows) - shown
    if more > 0:
        more_prs = f"{more:,} more PRs"
        if more == 1:
            more_prs = "1 more PR"
        lines.append("")
        if SELF_REPO != "":
            lines.append(f"And {more_prs}, on [GitHub's search]({merged_url}) and in the [full list](https://github.com/{SELF_REPO}/blob/HEAD/{FULL_LIST}).")
        else:
            lines.append(f"And {more_prs}, on [GitHub's search]({merged_url}).")

    # The full list: the same totals and table, with all of them.
    full_lines = ["# Merged pull requests", "", totals, ""]
    full_lines.append("| Repository 🚀 | Stars 🌟 | Merged PR | Lines changed |")
    full_lines.append("| --- | --- | --- | --- |")
    for name, repo in sorted(full.items(), key=lambda item: item[1]["stars"], reverse=True):
        links = "<br>".join(repo["links"])
        changed = "<br>".join(repo["lines"])
        full_lines.append(f"| [{name}]({repo['url']}) 🚀 | {repo['stars']:,} 🌟 | {links} | {changed} |")
    return "\n".join(lines), "\n".join(full_lines) + "\n"


def update(your_repositories) -> str:
    """Brings the table up to date in your profile's README.md and in Seraph's own (SELF_REPO). Returns what it did, in
    words. ValueError or httpx.HTTPError when GitHub refuses. Runs in a thread."""
    account = your_repositories.github_account.load()
    if account is None:
        return "No GitHub account token."
    login = account["login"]
    profile = f"{login}/{login}"
    # Your noreply address, the one every commit of yours goes out with (github_account.py).
    email = f"{account['id']}+{login}@users.noreply.github.com"
    part, full_list = table(your_repositories, login, email)
    section = START + "\n" + part + "\n" + END
    # Seraph's own README shows the same table (its Merged upstream part). Not when the app's repo isn't known.
    repos = [profile]
    if SELF_REPO != "":
        repos.append(SELF_REPO)

    done = []
    with your_repositories.client() as client:
        response = client.get(f"/repos/{profile}")
        if response.status_code == 404:
            response = client.post("/user/repos", json={"name": login, "private": False})
        response.raise_for_status()

        # The full list first, in Seraph's own repository: both READMEs link to it.
        if SELF_REPO != "":
            response = client.get(f"/repos/{SELF_REPO}/contents/{FULL_LIST}")
            body = {"message": "docs(readme): update the full list of merged pull requests", "content": base64.b64encode(full_list.encode()).decode()}
            old = ""
            if response.status_code != 404:
                response.raise_for_status()
                old = base64.b64decode(response.json()["content"]).decode()
                body["sha"] = response.json()["sha"]
            if old == full_list:
                done.append(f"{SELF_REPO}'s {FULL_LIST} is up to date.")
            else:
                response = client.put(f"/repos/{SELF_REPO}/contents/{FULL_LIST}", json=body)
                response.raise_for_status()
                done.append(f"Updated {SELF_REPO}'s {FULL_LIST}.")

        for repo in repos:
            response = client.get(f"/repos/{repo}/contents/README.md")
            # No README.md yet in your profile repository (a new repository is empty: also 404).
            if response.status_code == 404 and repo == profile:
                text = FIRST_TEXT + section + "\n"
                body = {"message": "docs(readme): add merged pull requests", "content": base64.b64encode(text.encode()).decode()}
                response = client.put(f"/repos/{repo}/contents/README.md", json=body)
                response.raise_for_status()
                done.append(f"Made {repo}'s README.md.")
                continue
            response.raise_for_status()
            readme = response.json()
            old = base64.b64decode(readme["content"]).decode()
            start = old.find(START)
            end = old.find(END)
            if start == -1 or end < start:
                done.append(f"{repo}'s README.md has no {START} and {END}: left alone.")
                continue
            new = old[:start] + section + old[end + len(END):]
            if new == old:
                done.append(f"{repo}'s README.md is up to date.")
                continue
            body = {
                "message": "docs(readme): update merged pull requests",
                "content": base64.b64encode(new.encode()).decode(),
                "sha": readme["sha"],
            }
            response = client.put(f"/repos/{repo}/contents/README.md", json=body)
            response.raise_for_status()
            done.append(f"Updated {repo}'s README.md.")
    return " ".join(done)
