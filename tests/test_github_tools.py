"""An agent's GitHub tools (github_searcher/agent/github_tools.py): check_activity keeps the numbers and tags it works out,
so what the agent is told is what the app goes by (karakeep-app/karakeep#3401: check_activity said its AI policy was
welcome while draft_pr held the PR to the older disclose). The repo signals are a fake: nothing reaches GitHub, Claude or
DATA_DIR."""

import asyncio
import json

from github_searcher.agent.github_tools import GithubTools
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


def test_karakeep_3401_check_activity_keeps_the_policy_it_tells_the_agent(monkeypatch):
    monkeypatch.setattr(BALANCER, "slots", lambda kind: 2)
    signals = FakeSignals()

    result = asyncio.run(GithubTools([], signals).check_activity({"names": ["acme/tool"]}))

    assert signals.kept["acme/tool"]["ai_policy"]["tag"] == "welcome"
    assert json.loads(result["content"][0]["text"])["acme/tool"]["ai_policy"] == {"tag": "welcome", "quote": "Use the AI tools you like.", "file": "AGENTS.md"}
