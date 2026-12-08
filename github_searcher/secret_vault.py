"""Where the app's secrets are kept: in AWS Secrets Manager, or on this computer when AWS isn't set up here. Never in a
file of the repo. Settings → Secrets (frontend/src/Secrets.tsx, backend/secrets_api.py) and Settings → Account
(github_account.py) add, replace and remove them. setup() sets a computer up in the terminal:

    uv run python -m github_searcher.secret_vault     # deploy/setup-server.sh runs it too

The secrets:
- GITHUB_ACCOUNT_TOKEN: your GitHub account's classic token, which sends PRs and comments as you (github_account.py).
- GITHUB_TOKEN, GITHUB_TOKEN_2, ...: the search tokens (token_balancer.py).
- CLAUDE_CODE_OAUTH_TOKEN, CLAUDE_CODE_OAUTH_TOKEN_2, ...: the agents' Claude logins (one per Claude account). One of
  them is in use (below).
- CLAUDE_CODE_OAUTH_TOKEN_VM: the Claude login of Fix all's Claude Code in a VM (problem_fixes.py). Without it, Fix all
  uses the agents' one in use.
With them, two values that are no secret but that every computer needs: SERAPH_REPO, this repo on GitHub (owner/name),
for updates and Fix all (projects.py), and CLAUDE_TOKENS, the Claude tokens' names and limits (the text of CLAUDE_PATH).
is_token() tells the tokens.

AWS: the profile PROFILE in ~/.aws/credentials (its access key) and ~/.aws/config (its region), which setup() writes.
It should be an IAM user's that may only use secrets named seraph/* (docs/security.md has the policy). The values are
one secret, SECRET_NAME, a JSON object of name → value, and none of them is on this computer's disk. AWS has the last
word: at every start CLAUDE_PATH is written from it, so every computer with the profile starts the same, whatever its
data/ had. Every change goes to AWS as it is made (put(), which makes the secret the first time); another running copy
sees it at its next start. Without the profile, they are in DATA_DIR/secrets.json ({name: value}, only this
computer's user may read it).

At import they are read once and go into os.environ, in memory only: token_balancer.py reads the search tokens there
(it imports this first), and the agents' Claude Code gets its token from it. Your account's token never goes there
(every program the app starts would get it): github_account.py reads it from VALUES, which keeps all of them. When AWS
can't be reached (no internet yet after a reboot or a power cut), the app waits: it says why and asks again every
RETRY_SECONDS until AWS answers, then starts. Nothing falls back to disk.

The agents' Claude tokens: only the one in use goes into os.environ, as CLAUDE_CODE_OAUTH_TOKEN, where every Claude Code
the app starts (agents, judgments) reads it, so a switch applies from the next run on. Which one is in use, the name you
gave each and the usage limit Claude last reported on each are in CLAUDE_PATH (no secret there): {"in_use":
"CLAUDE_CODE_OAUTH_TOKEN_2" | None, "names": {token: name}, "limits": {token: Claude's words}, "limited_at": {token:
when}}. use_claude() switches (Use in Settings → Secrets), name_claude() names one, and mark_limit() keeps what a run on
a token said about its usage limit ("You've hit your weekly limit · resets Nov 25, 7am (America/New_York)") until a run
there goes through again, or its reset time passes (status()). A limit on the one in use switches to the next one by
itself.

save() sets or removes one token, where they are kept, and in os.environ. put() changes one value in AWS. One change at a
time is enough: they come from your own clicks.
"""

import json
import os
import re
import time
from datetime import UTC, datetime, timedelta
from getpass import getpass
from pathlib import Path
from urllib.parse import quote
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import boto3
import httpx
from botocore.exceptions import BotoCoreError, ClientError

PROJECT_ROOT = Path(__file__).resolve().parent.parent
# DATA_DIR in the environment: the tests' and a release check's own data folder.
DATA_DIR = PROJECT_ROOT / os.environ.get("DATA_DIR", str(Path.home() / "seraph" / "data"))
SECRETS_PATH = DATA_DIR / "secrets.json"
# The AWS profile with the access key and region, and the secret it reads.
PROFILE = "seraph"
SECRET_NAME = "seraph/secrets"
# How long the app waits before asking AWS again, when it can't be reached at start.
RETRY_SECONDS = 15
# The agents' Claude tokens: which is in use, their names and limits (module docstring).
CLAUDE_PATH = DATA_DIR / "claude_tokens.json"
CLAUDE = "CLAUDE_CODE_OAUTH_TOKEN"
# Your GitHub account's token: never in os.environ (module docstring).
ACCOUNT = "GITHUB_ACCOUNT_TOKEN"
# What a new classic token for your account needs: about all you can do on github.com yourself. delete_repo: only for
# your forks that nothing uses anymore (github_account.py manage's delete_fork).
ACCOUNT_TOKEN_URL = "https://github.com/settings/tokens/new?scopes=repo,workflow,read:org,gist,notifications,user,delete_repo&description=Seraph"


def is_token(name: str) -> bool:
    """The secrets Settings sets: GITHUB_ACCOUNT_TOKEN, GITHUB_TOKEN, GITHUB_TOKEN_<n>, CLAUDE_CODE_OAUTH_TOKEN,
    CLAUDE_CODE_OAUTH_TOKEN_<n> and CLAUDE_CODE_OAUTH_TOKEN_VM."""
    if name in [ACCOUNT, "GITHUB_TOKEN", CLAUDE, "CLAUDE_CODE_OAUTH_TOKEN_VM"]:
        return True
    if name.startswith(CLAUDE + "_") and name.removeprefix(CLAUDE + "_").isdigit():
        return True
    return name.startswith("GITHUB_TOKEN_") and name.removeprefix("GITHUB_TOKEN_").isdigit()


# None: on this computer. Else {"region", "secret_name"}.
SETTINGS = None
CLIENT = None
VALUES = {}
# The tests never read the vault or the tokens (tests/conftest.py sets SERAPH_TESTS=1): they run as on a new computer.
# Neither does setup() (python -m): it reads AWS itself.
if os.environ.get("SERAPH_TESTS") != "1" and __name__ != "__main__":
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    if PROFILE in boto3.Session().available_profiles:
        session = boto3.Session(profile_name=PROFILE)
        SETTINGS = {"region": session.region_name, "secret_name": SECRET_NAME}
        CLIENT = session.client("secretsmanager")
    elif SECRETS_PATH.is_file():
        VALUES = json.loads(SECRETS_PATH.read_text())
# Until AWS answers: the app can do nothing without its secrets, so it waits (module docstring).
while SETTINGS is not None:
    try:
        VALUES = json.loads(CLIENT.get_secret_value(SecretId=SECRET_NAME)["SecretString"])
        break
    except CLIENT.exceptions.ResourceNotFoundException:
        # Not made yet: the first value saved makes it (put()).
        break
    except (BotoCoreError, ClientError) as error:
        print(f"Can't reach the vault (AWS Secrets Manager, {SETTINGS['region']}): {error}. Trying again in {RETRY_SECONDS} s.", flush=True)
        time.sleep(RETRY_SECONDS)
# The search tokens and Fix all's Claude login, for token_balancer.py and Fix all. The agents' Claude logins don't go in
# here: only the one in use does, as CLAUDE_CODE_OAUTH_TOKEN (use_claude(), at the bottom of this file). Your account's
# never does.
for name, value in VALUES.items():
    if name == ACCOUNT or name == CLAUDE or (name.startswith(CLAUDE + "_") and name.removeprefix(CLAUDE + "_").isdigit()):
        continue
    if is_token(name):
        os.environ[name] = value
# Read from CLAUDE_PATH at the bottom of this file, once AWS had its say.
CLAUDE_SETTINGS = {"in_use": None, "names": {}, "limits": {}, "limited_at": {}}


def claude_tokens() -> list[str]:
    """The agents' Claude tokens that are set, in order: CLAUDE_CODE_OAUTH_TOKEN, then CLAUDE_CODE_OAUTH_TOKEN_2, _3, ..."""
    numbered = []
    for name, value in VALUES.items():
        if value == "":
            continue
        if name == CLAUDE:
            numbered.append((1, name))
        elif name.startswith(CLAUDE + "_") and name.removeprefix(CLAUDE + "_").isdigit():
            numbered.append((int(name.removeprefix(CLAUDE + "_")), name))
    numbered.sort()
    return [name for number, name in numbered]


def use_claude(name: str | None = None) -> None:
    """Puts one of the agents' Claude tokens in use: name, else the one in use already, else (none yet, or it was
    removed) the first one set. It goes in os.environ as CLAUDE_CODE_OAUTH_TOKEN: every Claude Code the app starts from
    now on runs on it, and a connected agent connects again on it at its next turn. ValueError: no such token."""
    tokens = claude_tokens()
    if name is not None and name not in tokens:
        raise ValueError(f"No Claude Code token {name}.")
    in_use = name
    if in_use is None:
        in_use = CLAUDE_SETTINGS["in_use"]
    if in_use not in tokens and tokens:
        in_use = tokens[0]
    if in_use not in tokens:
        in_use = None
    if in_use is None:
        os.environ.pop(CLAUDE, None)
    else:
        os.environ[CLAUDE] = VALUES[in_use]
    # The names and limits of removed tokens go with them.
    names = {}
    for token, text in CLAUDE_SETTINGS["names"].items():
        if token in tokens:
            names[token] = text
    limits = {}
    for token, text in CLAUDE_SETTINGS["limits"].items():
        if token in tokens:
            limits[token] = text
    limited_at = {}
    for token, at in CLAUDE_SETTINGS["limited_at"].items():
        if token in tokens:
            limited_at[token] = at
    changed = {"in_use": in_use, "names": names, "limits": limits, "limited_at": limited_at}
    if changed == CLAUDE_SETTINGS:
        return
    CLAUDE_SETTINGS.update(changed)
    CLAUDE_PATH.write_text(json.dumps(CLAUDE_SETTINGS, indent=2))
    if SETTINGS is not None:
        put("CLAUDE_TOKENS", json.dumps(CLAUDE_SETTINGS, indent=2))


def name_claude(name: str, text: str) -> None:
    """Names one of the agents' Claude tokens (the account it belongs to); "" takes the name off. ValueError: no such
    token."""
    if name not in claude_tokens():
        raise ValueError(f"No Claude Code token {name}.")
    if text == "":
        CLAUDE_SETTINGS["names"].pop(name, None)
    else:
        CLAUDE_SETTINGS["names"][name] = text
    CLAUDE_PATH.write_text(json.dumps(CLAUDE_SETTINGS, indent=2))
    if SETTINGS is not None:
        put("CLAUDE_TOKENS", json.dumps(CLAUDE_SETTINGS, indent=2))


def mark_limit(token: str | None, text: str | None) -> None:
    """A Claude run on token (the one in use when it started) ended on its usage limit (text: Claude's words, with when
    it resets), or (None) one went through: Settings → Secrets shows the limit on that token until then. A limit on the
    one in use puts the next one in use: the first after it without a limit, else simply the next one (only a run that
    goes through takes a limit off, so one whose limit has reset gets found that way)."""
    tokens = claude_tokens()
    if token not in tokens:
        return
    if CLAUDE_SETTINGS["limits"].get(token) != text:
        if text is None:
            CLAUDE_SETTINGS["limits"].pop(token, None)
            CLAUDE_SETTINGS["limited_at"].pop(token, None)
        else:
            CLAUDE_SETTINGS["limits"][token] = text
            CLAUDE_SETTINGS["limited_at"][token] = datetime.now(UTC).isoformat()
        CLAUDE_PATH.write_text(json.dumps(CLAUDE_SETTINGS, indent=2))
        if SETTINGS is not None:
            put("CLAUDE_TOKENS", json.dumps(CLAUDE_SETTINGS, indent=2))
    if text is None or token != CLAUDE_SETTINGS["in_use"] or len(tokens) == 1:
        return
    start = tokens.index(token)
    after = tokens[start + 1:] + tokens[:start]
    next_one = after[0]
    for name in after:
        if name not in CLAUDE_SETTINGS["limits"]:
            next_one = name
            break
    use_claude(next_one)


def status() -> dict:
    """What Settings → Secrets shows: where they are, the tokens set (each with its last 4 characters only), which
    secrets are still on this computer, and the agents' Claude tokens' "claude" (CLAUDE_SETTINGS). Never a whole
    value."""
    # A limit whose reset time has passed is over, also on a token not in use, where no run says so: "resets 1:10am
    # (America/New_York)" is the first 1:10am after it was hit, "resets Nov 25, 7am (...)" that day.
    over = False
    for token, text in list(CLAUDE_SETTINGS["limits"].items()):
        found = re.search(r"resets (?:([A-Z][a-z]{2}) (\d{1,2}), )?(\d{1,2})(?::(\d{2}))?(am|pm) \(([^)]+)\)", text)
        hit_at = CLAUDE_SETTINGS["limited_at"].get(token)
        if found is None or hit_at is None:
            continue
        month, day, hour, minute, half, zone = found.groups()
        try:
            hit = datetime.fromisoformat(hit_at).astimezone(ZoneInfo(zone))
        except (ZoneInfoNotFoundError, ValueError):
            continue
        hour = int(hour) % 12
        if half == "pm":
            hour += 12
        reset = hit.replace(hour=hour, minute=int(minute or 0), second=0, microsecond=0)
        if month is not None:
            reset = reset.replace(month=datetime.strptime(month, "%b").month, day=int(day))
            if reset < hit - timedelta(days=1):
                reset = reset.replace(year=reset.year + 1)
        elif reset <= hit:
            reset += timedelta(days=1)
        if datetime.now(UTC) >= reset:
            del CLAUDE_SETTINGS["limits"][token]
            del CLAUDE_SETTINGS["limited_at"][token]
            over = True
    if over:
        CLAUDE_PATH.write_text(json.dumps(CLAUDE_SETTINGS, indent=2))
    if over and SETTINGS is not None:
        put("CLAUDE_TOKENS", json.dumps(CLAUDE_SETTINGS, indent=2))
    tokens = []
    for name, value in VALUES.items():
        if is_token(name) and value != "":
            tokens.append({"name": name, "end": value[-4:]})
    on_disk = []
    if SECRETS_PATH.is_file():
        for name, value in json.loads(SECRETS_PATH.read_text()).items():
            if value != "":
                on_disk.append(name)
    if SETTINGS is None:
        return {"kind": "computer", "tokens": tokens, "on_disk": on_disk, "claude": CLAUDE_SETTINGS}
    region = SETTINGS["region"]
    return {
        "kind": "aws",
        "tokens": tokens,
        "on_disk": on_disk,
        "claude": CLAUDE_SETTINGS,
        "region": region,
        "secret_name": SECRET_NAME,
        "names": sorted(VALUES),
        # The secret's page in the AWS console.
        "console_url": f"https://{region}.console.aws.amazon.com/secretsmanager/secret?name={quote(SECRET_NAME, safe='')}&region={region}",
    }


def save(name: str, value: str | None) -> None:
    """Sets one token (is_token), in AWS or in DATA_DIR/secrets.json, then in os.environ; None removes it. ValueError
    says why not."""
    if not is_token(name):
        raise ValueError(f"{name} isn't one of the tokens Settings keeps.")
    if SETTINGS is not None:
        put(name, value)
    else:
        values = dict(VALUES)
        if value is None:
            values.pop(name, None)
        else:
            values[name] = value
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        # Only this computer's user may read it, from the first byte on.
        temporary = SECRETS_PATH.with_name("secrets.json.tmp")
        descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        os.chmod(temporary, 0o600)
        with os.fdopen(descriptor, "w") as file:
            file.write(json.dumps(values, indent=2))
        temporary.replace(SECRETS_PATH)
        VALUES.clear()
        VALUES.update(values)
    # One of the agents' Claude tokens: only the one in use is in os.environ (use_claude), and a new first one, or the
    # one in use removed, puts another in use. Your account's never goes there.
    if name == CLAUDE or (name.startswith(CLAUDE + "_") and name.removeprefix(CLAUDE + "_").isdigit()):
        use_claude()
    elif name == ACCOUNT:
        return
    elif value is None:
        os.environ.pop(name, None)
    else:
        os.environ[name] = value


def put(name: str, value: str | None) -> None:
    """Keeps one value in AWS, and makes the secret the first time; None removes it. ValueError says why AWS didn't take
    it."""
    exists = True
    try:
        values = json.loads(CLIENT.get_secret_value(SecretId=SECRET_NAME)["SecretString"])
    except CLIENT.exceptions.ResourceNotFoundException:
        exists = False
        values = {}
    except (BotoCoreError, ClientError) as error:
        raise ValueError(f"AWS Secrets Manager didn't take it: {error}") from None
    if value is None:
        values.pop(name, None)
    else:
        values[name] = value
    try:
        if exists:
            CLIENT.put_secret_value(SecretId=SECRET_NAME, SecretString=json.dumps(values))
        else:
            CLIENT.create_secret(Name=SECRET_NAME, Description="Seraph's secrets (github_searcher/secret_vault.py)", SecretString=json.dumps(values))
    except (BotoCoreError, ClientError) as error:
        raise ValueError(f"AWS Secrets Manager didn't take it: {error}") from None
    VALUES.clear()
    VALUES.update(values)


def setup() -> None:
    """Sets this computer up, in the terminal: the AWS profile when it isn't here yet (asks for the access key and the
    region, and writes them to ~/.aws/credentials and ~/.aws/config, only this computer's user may read them), then
    asks for each value the secret doesn't have yet, one by one. Enter skips one: Settings can add it later.
    SERAPH_REPO in the environment answers that question (deploy/setup-server.sh knows it)."""
    aws = Path.home() / ".aws"
    if PROFILE not in boto3.Session().available_profiles:
        print("The AWS access key of an IAM user that may only use secrets named seraph/* (docs/security.md).")
        key_id = ""
        while key_id == "":
            key_id = input("Access key ID: ").strip()
        key = ""
        while key == "":
            key = getpass("Secret access key: ").strip()
        region = input("Region (Enter: us-east-1): ").strip()
        if region == "":
            region = "us-east-1"
        aws.mkdir(mode=0o700, exist_ok=True)
        descriptor = os.open(aws / "credentials", os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        with os.fdopen(descriptor, "a") as file:
            file.write(f"\n[{PROFILE}]\naws_access_key_id = {key_id}\naws_secret_access_key = {key}\n")
        with open(aws / "config", "a") as file:
            file.write(f"\n[profile {PROFILE}]\nregion = {region}\n")
    session = boto3.Session(profile_name=PROFILE)
    client = session.client("secretsmanager")
    exists = True
    try:
        values = json.loads(client.get_secret_value(SecretId=SECRET_NAME)["SecretString"])
    except client.exceptions.ResourceNotFoundException:
        exists = False
        values = {}
    except (BotoCoreError, ClientError) as error:
        raise SystemExit(f"Can't read {SECRET_NAME} in AWS Secrets Manager: {error}\nThe key and region are under [{PROFILE}] in ~/.aws/credentials and ~/.aws/config.")
    before = dict(values)

    if values.get("SERAPH_REPO", "") == "":
        repo = os.environ.get("SERAPH_REPO", "").strip()
        if repo == "":
            repo = input("Seraph's repository on GitHub (owner/name): ").strip()
        if repo != "":
            values["SERAPH_REPO"] = repo

    if values.get(ACCOUNT, "") == "":
        print(f"Your GitHub account's token: a classic token, made at {ACCOUNT_TOKEN_URL}")
    while values.get(ACCOUNT, "") == "":
        token = getpass("GitHub token (your account): ").strip()
        if token == "":
            break
        headers = {"Accept": "application/vnd.github+json", "Authorization": f"Bearer {token}"}
        response = httpx.get("https://api.github.com/user", headers=headers, timeout=30)
        if response.status_code != 200:
            print(f"GitHub doesn't accept it ({response.status_code}). Paste it again, or press Enter to skip.")
            continue
        print(f"  @{response.json()['login']}, scopes: {response.headers.get('x-oauth-scopes', '')}")
        values[ACCOUNT] = token

    if values.get("GITHUB_TOKEN", "") == "":
        token = getpass("GitHub token for searches (Enter: your account's): ").strip()
        if token == "":
            token = values.get(ACCOUNT, "")
        if token != "":
            values["GITHUB_TOKEN"] = token

    if values.get(CLAUDE, "") == "":
        token = getpass("Claude Code token for the agents (claude setup-token makes one): ").strip()
        if token != "":
            values[CLAUDE] = token

    if values.get("CLAUDE_CODE_OAUTH_TOKEN_VM", "") == "":
        token = getpass("Claude Code token for Fix all (Enter: the agents' one): ").strip()
        if token != "":
            values["CLAUDE_CODE_OAUTH_TOKEN_VM"] = token

    if values != before and exists:
        client.put_secret_value(SecretId=SECRET_NAME, SecretString=json.dumps(values))
    if values != before and not exists:
        client.create_secret(Name=SECRET_NAME, Description="Seraph's secrets (github_searcher/secret_vault.py)", SecretString=json.dumps(values))
    print(f"In AWS Secrets Manager ({SECRET_NAME}, {session.region_name}): {', '.join(sorted(values)) or 'nothing yet'}")


# What goes with the secrets in AWS (module docstring): AWS has the last word at every start, and the file goes there
# from this computer when AWS doesn't have it yet. Here, below put().
if SETTINGS is not None and "CLAUDE_TOKENS" in VALUES:
    CLAUDE_PATH.write_text(VALUES["CLAUDE_TOKENS"])
elif SETTINGS is not None and CLAUDE_PATH.is_file():
    put("CLAUDE_TOKENS", CLAUDE_PATH.read_text())
if os.environ.get("SERAPH_TESTS") != "1" and __name__ != "__main__" and CLAUDE_PATH.is_file():
    CLAUDE_SETTINGS.update(json.loads(CLAUDE_PATH.read_text()))
# The agents' Claude token in use goes in os.environ (here, below the functions it needs).
use_claude()


if __name__ == "__main__":
    setup()
