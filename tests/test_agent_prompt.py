"""The agents' prompt (github_searcher/agent/prompt.md): rules that are only words to the agents, each there because of
a case named in its test. No tool can check them, so these tests check the words are there."""

from pathlib import Path

PROMPT = (Path(__file__).resolve().parent.parent / "github_searcher" / "agent" / "prompt.md").read_text()


def test_openclaw_206535_a_pr_the_projects_triage_points_to_is_never_abandoned():
    # Its triage bot said to resolve the conflicts in the project's own six-week-old PR before the issue counts as fixed;
    # the agent took that PR for abandoned, claimed the issue and spent two hours before it found that PR was the way.
    assert "never one the project's people or its triage bot point to as the way to fix the issue" in PROMPT


def test_rq_2609_a_timing_fix_is_tried_in_every_order():
    # The reviewer slowed the other worker down and passed the draft; a bot found the race with a faster one.
    assert "for a fix of timing or a race every order the two sides can run in (the other side faster as well as slower" in PROMPT
    assert "for a timing or race fix each side faster and slower than the other" in PROMPT


def test_orca_50553_older_issues_about_the_same_thing_are_looked_for_before_the_claim():
    # It repeated an older open issue a maintainer was assigned to, whose earlier fix the maintainers had turned down; the
    # claim went out before the agent found it.
    assert "Look the same way for older issues about the same thing (`is:issue`" in PROMPT
    assert "an open one a maintainer is assigned to, or one whose fix the maintainers turned down" in PROMPT


def test_rustpython_10041_a_commit_trailer_the_rules_ask_for_ai_help_is_added():
    # Its AGENTS.md asks AI-assisted commits for an Assisted-by trailer; ours had only a line in the PR's text, as if the
    # trailer were a co-author's credit.
    assert "When its rules ask for a trailer in each commit for that (`Assisted-by: AGENT_NAME:MODEL_VERSION`)" in PROMPT
    assert "it names a tool, not a co-author" in PROMPT


def test_rustpython_10041_the_pr_shows_output_as_code_blocks_where_reviewers_ask():
    assert "unless the project's reviewers ask for output as text: `check_activity`'s asks_for has code_blocks" in PROMPT


def test_opencodex_8881_a_merge_is_made_when_a_maintainer_asks_for_one():
    assert "- A merge instead, when a maintainer asks for a merge of the branch it goes into rather than a rebase" in PROMPT
    assert "`when: after` with base the commit you merged" in PROMPT


def test_psalm_15499_a_command_the_rules_ask_for_after_a_push_goes_with_its_rules_file():
    # Its AGENTS.md wants `bugbot review` on the PR after every push; it was refused as a second comment of the push's round.
    assert "`draft_comment` with the command alone on one line and the repo file that quotes it (`command_rule_file`)" in PROMPT


def test_openclaw_210965_a_fix_leaves_out_what_the_maintainers_would_have_to_decide():
    # Ours also capped how many old sessions a reset closes at once and changed what it deletes: its review bot held it
    # for the open owner decision, and a maintainer merged their own smaller fix the same day.
    assert "No change in behavior beyond what removes the reported problem either, such as a new limit or default" in PROMPT
    assert "So is a change in behavior beyond what removes the reported problem (a new limit or default" in PROMPT


def test_solidity_17314_a_comment_still_waiting_is_made_complete_in_its_place():
    # The job's answer turned out incomplete while it waited in the Inbox; the complete one was refused, and the old text went.
    assert "draft it again with all of it and `replaces` (its id): the new one takes its place" in PROMPT


def test_psalm_15607_a_bot_command_goes_in_a_comment_of_its_own():
    # Its AGENTS.md wants `bugbot review` after every push. At the end of our push's comment the bot never saw it, while the
    # same command alone in a comment worked on other PRs there.
    assert "Never put it at the end of the push's comment or any other: a bot often misses a command there" in PROMPT


def test_psalm_15607_an_account_of_the_projects_own_is_not_asked_for_a_new_review():
    # Its rating reviewer is a collaborator's account that reviews each PR once and takes no command: the rule that such a
    # job is done only once the request is on the PR left two jobs unsettled.
    assert "or there is no way for us to ask: neither its comments nor the project's rules give a command the PR's author may use" in PROMPT
    assert "it is an account of the project's own with a maintainer's role" in PROMPT


def test_pr_agent_5257_a_bot_that_takes_commands_only_from_members_is_not_asked():
    # Its workflow runs the review bot's commands only for members with write access: a /review of ours would do nothing.
    assert "its workflow takes commands only from the project's own people or those with write access" in PROMPT
    assert "say why in the job's notes, and its new review waits on the maintainers, like theirs (no problem to report)" in PROMPT
