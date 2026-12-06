<div align="center">

<img src="docs/logo.svg" alt="Seraph logo" width="104" height="104">

<h1>Seraph</h1>

<p><b>Coding agents that fix open-source issues on their own Linux desktops,<br>and see each pull request through to the merge.</b></p>

<p>
<a href="https://github.com/search?q=is%3Apr+is%3Amerged+is%3Apublic+author%3Ashu-chen-dot-ca+-user%3Ashu-chen-dot-ca&type=pullrequests"><img alt="Merged pull requests" src="https://img.shields.io/github/issues-search?query=is%3Apr%20is%3Amerged%20is%3Apublic%20author%3Ashu-chen-dot-ca%20-user%3Ashu-chen-dot-ca&label=merged%20PRs&color=1a7f37&logo=github"></a>
</p>

</div>

Seraph contributes to open-source projects on its own. It finds projects that merge outside contributions, picks issues their maintainers are likely to accept, and hands each one to a coding agent with its own Linux desktop in a virtual machine. The agent reproduces the problem, fixes it, proves the fix with the project's own tests and opens the pull request. When maintainers review it, the same agent answers and pushes the next version until it is merged.

Its pull requests have been merged by projects including Kestra, Mozilla's neqo, AWS Labs' CLI Agent Orchestrator, Vimeo's Psalm and Unison.

![From issue to merged pull request](docs/how-it-works.svg)

## How it works

### Choosing the work

![How the agents choose what to work on](docs/explore.svg)

Seraph only works on projects that merge pull requests from outsiders and whose AI policy welcomes AI or accepts it with disclosure. Each project is judged on raw numbers: how many outside pull requests get merged, how fast a maintainer first replies, and how newcomers are treated. Each open issue then gets six yes/no checks, and one fixed rule decides whether a fix is likely to be merged. Only those issues get an agent.

### Fixing it

Every agent gets a desktop in an [Incus](https://linuxcontainers.org/incus/) KVM virtual machine, with its own Linux user, screen and Firefox. It sees screenshots and drives the mouse, keyboard and a shell. It reproduces the problem before changing anything, runs the project's own tests, and takes real screenshots when the change can be seen. Several agents share one VM, one per desktop, and wait in line when it is full.

### Sending and following up

A second agent reviews every change against the issue and the project's contributing guide. Once it passes, Seraph rebuilds the change outside the VM from the reviewed diff and opens the pull request from the user's GitHub account. The Automation page sets how much goes out: pull requests per day, and open pull requests in total and per project.

The agent that wrote a pull request stays with it. It answers maintainers, fixes failing checks and resolves conflicts until the pull request is merged or closed. The few things only a person can do, such as signing a contributor agreement, go to the Blockers page.

## How it's built

![Where everything runs](docs/architecture.svg)

A Python backend and a React web app run on the host computer. Anything downloaded from the internet runs only inside a VM.

| Folder | What it does |
|---|---|
| [github_searcher/](github_searcher/) | The engine: finds and measures projects (`explore.py`, `repo_signals.py`), checks issues (`issue_tags.py`), runs jobs and agents (`jobs.py`, `agents.py`, `agent/`), keeps drafts and tracks pull requests (`inbox.py`, `pr_tracking.py`) |
| [sandbox/](sandbox/) | The VMs: creates and runs them (`vms.py`, `vm.py`), shares desktops between agents (`vm_queue.py`), builds images from one `image.yaml` (`image_build.py`) |
| [backend/](backend/) | FastAPI server: one file per page, and a WebSocket that pushes live updates (`app.py`) |
| [frontend/](frontend/) | React and TypeScript web app: Dashboard, Pull requests, Repositories, Blockers, Virtual machines, Automation |
| [deploy/](deploy/) | Installs each release to a separate live copy and rolls back one that fails |
| [tests/](tests/) | pytest suite, run by CI on every push |

Seraph also maintains itself. Agents report problems with how the app made them work, and every evening Claude Code fixes them, each with a regression test. A fix that passes the tests and the build becomes a release, which first starts on a copy of the data and is rolled back if it fails in its first minutes.

Built with Python 3.14, FastAPI, React 19, TypeScript, Vite, Tailwind CSS, Incus, TigerVNC, noVNC and the Claude Agent SDK.

## Safety

- Agents never run code on the host. Every build, install and test happens in a VM that can reach the internet but not the local network.
- Tokens are set in Settings and kept in AWS Secrets Manager. They never reach the browser, an agent or a VM, and any secret that shows up in an agent's output is replaced with `[hidden]`.
- What is sent is what was reviewed. The pull request is rebuilt from the reviewed diff, never pushed from the VM, and a diff that contains a secret is refused.
- Text from GitHub is treated as data, not instructions. Judgments about it, such as the issue checks, run with no tools at all.
- The app listens only on 127.0.0.1.

## Contribution rules

- Works only where the AI policy welcomes AI or accepts it with disclosure.
- Leaves an issue alone if someone else is assigned, has an open pull request, posted a fix or said they will send one.
- Follows each project's contributing guide and pull request template, however long.
- Replies only to maintainers and human reviewers, once per round.
- Deletes branches of merged pull requests and forks it no longer uses.

## Running it

You need Linux with systemd, Incus with KVM, Python 3.14 with [uv](https://docs.astral.sh/uv/), Node.js 22+, a Claude Code token (`claude setup-token`) and a GitHub token that can read public repos. Set up the Incus network first: see [Setup](docs/setup.md).

```bash
cp .env.example .env
./run.sh                # http://localhost:5173
```

Then add the tokens under Settings → Secrets, build an image and a VM under Virtual machines, sign in with GitHub under Settings → Account, and turn things on under Automation.

More: [Setup](docs/setup.md) · [How it works](docs/how-it-works.md) · [Sandbox VMs](docs/sandbox.md) · [Security](docs/security.md) · [Live copy](docs/live-copy.md) · [Development](docs/development.md)

---

<div align="center">
<sub>Made by <a href="https://github.com/shu-chen-dot-ca">Shu Chen</a></sub>
</div>
