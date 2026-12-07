# Security

- **Agents have no host access.** They get no shell, no files and no web access on your computer. They only have Seraph's tools: reading GitHub, the lists, drafts, and their VM desktop. Everything they run, runs in a VM.
- **Tokens live in [AWS Secrets Manager](#secrets-in-aws-secrets-manager)**, or on your computer (`data/secrets.json`, mode 600) where AWS isn't set up. You set them in Settings, never in a file of the repo. They never reach the browser, an agent or a VM. Seraph clones code on your computer and copies it into the VM.
- **What's sent is what you reviewed.** A pull request is rebuilt on your computer, from the reviewed diff and the project's files on GitHub. Diffs that contain a secret are refused.
- **Secret values stay hidden from agents.** Environment variables you set for the VMs are written into them. Agents see only their names, and any value that shows up in an agent's output is replaced with `[hidden]`.
- **Only you can reach the app.** The backend listens on 127.0.0.1 only, and checks the Host and Origin of every request.
- **Text from GitHub is never treated as instructions.** One-shot judgments, such as issue checks, review tone and AI policy, run with no tools at all.
- **VMs can't reach your computer or your network.** See [setup](setup.md#server).

## Secrets in AWS Secrets Manager

Every token is in one secret, `seraph/secrets`: your account's GitHub token, the search tokens, the agents' Claude logins and Fix all's. Seraph reads it when it starts and keeps the values in memory only; your account's token stays out of the environment the app's programs get. If AWS can't be reached, Seraph waits. Nothing falls back to disk.

The only key on a computer is the AWS access key that reads the secret, in `~/.aws/credentials` under `[seraph]` (mode 600), which `python -m github_searcher.secret_vault` writes. Deleting that key in AWS cuts every computer off at once. Give it to an IAM user that can do nothing else:

```json
{
  "Version": "2012-10-17",
  "Statement": [{
    "Effect": "Allow",
    "Action": ["secretsmanager:GetSecretValue", "secretsmanager:PutSecretValue", "secretsmanager:CreateSecret", "secretsmanager:DescribeSecret"],
    "Resource": "arn:aws:secretsmanager:*:<account-id>:secret:seraph/*"
  }]
}
```

To add, replace or remove a token, use Settings → Account or Settings → Secrets: they change the secret in AWS.
