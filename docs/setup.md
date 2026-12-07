# Setup

Seraph runs on a server: a plain Debian computer that stays on. Your own computer is for development (`./run.sh`). Every token lives in [AWS Secrets Manager](security.md#secrets-in-aws-secrets-manager), so a computer only needs one AWS access key.

## What you need

| | Where it comes from |
|---|---|
| **AWS access key** and its **region** | AWS console → IAM → Users → **Create user** (no console access), with the [inline policy](security.md#secrets-in-aws-secrets-manager). Then the user → **Security credentials** → **Create access key** → *Application running outside AWS*. The region is where the secret goes, e.g. `us-east-1`. |
| **GitHub token** for your account | [New classic token](https://github.com/settings/tokens/new?scopes=repo,workflow,read:org,gist,notifications,user,delete_repo&description=Seraph), scopes already ticked. Pull requests and comments go out as this account. It must be classic: GitHub doesn't let fine-grained tokens open pull requests on other people's projects. |
| **GitHub tokens** for searches | Optional. Classic tokens with no scopes, ideally from other accounts: more of them make searches faster. Without one, searches use your account's token. |
| **Claude Code token** | `claude setup-token` on any computer with Claude Code, one per Claude account. A second one for Fix all is optional. |
| **The server** | Debian 12 or 13 with virtualization on in the BIOS (`/dev/kvm`), a user with sudo, and SSH. Each VM takes 8 GB of memory and Seraph keeps 8 GB free. |

The first time, you type the tokens in once. After that they come from AWS, so another computer asks only for the AWS key.

## Server

From a clone of this repo:

```bash
scp deploy/setup-server.sh you@server:
ssh -t you@server bash setup-server.sh owner/name      # this repo on GitHub
```

[`deploy/setup-server.sh`](../deploy/setup-server.sh) installs what Seraph needs (Incus from Zabbly, Node.js 22, uv), sets up the VMs' network, installs the latest release in `~/seraph`, asks for the AWS key and any token AWS doesn't have yet, and starts Seraph as a service that starts with the server. Running it again is safe.

The repo needs one release first: every push to `main` that passes CI is one ([Live copy](live-copy.md)).

Open it from your own computer:

```bash
ssh -L 8001:127.0.0.1:8001 you@server      # then http://localhost:8001
```

The log: `journalctl --user -u seraph -f` on the server.

## Your computer

Linux with systemd, [Incus](https://linuxcontainers.org/incus/) with KVM (the same network as the script sets up), [uv](https://docs.astral.sh/uv/) and Node.js 22+.

```bash
uv run python -m github_searcher.secret_vault      # once: the same AWS key, nothing else when AWS has the tokens
./run.sh                                           # http://localhost:5173, reloads as you edit, Ctrl+C stops
```

It runs on its own data (`~/seraph/data`) and VMs, with the same tokens as the server. Keep Automation off here, or both copies work on the same issues.

## First steps

1. **Virtual machines → Images → New image → Save and build**, then **Make default**.
2. **Virtual machines → New VM.**
3. **Settings → Automation**, then the Explore and Repositories cards.

Tokens change in Settings: **Account** for your account's token, **Secrets** for the rest. Both write to AWS.
