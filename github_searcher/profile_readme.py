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
address>") or with a commit of your own in it, in a repository where you have a pull request closed without a merge (a
maintainer closed yours and merged the fix themselves, with your credit, or put your commits in a pull request of
theirs: hermes-agent's #177300 has the commit of your closed #159697), are in the table too, in their repository's row,
marked "(co-author)": the link is the merged one, not your closed one. The totals line ends "and co-authored N more",
and the heading's line and the counts say how many too. They don't change the three counts or the merge rate, which
match GitHub's search.

A README.md is yours: only its parts between two markers change, <!-- name:start --> and <!-- name:end -->, each on a
line of its own, and a README.md may have any of them (PARTS):
- merged-prs: the totals line and the table above.
- merged-prs-full: the totals line and the table with every merged pull request (the full list's).
- merged-prs-heading: "## 242 pull requests merged in 58 projects" and under it the merge rate, the median time from
  opened to merged in days, and a link to the list below (Seraph's own README starts with it).
- merged-prs-counts: one line, how many merged in how many projects, the merge rate, and how many open and closed,
  each count a link to its GitHub search (your profile's).
- merged-prs-chart: the picture of CHART, a file in Seraph's own repository made here: how many were merged by the end
  of each day, from the first to the newest, drawn as SVG in the app's dark look (nothing but text is needed to make
  it, so it is made wherever Seraph runs). Its alt text says the same in words.
And everywhere in a README.md, a link "**N** merged" to one repository's merged pull requests of yours
(https://github.com/owner/name/pulls?q=is%3Apr+is%3Amerged+author%3Ayou) gets that repository's number, and a link
"N 🌟" to one repository's stargazers (https://github.com/owner/name/stargazers) gets its stars. Everything else
stays as you wrote it: the pull requests you picked as examples too. When nothing changed, nothing is committed.
What changed in a repository (its README.md, and in Seraph's own the full list and the chart) is one commit on its
default branch, as you: pull before you push Seraph's own. They are docs, so none of them makes a release
(.github/workflows/ci.yml).

The first time, when your profile repository isn't there yet, it is made, public, with a README.md that is FIRST_TEXT
and the markers with the table between them.
"""

import base64
import re
from datetime import date, datetime, timedelta
from urllib.parse import quote_plus

from github_searcher.projects import SELF_REPO

# The parts a README.md can have, by the name in their markers (the top of this file).
PARTS = ["merged-prs", "merged-prs-full", "merged-prs-heading", "merged-prs-counts", "merged-prs-chart"]
FIRST_TEXT = "Hi, I'm Shu.\n\n"
# GitHub's search gives at most 1000, 100 a page.
MAX_PAGES = 10
# The table shows this many pull requests at most.
MAX_SHOWN = 50
# Smaller pull requests (lines added and removed together) are left out of the table, not of the totals.
MIN_LINES = 10
# The full list, in Seraph's own repository.
FULL_LIST = "docs/merged-prs.md"
# The chart of merged pull requests over time, in Seraph's own repository.
CHART = "docs/merged-over-time.svg"

SEARCH_QUERY = """
query($query: String!, $after: String) {
  search(query: $query, type: ISSUE, first: 100, after: $after) {
    issueCount
    pageInfo { hasNextPage endCursor }
    nodes {
      ... on PullRequest {
        number url createdAt mergedAt additions deletions
        repository { nameWithOwner url stargazerCount }
      }
    }
  }
}
"""


def table(your_repositories, login: str, email: str) -> dict:
    """The totals line and the table, in Markdown: one row per repository with its stars, the most starred first, each
    one's pull requests newest first. email is your noreply address, for the ones you co-authored. Returns
    {"parts": each of PARTS' text, "full_list": FULL_LIST's, "chart": CHART's, "merged_in": how many of yours each
    repository merged, "stars": each repository's stars}."""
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
    # with your noreply address) or with a commit of your own (a maintainer closed yours and put its commits in one of
    # theirs), in a repository where you have one closed without a merge. That leaves out a mirror of the repository
    # and a squash that only carried an old commit of yours along.
    closed_repos = []
    for node in closed:
        if node["repository"]["nameWithOwner"] not in closed_repos:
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
        # Your own commits on the main branch of each of those repositories.
        for repo in closed_repos:
            for page in range(1, MAX_PAGES + 1):
                response = client.get(f"/repos/{repo}/commits", params={"author": login, "per_page": 100, "page": page})
                # Gone, moved or empty: nothing of yours to find there.
                if response.status_code in [301, 404, 409]:
                    break
                response.raise_for_status()
                items = response.json()
                for item in items:
                    commits.append({"sha": item["sha"], "repository": {"full_name": repo}, "own": True})
                if len(items) < 100:
                    break
        # The pull requests that merged those commits, each once. A commit that one of your own pull requests merged is
        # counted already: nothing is co-authored there, whoever carried it along later.
        pull_urls = []
        # The commits of your own in each of them, by its address.
        own_shas = {}
        for item in commits:
            repo = item["repository"]["full_name"]
            if repo not in closed_repos:
                continue
            response = client.get(f"/repos/{repo}/commits/{item['sha']}/pulls")
            response.raise_for_status()
            pulls = [pull for pull in response.json() if pull["merged_at"] is not None]
            if any(pull["user"]["login"] == login for pull in pulls):
                continue
            for pull in pulls:
                if pull["base"]["repo"]["full_name"] != repo:
                    continue
                if pull["url"] not in pull_urls:
                    pull_urls.append(pull["url"])
                    own_shas[pull["url"]] = []
                if item.get("own"):
                    own_shas[pull["url"]].append(item["sha"])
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
            additions = pull["additions"]
            deletions = pull["deletions"]
            # One with commits of your own: only their lines are yours, not the whole pull request's (openmed's #5837
            # has ten of yours among 138,000 lines).
            if own_shas[url]:
                additions = 0
                deletions = 0
            for sha in own_shas[url]:
                response = client.get(f"/repos/{repository['nameWithOwner']}/commits/{sha}")
                response.raise_for_status()
                additions += response.json()["stats"]["additions"]
                deletions += response.json()["stats"]["deletions"]
            coauthored.append({
                "number": pull["number"],
                "url": pull["html_url"],
                "mergedAt": pull["merged_at"],
                "additions": additions,
                "deletions": deletions,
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
        return {"parts": {"merged-prs": "No merged pull requests yet."}, "full_list": "# Merged pull requests\n\nNo merged pull requests yet.\n", "chart": "", "merged_in": {}, "stars": {}}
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
    full_lines = [totals, ""]
    full_lines.append("| Repository 🚀 | Stars 🌟 | Merged PR | Lines changed |")
    full_lines.append("| --- | --- | --- | --- |")
    for name, repo in sorted(full.items(), key=lambda item: item[1]["stars"], reverse=True):
        links = "<br>".join(repo["links"])
        changed = "<br>".join(repo["lines"])
        full_lines.append(f"| [{name}]({repo['url']}) 🚀 | {repo['stars']:,} 🌟 | {links} | {changed} |")
    parts = {"merged-prs": "\n".join(lines), "merged-prs-full": "\n".join(full_lines)}

    # The heading: how many merged in how many projects, and under it the merge rate and the median time from opened
    # to merged, in days.
    waits = []
    for node in nodes:
        waited = datetime.fromisoformat(node["mergedAt"]) - datetime.fromisoformat(node["createdAt"])
        waits.append(waited.total_seconds() / 86400)
    waits.sort()
    median = waits[len(waits) // 2]
    if len(waits) % 2 == 0:
        median = (waits[len(waits) // 2 - 1] + waits[len(waits) // 2]) / 2
    heading = f"## {len(nodes):,} pull requests merged in {len(every_repo):,} projects"
    under = f"{rate}% merge rate · {median:.1f} days to merge (median) · **[all of them are listed below](#merged-pull-requests)**"
    # The ones you co-authored, on their own, as in the totals.
    if coauthored:
        under = f"{rate}% merge rate · {median:.1f} days to merge (median) · {len(coauthored):,} more co-authored · **[all of them are listed below](#merged-pull-requests)**"
    parts["merged-prs-heading"] = heading + "\n\n" + under
    # The counts, on one line.
    parts["merged-prs-counts"] = f"**[{len(nodes):,} merged]({merged_url})** in {len(every_repo):,} projects · **{rate}%** merge rate · [{open_count:,} open]({open_url}) · [{len(closed):,} closed]({closed_url})"
    # And the ones you co-authored, with a link to the full list, which marks them (when Seraph's repository is known).
    if coauthored and SELF_REPO != "":
        parts["merged-prs-counts"] += f" · [{len(coauthored):,} co-authored](https://github.com/{SELF_REPO}/blob/HEAD/{FULL_LIST})"
    elif coauthored:
        parts["merged-prs-counts"] += f" · {len(coauthored):,} co-authored"
    # How many of yours each repository merged, for the "N merged" links.
    merged_in = {}
    for node in nodes:
        name = node["repository"]["nameWithOwner"]
        merged_in[name] = merged_in.get(name, 0) + 1
    # Each repository's stars, for the "N 🌟" links.
    stars = {}
    for node in rows:
        stars[node["repository"]["nameWithOwner"]] = node["repository"]["stargazerCount"]

    # The chart: how many were merged by the end of each day (UTC), from the day before the first, so the line starts
    # at 0, to the day of the newest.
    merged_days = sorted(date.fromisoformat(node["mergedAt"][:10]) for node in nodes)
    days = []
    day = merged_days[0] - timedelta(days=1)
    while day <= merged_days[-1]:
        days.append(day)
        day += timedelta(days=1)
    counts = [len([each for each in merged_days if each <= day]) for day in days]
    # Its y axis: 0 to a round number at or over the total, in at most five equal steps.
    step = 1
    for each in [1, 2, 5, 10, 20, 50, 100, 200, 500, 1000, 2000, 5000]:
        step = each
        if each * 5 >= len(nodes):
            break
    top = (len(nodes) + step - 1) // step * step
    # Drawn 1200 by 410, the plot from (65, 77) to (1110, 357), in the app's dark colors (frontend/src/index.css) and
    # its merged purple. GitHub shows an SVG as a picture, which can't load fonts: the reader's own ones.
    mono = "font-family=\"ui-monospace, SFMono-Regular, Menlo, Consolas, 'Liberation Mono', monospace\""
    sans = "font-family=\"-apple-system, 'Segoe UI', Helvetica, Arial, sans-serif\""
    svg = ['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1200 410" width="1200" height="410">']
    svg.append('<rect x="0.5" y="0.5" width="1199" height="409" rx="12" fill="#161920" stroke="#20232c"/>')
    svg.append(f'<text x="29" y="43" {sans} font-size="16" font-weight="600" fill="#e6e6ea">Merged pull requests</text>')
    for value in range(0, top + 1, step):
        y = 357 - value / top * 280
        svg.append(f'<line x1="65" y1="{y:.1f}" x2="1110" y2="{y:.1f}" stroke="#232733"/>')
        svg.append(f'<text x="53" y="{y + 4:.1f}" {mono} font-size="11" text-anchor="end" fill="#8b8b94">{value}</text>')
    points = []
    for index, day in enumerate(days):
        x = 65 + index / (len(days) - 1) * 1045
        points.append(f"{x:.1f},{357 - counts[index] / top * 280:.1f}")
        # Under the line, the first of each month, and the 15th while the chart is under four months wide.
        if day.day == 1 or (day.day == 15 and len(days) < 120):
            svg.append(f'<text x="{x:.1f}" y="381" {mono} font-size="11" text-anchor="middle" fill="#8b8b94">{day:%b} {day.day}</text>')
    svg.append(f'<polygon points="65,357 {" ".join(points)} 1110,357" fill="#a371f7" fill-opacity="0.1"/>')
    svg.append(f'<polyline points="{" ".join(points)}" fill="none" stroke="#a371f7" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"/>')
    # The newest one's dot, with the total beside it.
    last_y = 357 - len(nodes) / top * 280
    svg.append(f'<circle cx="1110" cy="{last_y:.1f}" r="5" fill="#a371f7"/>')
    svg.append(f'<text x="1124" y="{last_y + 5:.1f}" {mono} font-size="15" fill="#e6e6ea">{len(nodes):,}</text>')
    svg.append("</svg>")
    # In a README.md: the picture, with the same in words. The path is Seraph's own repository's, where the README is.
    first = merged_days[0]
    newest = merged_days[-1]
    parts["merged-prs-chart"] = f"![Merged pull requests, from the first on {first:%B} {first.day} to {len(nodes):,} on {newest:%B} {newest.day}]({CHART})"
    return {"parts": parts, "full_list": "# Merged pull requests\n\n" + "\n".join(full_lines) + "\n", "chart": "\n".join(svg) + "\n", "merged_in": merged_in, "stars": stars}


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
    numbers = table(your_repositories, login, email)
    parts = numbers["parts"]
    # Seraph's own README has its parts too. Not when the app's repo isn't known.
    repos = [profile]
    if SELF_REPO != "":
        repos.append(SELF_REPO)

    done = []
    with your_repositories.client() as client:
        response = client.get(f"/repos/{profile}")
        if response.status_code == 404:
            response = client.post("/user/repos", json={"name": login, "private": False})
        response.raise_for_status()

        for repo in repos:
            response = client.get(f"/repos/{repo}/contents/README.md")
            # No README.md yet in your profile repository (a new repository is empty: also 404).
            if response.status_code == 404 and repo == profile:
                text = FIRST_TEXT + "<!-- merged-prs:start -->\n" + parts["merged-prs"] + "\n<!-- merged-prs:end -->\n"
                body = {"message": "docs(readme): add merged pull requests", "content": base64.b64encode(text.encode()).decode()}
                response = client.put(f"/repos/{repo}/contents/README.md", json=body)
                response.raise_for_status()
                done.append(f"Made {repo}'s README.md.")
                continue
            response.raise_for_status()
            old = base64.b64decode(response.json()["content"]).decode()
            new = old
            # Each part the README has both markers of. An empty line before the end one: a table's last row would take
            # the marker in as a row of its own.
            for name in PARTS:
                start = new.find(f"<!-- {name}:start -->")
                end = new.find(f"<!-- {name}:end -->")
                if name not in parts or start == -1 or end < start:
                    continue
                new = new[:start] + f"<!-- {name}:start -->\n{parts[name]}\n\n" + new[end:]
            # And each "N merged" link to one repository's merged pull requests of yours: its number now.
            for name, count in numbers["merged_in"].items():
                link = f"merged](https://github.com/{name}/pulls?q=is%3Apr+is%3Amerged+author%3A{login})"
                new = re.sub(r"\[\*\*[\d,]+\*\* " + re.escape(link), f"[**{count:,}** {link}", new, flags=re.IGNORECASE)
            # And each "N 🌟" link to one repository's stargazers: its stars now.
            for name, count in numbers["stars"].items():
                link = f"🌟](https://github.com/{name}/stargazers)"
                new = re.sub(r"\[[\d,]+ " + re.escape(link), f"[{count:,} {link}", new, flags=re.IGNORECASE)
            # The files that changed, by path.
            changed = {}
            if new != old:
                changed["README.md"] = new
            # Seraph's own repository also has the full list and the chart (no chart before the first merge).
            files = {}
            if repo == SELF_REPO:
                files[FULL_LIST] = numbers["full_list"]
            if repo == SELF_REPO and numbers["chart"] != "":
                files[CHART] = numbers["chart"]
            for name, wanted in files.items():
                response = client.get(f"/repos/{repo}/contents/{name}")
                old = ""
                if response.status_code != 404:
                    response.raise_for_status()
                    old = base64.b64decode(response.json()["content"]).decode()
                if old != wanted:
                    changed[name] = wanted
            if not changed:
                done.append(f"{repo} is up to date.")
                continue
            # One commit with all of them, on top of the default branch (GitHub's Git database API: a tree with the new
            # files over the branch's, a commit of it, then the branch moved to that commit). Until 12-15 each file was
            # a commit of its own. A push that got in between makes the last step fail: the next update does it again.
            response = client.get(f"/repos/{repo}")
            response.raise_for_status()
            branch = response.json()["default_branch"]
            response = client.get(f"/repos/{repo}/git/ref/heads/{branch}")
            response.raise_for_status()
            head = response.json()["object"]["sha"]
            response = client.get(f"/repos/{repo}/git/commits/{head}")
            response.raise_for_status()
            tree = [{"path": name, "mode": "100644", "type": "blob", "content": wanted} for name, wanted in changed.items()]
            response = client.post(f"/repos/{repo}/git/trees", json={"base_tree": response.json()["tree"]["sha"], "tree": tree})
            response.raise_for_status()
            response = client.post(f"/repos/{repo}/git/commits", json={"message": "docs(readme): update merged pull requests", "tree": response.json()["sha"], "parents": [head]})
            response.raise_for_status()
            response = client.patch(f"/repos/{repo}/git/refs/heads/{branch}", json={"sha": response.json()["sha"]})
            response.raise_for_status()
            done.append(f"Updated {repo}'s {', '.join(changed)}.")
    return " ".join(done)
