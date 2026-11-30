"""The agents' prompt (github_searcher/agent/prompt.md): rules that are only words to the agents, each there because of
a case named in its test. No tool can check them, so these tests check the words are there."""

from pathlib import Path

PROMPT = (Path(__file__).resolve().parent.parent / "github_searcher" / "agent" / "prompt.md").read_text()


def test_openclaw_206535_a_pr_the_projects_triage_points_to_is_never_abandoned():
    # Its triage bot said to resolve the conflicts in the project's own six-week-old PR before the issue counts as fixed;
    # the agent took that PR for abandoned, claimed the issue and spent two hours before it found that PR was the way.
    assert "never one the project's people or its triage bot point to as the way to fix the issue" in PROMPT
