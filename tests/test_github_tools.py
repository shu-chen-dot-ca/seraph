"""An agent's GitHub tools (github_searcher/agent/github_tools.py): check_activity keeps the numbers and tags it works out,
so what the agent is told is what the app goes by (karakeep-app/karakeep#3401: check_activity said its AI policy was
welcome while draft_pr held the PR to the older disclose) and gives the kept ones when GitHub fails (odin-lang/Odin#8721:
three 502s, and the agent guessed the AI policy), and check_log reads a CI job's log, which GitHub shows only
when signed in (lance-format/lance#11091). The repo signals and GitHub are fakes: nothing reaches GitHub, Claude or
DATA_DIR."""

import asyncio
import json

import httpx

from github_searcher import search
from github_searcher.agent import github_tools
from github_searcher.agent.github_tools import LOG_CHARS, GithubTools
from github_searcher.token_balancer import BALANCER


class FakeSignals:
    """repo_signals.py's store: fetch works the signals out, refresh works them out and keeps them (in kept)."""

    def __init__(self):
        self.kept = {}

    async def fetch(self, name, judged=True):
        return {"ai_policy": {"tag": "welcome", "quote": "Use the AI tools you like.", "file": "AGENTS.md", "basis": "a1b2"}}

    async def refresh(self, name):
        signals = await self.fetch(name)
        self.kept[name] = json.loads(json.dumps(signals))
        return signals

    def all(self):
        return json.loads(json.dumps(self.kept))


def test_karakeep_3401_check_activity_keeps_the_policy_it_tells_the_agent(monkeypatch):
    monkeypatch.setattr(BALANCER, "slots", lambda kind: 2)
    signals = FakeSignals()

    result = asyncio.run(GithubTools([], signals).check_activity({"names": ["acme/tool"]}))

    assert signals.kept["acme/tool"]["ai_policy"]["tag"] == "welcome"
    assert json.loads(result["content"][0]["text"])["acme/tool"]["ai_policy"] == {"tag": "welcome", "quote": "Use the AI tools you like.", "file": "AGENTS.md"}


def test_odin_8721_check_activity_gives_the_kept_numbers_when_github_fails(monkeypatch):
    # GitHub answered 502 Bad Gateway three times in twenty minutes: the agent couldn't read the repo's AI policy and went
    # by guesswork, while the app had the one from the last read.
    monkeypatch.setattr(BALANCER, "slots", lambda kind: 2)
    signals = FakeSignals()
    signals.kept["Acme/Tool"] = {
        "fetched_at": "2026-11-26T03:09:21+00:00",
        "ai_policy": {"tag": "disclose", "quote": "Say when AI helped.", "file": "CONTRIBUTING.md", "basis": "c3d4"},
    }

    async def fetch(name, judged=True):
        response = httpx.Response(502, text="<html><title>502 Bad Gateway</title></html>", request=httpx.Request("POST", "https://api.github.com/graphql"))
        raise httpx.HTTPStatusError("502 Bad Gateway", request=response.request, response=response)

    signals.fetch = fetch

    result = asyncio.run(GithubTools([], signals).check_activity({"names": ["acme/tool", "acme/other"]}))
    report = json.loads(result["content"][0]["text"])

    assert report["acme/tool"]["ai_policy"] == {"tag": "disclose", "quote": "Say when AI helped.", "file": "CONTRIBUTING.md"}
    assert report["acme/tool"]["note"].startswith("Not read now (GitHub error: <html><title>502 Bad Gateway</title></html>): these are the numbers from the last read, at 2026-11-26T03:09:21+00:00.")
    # One the app never read still says what failed.
    assert report["acme/other"] == "GitHub error: <html><title>502 Bad Gateway</title></html>"


def test_lance_11091_a_failed_jobs_log_is_read_signed_in(monkeypatch):
    # Its failed check's log needed a signed-in session ("Sign in to view logs"), and so did the job logs API: the agent
    # couldn't read the error and judged the failure from step timings.
    log = "2026-11-26T10:00:00Z Run cargo test\n" + "compiling...\n" * 3000 + "##[error]Process completed with exit code 101.\nerror: test failed\n"
    asked = []

    def request(method, url, params=None):
        asked.append(url)
        return httpx.Response(302, headers={"location": "https://logs.example.com/job-140196964174.txt?sig=abc"}, request=httpx.Request(method, url))

    monkeypatch.setattr(search.BALANCER, "request", request)
    monkeypatch.setattr(httpx, "get", lambda url, follow_redirects, timeout: httpx.Response(200, text=log, request=httpx.Request("GET", url)))

    result = asyncio.run(GithubTools([], FakeSignals()).check_log({"url": "https://github.com/acme/tool/actions/runs/45903412963/job/140196964174"}))
    text = result["content"][0]["text"]

    assert asked == ["https://api.github.com/repos/acme/tool/actions/jobs/140196964174/logs"]
    assert "Its error lines:\n2026" not in text
    assert "Its error lines:\n##[error]Process completed with exit code 101." in text
    assert text.endswith("##[error]Process completed with exit code 101.\nerror: test failed\n")
    assert len(text) < LOG_CHARS + 1000


def test_a_runs_link_lists_its_jobs(monkeypatch):
    jobs = [{"name": "test (25)", "status": "completed", "conclusion": "failure", "html_url": "https://github.com/acme/tool/actions/runs/7/job/8"}]
    monkeypatch.setattr(github_tools, "get_run_jobs", lambda owner, repo, run_id: jobs)

    result = asyncio.run(GithubTools([], FakeSignals()).check_log({"url": "https://github.com/acme/tool/actions/runs/7"}))

    assert "test (25): failure, https://github.com/acme/tool/actions/runs/7/job/8" in result["content"][0]["text"]
