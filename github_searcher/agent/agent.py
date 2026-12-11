"""One agent: one long-lived Claude conversation.

Every agent is the same kind. It works on its jobs (fixing an issue, following up on a PR, reviewing a PR draft),
and does the hands-on part in a VM while it holds one. Its tools come from one in-process MCP server ("agent"):
- the GitHub tools (github_tools.py) read GitHub from this machine, so the token never enters the VM;
- the work tools (work_tools.py) change its jobs, the Inbox and the VM queue;
- the computer tools (sandbox/agent/tools.py) act inside the VM: screen, mouse, keyboard, shell;
- only a reviewer (its record's "role": "reviewer", Agents.give_review): the review tools (review_tools.py) read the
  PR draft it was given and give its verdict.
Of Claude Code's own tools it only gets TodoWrite, which touches nothing. No shell, files or web
on this machine, so the host's secrets stay out of reach.

The conversation lives in Claude Code and is resumed by its session id after a restart. When Claude Code no longer
has it ("No conversation found with session ID"), the turn goes on in a new one, given the agent's open jobs and its
last words first (run()), so it never fails for that. What the user sees is the history: the agent record's list,
appended as messages arrive and never changed.
The frontend pairs each tool entry with its tool_result by id:

    {"type": "user", "text", "time"}            added by Agents, which batches the messages
    {"type": "system", "text", "time"}          also added by Agents (VM granted, inbox decisions, errors)
    {"type": "text", "text"}                    what the agent says
    {"type": "thinking", "text"}
    {"type": "tool", "id", "name", "summary", "input"}
    {"type": "tool_result", "id", "text", "is_error", "image"}
    {"type": "turn_end", "stopped", "cost_usd", "time"}

    agent = Agent(record, computer_tools, work_tools, on_change)
    await agent.run("[User] hello")
    await agent.stop()
"""

import json
import os
import sys
from datetime import UTC, datetime
from pathlib import Path

from claude_agent_sdk import AssistantMessage, ClaudeAgentOptions, ClaudeSDKClient, ResultMessage, SystemMessage, TextBlock, ThinkingBlock, ToolResultBlock, ToolUseBlock, UserMessage, create_sdk_mcp_server

from github_searcher import secret_vault, token_usage
from github_searcher.agent.github_tools import GithubTools
from github_searcher.agent.review_tools import ReviewTools
from github_searcher.agent.work_tools import WorkTools
from github_searcher.claude_judge import KEEP_CONVERSATIONS
from github_searcher.claude_models import MODELS, SIDE_MODEL
from sandbox.agent.tools import ComputerTools

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent

SYSTEM_PROMPT = (Path(__file__).parent / "prompt.md").read_text()
# What the user excludes (the Explore dialog's Exclude), theirs, kept in the data, never in the code: added at the end of
# the prompt each time an agent connects.
PROFILE_FILE = PROJECT_ROOT / os.environ.get("DATA_DIR", str(Path.home() / "seraph" / "data")) / "explore_profile.json"
# Tools are served by an in-process MCP server with this name; their full names are mcp__<name>__<tool>.
TOOL_SERVER = "agent"
# How much of a tool's input and result the history keeps. The agent itself gets them in full.
INPUT_CUT = 2000
RESULT_CUT = 4000
# The folder Claude Code runs in. It has no file tools, so this only decides where Claude Code keeps the
# conversations: apart from the user's own Claude Code sessions for this repo.
AGENT_HOME = PROJECT_ROOT / os.environ.get("DATA_DIR", str(Path.home() / "seraph" / "data")) / "agent_home"
# How large an agent's context gets (tokens) before Claude Code compacts it.
AGENT_CONTEXT_CAP = "500000"
# Claude Code deletes conversations untouched for cleanupPeriodDays (30 by default) whenever it starts, so an agent idle
# for a month (an open PR nobody answered) lost its own: its next turn failed with "No conversation found with session
# ID" (12-10: every agent last active on or before 11-09 had lost it). The app's Claude Code runs keep them for 10 years
# (KEEP_CONVERSATIONS, claude_judge.py). Any other Claude Code on this computer with the default still clears them, and
# a move to another computer leaves them behind: run() then starts a new conversation when Claude Code says this.
MISSING_CONVERSATION = "No conversation found"


class Agent:
    def __init__(self, record: dict, computer_tools: ComputerTools, work_tools: WorkTools, on_change):
        AGENT_HOME.mkdir(parents=True, exist_ok=True)
        self.record = record
        self.id = record["id"]
        self.name = record["name"]
        # The record's own list: appending here is appending to what gets saved.
        self.history = record["history"]
        # The Claude conversation to continue (None: a new one). Set when a turn starts and after it.
        self.session_id = record["claude_session_id"]
        # How full its context window is, in tokens. Read from Claude Code after connecting
        # and after each turn, and from each reply while it works.
        self.context_used = record["context_used"]
        self.context_max = record["context_max"]
        self.cost_usd = record["cost_usd"]
        # Over its whole life: how many times its context was compacted, and the tokens of every reply (what it was
        # given, cached or not, plus what it wrote).
        self.compactions = record["compactions"]
        self.tokens_used = record["tokens_used"]
        # The reply being counted now, and how many of its tokens are counted already: a reply comes in one message per
        # block, each with the reply's usage so far.
        self.reply_id = None
        self.reply_tokens = 0
        # The same per part (input_tokens, ...), for the log (token_usage.py).
        self.reply_parts = {}
        # The model the next connection uses, and what the agent works on for the log: Agents.work sets both before
        # each turn (claude_models.py). A changed model means a new connection.
        self.model = MODELS["chat"]
        self.work = {"work": "chat", "job": None, "repo": None}
        self.computer_tools = computer_tools
        self.work_tools = work_tools
        # Called after every message, so the live feed sends the agent list again.
        self.on_change = on_change
        # Set by Agents while a turn runs.
        self.busy = False
        # When the last message of a turn came in (set by run()), or None before the first one.
        self.last_event_at = None
        # Whether the current (or last) turn was interrupted.
        self.stopped = False
        self.client = None
        # The last lines Claude Code wrote to stderr on this connection, still copied to the app's log (on_stderr): the
        # reason a resume failed is only there.
        self.stderr_lines = []
        # Set by a turn whose conversation Claude Code no longer has (run()).
        self.missing = False
        # The Claude token in use when the client connected (secret_vault.py), and whether the last turn stopped on its
        # usage limit.
        self.claude_token = None
        self.hit_limit = False
        # Claude Code reports cost as a running total for the connection; this turns it into each turn's cost.
        self.connection_cost = 0.0
        # A reviewer's own tools (none for other agents).
        self.review_tools = ReviewTools(work_tools.agents, record)
        # The VM tools' lines in the chat come from their own describe(), the review tools' from theirs; all others' from
        # WorkTools.describe().
        self.computer_names = [item.name for item in computer_tools.list()]

    async def connect(self) -> None:
        exclude = ""
        if PROFILE_FILE.exists():
            exclude = json.loads(PROFILE_FILE.read_text()).get("exclude", "")
        system_prompt = SYSTEM_PROMPT.rstrip() + "\n\n## What the user excludes\n\n" + (exclude.strip() or "Nothing.") + "\n"
        # GitHub tools still add old-style "activity" lines to the list they are given; nobody reads this one.
        tools = self.computer_tools.list() + self.work_tools.list() + GithubTools([], self.work_tools.agents.repo_signals).list()
        tools += self.review_tools.list()
        allowed_tools = ["TodoWrite"]
        for item in tools:
            allowed_tools.append(f"mcp__{TOOL_SERVER}__{item.name}")

        self.claude_token = secret_vault.CLAUDE_SETTINGS["in_use"]
        self.stderr_lines = []
        self.client = ClaudeSDKClient(
            ClaudeAgentOptions(
                model=self.model,
                system_prompt=system_prompt,
                # The only built-in tool: a todo list, which touches nothing on this machine.
                tools=["TodoWrite"],
                allowed_tools=allowed_tools,
                mcp_servers={TOOL_SERVER: create_sdk_mcp_server(name=TOOL_SERVER, tools=tools)},
                permission_mode="dontAsk",
                setting_sources=[],
                settings=KEEP_CONVERSATIONS,
                stderr=self.on_stderr,
                strict_mcp_config=True,
                resume=self.session_id,
                cwd=str(AGENT_HOME),
                # Screenshots make big messages; the default limit is 1MB.
                max_buffer_size=10 * 1024 * 1024,
                # The backend runs in this repo: don't hand the repo's CLAUDE.md or Claude Code's memory
                # (instructions meant for working on this code) to the agent. Compact at the app's cap.
                env={
                    "CLAUDE_CODE_DISABLE_CLAUDE_MDS": "1",
                    "CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1",
                    "ANTHROPIC_DEFAULT_HAIKU_MODEL": SIDE_MODEL,
                    "CLAUDE_CODE_AUTO_COMPACT_WINDOW": AGENT_CONTEXT_CAP,
                },
            )
        )
        await self.client.connect()
        self.connection_cost = 0.0
        usage = await self.client.get_context_usage()
        self.context_used = usage["totalTokens"]
        self.context_max = usage["maxTokens"]

    def on_stderr(self, line: str) -> None:
        """A line Claude Code wrote to stderr: kept for run(), and in the app's log as before."""
        self.stderr_lines = self.stderr_lines[-50:] + [line]
        print(line, file=sys.stderr)

    async def stop(self) -> None:
        """Disconnect. The next run() connects again and resumes the conversation."""
        if self.client is None:
            return
        client = self.client
        self.client = None
        try:
            await client.disconnect()
        except Exception:
            # A client whose Claude Code already died has nothing left to close.
            pass

    async def interrupt(self) -> None:
        if not self.busy:
            return
        # Also seen by run() when the turn is still starting.
        self.stopped = True
        if self.client is None:
            return
        try:
            await self.client.interrupt()
        except Exception:
            # The turn may have just ended.
            pass

    async def run(self, prompt: str) -> None:
        """One turn. When Claude Code no longer has the conversation to resume (it fails on connect or on the prompt,
        or answers with that error), the turn isn't lost: it goes again in a new conversation, given first what the
        agent needs to pick up its work (its jobs that aren't over, where each stands, its last words). The history
        stays as it is."""
        self.missing = False
        try:
            await self.turn(prompt)
        except Exception as error:
            said = str(error) + "\n" + "\n".join(self.stderr_lines)
            if MISSING_CONVERSATION not in said:
                raise
            self.missing = True
        if not self.missing:
            return
        self.history.append({"type": "system", "text": "Could not continue the old conversation; started a new one", "time": datetime.now(UTC).isoformat()})
        await self.stop()
        self.session_id = None
        # A new conversation has nothing to compact.
        if prompt.startswith("/compact"):
            return
        context = (
            "[System] Your earlier conversation could not be loaded, so this is a new one and you remember nothing of "
            "it. Your jobs that aren't over:"
        )
        jobs = self.work_tools.agents.jobs.for_agent(self.id)
        open_jobs = [job for job in jobs if job["status"] not in ["done", "cancelled"]]
        for job in open_jobs:
            notes = (job.get("notes") or "")[-1500:] or "none"
            context += (
                f"\n- {job['id']} ({job['kind']}, {job['status']}, step {job.get('step') or 'none'}): {job['title']}. "
                f"Where it stands: {job.get('headline') or 'not said'}. Your notes: {notes}"
            )
        if not open_jobs:
            context += " none."
        said = [entry["text"] for entry in self.history if entry["type"] == "text"][-5:]
        if said:
            context += "\nThe last things you said:\n" + "\n".join(f"- {text[:1000]}" for text in said)
        context += (
            "\nCheck where each job really stands (my_jobs, read_issue, and in the VM what is already there) before you "
            "go on, and don't redo work that is done."
        )
        await self.turn(context + "\n\n" + prompt)

    async def turn(self, prompt: str) -> None:
        """Send the prompt and add to the history until the agent ends its turn."""
        self.stopped = False
        self.hit_limit = False
        # Another Claude token was put in use (Use, or a limit on this one): connect again on it, same conversation.
        if self.client is not None and self.claude_token != secret_vault.CLAUDE_SETTINGS["in_use"]:
            await self.stop()
        if self.client is None:
            await self.connect()
        await self.client.query(prompt)
        if self.stopped:
            await self.client.interrupt()

        async for message in self.client.receive_response():
            # The conversation's id comes first, so a first turn cut off by a restart can still be continued.
            if isinstance(message, SystemMessage) and message.subtype == "init" and message.data.get("session_id"):
                self.session_id = message.data["session_id"]

            if isinstance(message, SystemMessage) and message.subtype == "compact_boundary":
                self.compactions += 1
                self.history.append({"type": "system", "text": "Context compacted", "time": datetime.now(UTC).isoformat()})

            if isinstance(message, AssistantMessage) and message.error:
                self.history.append({"type": "system", "text": f"Error from Claude: {message.error}", "time": datetime.now(UTC).isoformat()})

            # Each reply's usage is the whole conversation it was given, plus what it wrote.
            if isinstance(message, AssistantMessage) and message.usage:
                self.context_used = message.usage.get("input_tokens", 0)
                self.context_used += message.usage.get("cache_creation_input_tokens", 0)
                self.context_used += message.usage.get("cache_read_input_tokens", 0)
                self.context_used += message.usage.get("output_tokens", 0)
                if message.message_id != self.reply_id:
                    self.reply_id = message.message_id
                    self.reply_tokens = 0
                    self.reply_parts = {}
                self.tokens_used += self.context_used - self.reply_tokens
                self.reply_tokens = self.context_used
                # What grew since this reply's last message, in the log.
                grown = {}
                for key in ["input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens", "output_tokens"]:
                    value = message.usage.get(key) or 0
                    grown[key] = max(value - self.reply_parts.get(key, 0), 0)
                    self.reply_parts[key] = max(value, self.reply_parts.get(key, 0))
                token_usage.add(self.work["work"], message.model, grown, agent=self.id, job=self.work["job"], repo=self.work["repo"])

            if isinstance(message, ResultMessage):
                self.session_id = message.session_id
                total = message.total_cost_usd or 0.0
                # The running total starts again at 0 when the conversation is reset (e.g. by a reconnect).
                turn_cost = total - self.connection_cost
                if total < self.connection_cost:
                    turn_cost = total
                self.connection_cost = total
                self.cost_usd += turn_cost
                stopped = self.stopped or message.terminal_reason in ["aborted_streaming", "aborted_tools"]
                if message.is_error and not stopped:
                    error = "; ".join(message.errors or []) or message.result or message.subtype
                    self.history.append({"type": "system", "text": f"Error: {error}", "time": datetime.now(UTC).isoformat()})
                    # The conversation to resume is gone: run() goes again in a new one.
                    if MISSING_CONVERSATION in error:
                        self.missing = True
                    # The Claude token in use hit its usage limit ("You've hit your weekly limit · resets Nov 25, 7am"):
                    # Settings → Secrets shows it on that token, and the next one goes in use for the next turn.
                    if "limit" in error and "resets" in error:
                        self.hit_limit = True
                        secret_vault.mark_limit(self.claude_token, error)
                if not message.is_error:
                    secret_vault.mark_limit(self.claude_token, None)
                self.history.append({"type": "turn_end", "stopped": stopped, "cost_usd": turn_cost, "time": datetime.now(UTC).isoformat()})

            # The agent's text, thinking and tool calls come in its messages; tool results come back in user
            # messages (which also carry Claude Code's own notes, like "[Request interrupted by user]", not kept).
            blocks = []
            if isinstance(message, (AssistantMessage, UserMessage)) and isinstance(message.content, list):
                blocks = message.content
            for block in blocks:
                if isinstance(block, TextBlock) and isinstance(message, AssistantMessage) and block.text.strip():
                    self.history.append({"type": "text", "text": block.text})
                if isinstance(block, ThinkingBlock) and block.thinking.strip():
                    self.history.append({"type": "thinking", "text": block.thinking})
                if isinstance(block, ToolUseBlock):
                    name = block.name.removeprefix(f"mcp__{TOOL_SERVER}__")
                    summary = self.review_tools.describe(name, block.input)
                    if summary is None:
                        summary = self.work_tools.describe(name, block.input)
                    if name in self.computer_names:
                        summary = self.computer_tools.describe(name, block.input)
                    cut = {key: value[:INPUT_CUT] if isinstance(value, str) else value for key, value in block.input.items()}
                    self.history.append({"type": "tool", "id": block.id, "name": name, "summary": summary, "input": cut})
                if not isinstance(block, ToolResultBlock):
                    continue
                # A result is text, or a list of text and image parts (screenshots). Images are not kept.
                parts = block.content if isinstance(block.content, list) else [{"type": "text", "text": block.content or ""}]
                text = "\n".join(part.get("text", "") for part in parts if part.get("type") == "text")
                image = any(part.get("type") == "image" for part in parts)
                self.history.append({"type": "tool_result", "id": block.tool_use_id, "text": text[:RESULT_CUT], "is_error": bool(block.is_error), "image": image})
            # When something last happened, so the user can tell a long command from an agent that is stuck.
            self.last_event_at = datetime.now(UTC).isoformat()
            self.on_change()

        # A desktop lock the agent set ends with its turn: Agents.work calls computer_tools.end_turn(),
        # also when the turn fails or is cancelled.
        usage = await self.client.get_context_usage()
        self.context_used = usage["totalTokens"]
        self.context_max = usage["maxTokens"]
