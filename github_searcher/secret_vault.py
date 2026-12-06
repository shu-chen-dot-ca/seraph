"""Where the app's secrets are kept: on this computer (the default) or in AWS Secrets Manager, never in .env. Settings →
Secrets (frontend/src/Secrets.tsx, backend/secrets_api.py) adds, replaces and removes the tokens, and moves them all to
AWS.

The secrets, and where each is on this computer:
- GITHUB_TOKEN, GITHUB_TOKEN_2, ...: the search tokens (token_balancer.py), in DATA_DIR/secrets.json.
- CLAUDE_CODE_OAUTH_TOKEN, CLAUDE_CODE_OAUTH_TOKEN_2, ...: the agents' Claude logins (one per Claude account), in
  DATA_DIR/secrets.json. One of them is in use (below).
- CLAUDE_CODE_OAUTH_TOKEN_VM: the Claude login of Fix all's Claude Code in a VM (problem_fixes.py), in
  DATA_DIR/secrets.json. Without it, Fix all uses the agents' one in use.
- GITHUB_SIGN_IN_TOKEN: your GitHub sign-in (github_account.py), the "token" of DATA_DIR/github_account.json.
- GITHUB_APP_CLIENT_SECRET: the sign-in app's client secret, the "client_secret" of DATA_DIR/github_app.json.
DATA_DIR/secrets.json is {name: value}, and only this computer's user may read it. is_token() tells the first three,
the ones Settings sets (save()).

In AWS they are one secret, SECRET_NAME, a JSON object of name → value, and none of them is on this computer's disk.
What goes with them is in the secret too, as the text of its file here (no secret in it then): your GitHub account
(GITHUB_ACCOUNT, DATA_DIR/github_account.json), the sign-in app (GITHUB_APP, DATA_DIR/github_app.json) and the Claude
tokens' names and limits (CLAUDE_TOKENS, CLAUDE_PATH). AWS has the last word: at every start those files are written
from it (one it doesn't have yet goes there), so a computer signed in to AWS starts like the others, whatever its data/
had. Every change goes to AWS as it is made.
DATA_DIR/secret_vault.json says they are there: {"kind": "aws", "region", "secret_name", "moved_at"}. Without that file
they are on this computer. The one key left here is the AWS access key that reads the secret, kept in the system
keyring (GNOME Keyring: encrypted, unlocked when you log in) with secret-tool under KEYRING_ITEM, never in a file. It
should be an IAM user's that may only use secrets named seraph/* (docs/security.md has the policy).

At import the tokens are read once, from AWS or from DATA_DIR/secrets.json, and go into os.environ, in memory only:
token_balancer.py reads them there (it imports this first), and the agents' Claude Code gets them from it. VALUES keeps
all of them, for github_account.py. When AWS or the keyring can't be reached (no internet yet after a reboot or a power
cut, the keyring still locked until you log in), the app waits: it says why and asks again every RETRY_SECONDS until
both answer, then starts. Nothing falls back to disk.

The agents' Claude tokens are the exception: only the one in use goes into os.environ, as CLAUDE_CODE_OAUTH_TOKEN, where
every Claude Code the app starts (agents, judgments) reads it, so a switch applies from the next run on. Which one is in
use, the name you gave each and the usage limit Claude last reported on each are in CLAUDE_PATH (no secret there):
{"in_use": "CLAUDE_CODE_OAUTH_TOKEN_2" | None, "names": {token: name}, "limits": {token: Claude's words}, "limited_at":
{token: when}}. use_claude() switches (Use in Settings → Secrets), name_claude() names one, and mark_limit() keeps what a
run on a token said about its usage limit ("You've hit your weekly limit · resets Nov 25, 7am (America/New_York)") until
a run there goes through again, or its reset time passes (status()). A limit on the one in use switches to the next one
by itself.

save() sets or removes one token, where they are kept, and in os.environ. move() signs this computer in to AWS: it adds
what is on this computer to the secret (only the names the secret doesn't have yet: another computer that signed in
first keeps its tokens, sign-in and names), reads the secret back to check it, keeps the access key in the keyring, and
only then takes everything from AWS, like a start: secrets.json goes, and the files are written from it. put() changes
one value in AWS (signing in and out,
github_account.py). One change at a time is enough: they come from your own clicks.

    python -m github_searcher.secret_vault     # where they are kept, and which are still on this computer
"""

import json
import os
import re
import shutil
import subprocess
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import quote
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import boto3
from botocore.exceptions import BotoCoreError, ClientError
from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
# override: the backend reloads itself on code changes, and .env changes should apply then too.
load_dotenv(PROJECT_ROOT / ".env", override=True)

DATA_DIR = PROJECT_ROOT / os.environ["DATA_DIR"]
SETTINGS_PATH = DATA_DIR / "secret_vault.json"
SECRETS_PATH = DATA_DIR / "secrets.json"
SECRET_NAME = "seraph/secrets"
# The access key's item in the system keyring: secret-tool's attributes for it. Its value is
# {"access_key_id", "secret_access_key"}.
KEYRING_ITEM = ["app", "seraph", "key", "aws"]
# How long the app waits before asking the keyring or AWS again, when either can't be reached at start.
RETRY_SECONDS = 15
# The agents' Claude tokens: which is in use, their names and limits (module docstring).
CLAUDE_PATH = DATA_DIR / "claude_tokens.json"
CLAUDE = "CLAUDE_CODE_OAUTH_TOKEN"


def is_token(name: str) -> bool:
    """The secrets Settings sets: GITHUB_TOKEN, GITHUB_TOKEN_<n>, CLAUDE_CODE_OAUTH_TOKEN, CLAUDE_CODE_OAUTH_TOKEN_<n> and
    CLAUDE_CODE_OAUTH_TOKEN_VM."""
    if name in ["GITHUB_TOKEN", CLAUDE, "CLAUDE_CODE_OAUTH_TOKEN_VM"]:
        return True
    if name.startswith(CLAUDE + "_") and name.removeprefix(CLAUDE + "_").isdigit():
        return True
    return name.startswith("GITHUB_TOKEN_") and name.removeprefix("GITHUB_TOKEN_").isdigit()


# None: on this computer.
SETTINGS = None
CLIENT = None
VALUES = {}
# The tests never read the vault or the tokens (tests/conftest.py sets SERAPH_TESTS=1): they run as on a new computer.
if os.environ.get("SERAPH_TESTS") != "1":
    if SETTINGS_PATH.is_file():
        SETTINGS = json.loads(SETTINGS_PATH.read_text())
    elif SECRETS_PATH.is_file():
        VALUES = json.loads(SECRETS_PATH.read_text())
# Until both answer: the app can do nothing without its secrets, so it waits (module docstring).
while SETTINGS is not None:
    lookup = subprocess.run(["secret-tool", "lookup", *KEYRING_ITEM], capture_output=True, text=True)
    if lookup.returncode != 0 or lookup.stdout.strip() == "":
        print(
            "Can't reach the vault: the AWS access key isn't in the system keyring, or the keyring is locked (logging in to "
            f"the desktop unlocks it). Trying again in {RETRY_SECONDS} s.",
            flush=True,
        )
        time.sleep(RETRY_SECONDS)
        continue
    key = json.loads(lookup.stdout)
    CLIENT = boto3.client(
        "secretsmanager",
        region_name=SETTINGS["region"],
        aws_access_key_id=key["access_key_id"],
        aws_secret_access_key=key["secret_access_key"],
    )
    try:
        VALUES = json.loads(CLIENT.get_secret_value(SecretId=SETTINGS["secret_name"])["SecretString"])
        break
    except (BotoCoreError, ClientError) as error:
        print(f"Can't reach the vault (AWS Secrets Manager, {SETTINGS['region']}): {error}. Trying again in {RETRY_SECONDS} s.", flush=True)
        time.sleep(RETRY_SECONDS)
# The search tokens and Fix all's Claude login, for token_balancer.py and Fix all. The agents' Claude logins don't go in
# here: only the one in use does, as CLAUDE_CODE_OAUTH_TOKEN (use_claude(), at the bottom of this file).
for name, value in VALUES.items():
    if name == CLAUDE or (name.startswith(CLAUDE + "_") and name.removeprefix(CLAUDE + "_").isdigit()):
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
    account_path = DATA_DIR / "github_account.json"
    if account_path.is_file() and "token" in json.loads(account_path.read_text()):
        on_disk.append("GITHUB_SIGN_IN_TOKEN")
    app_path = DATA_DIR / "github_app.json"
    if app_path.is_file() and "client_secret" in json.loads(app_path.read_text()):
        on_disk.append("GITHUB_APP_CLIENT_SECRET")
    if SETTINGS is None:
        return {"kind": "computer", "tokens": tokens, "on_disk": on_disk, "claude": CLAUDE_SETTINGS}
    region = SETTINGS["region"]
    return {
        "kind": "aws",
        "tokens": tokens,
        "on_disk": on_disk,
        "claude": CLAUDE_SETTINGS,
        "region": region,
        "secret_name": SETTINGS["secret_name"],
        "moved_at": SETTINGS["moved_at"],
        "names": sorted(VALUES),
        # The secret's page in the AWS console.
        "console_url": f"https://{region}.console.aws.amazon.com/secretsmanager/secret?name={quote(SETTINGS['secret_name'], safe='')}&region={region}",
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
    # one in use removed, puts another in use.
    if name == CLAUDE or (name.startswith(CLAUDE + "_") and name.removeprefix(CLAUDE + "_").isdigit()):
        use_claude()
    elif value is None:
        os.environ.pop(name, None)
    else:
        os.environ[name] = value


def move(access_key_id: str, secret_access_key: str, region: str) -> dict:
    """Signs this computer in to AWS (module docstring), then gives status(). What the secret has stays as it is: this
    computer's only fill in what it doesn't have. ValueError says why not; then nothing was removed from this computer."""
    global SETTINGS, CLIENT, VALUES
    access_key_id = access_key_id.strip()
    secret_access_key = secret_access_key.strip()
    region = region.strip()
    # The access key goes in the keyring with secret-tool: without it, the next start couldn't read AWS.
    if access_key_id != "" and shutil.which("secret-tool") is None:
        raise ValueError("secret-tool isn't installed: sudo apt install libsecret-tools (Debian, Ubuntu) or sudo dnf install libsecret (Fedora).")
    client = CLIENT
    if access_key_id != "" or SETTINGS is None:
        if access_key_id == "" or secret_access_key == "" or region == "":
            raise ValueError("Fill in the access key ID, the secret access key and the region.")
        client = boto3.client("secretsmanager", region_name=region, aws_access_key_id=access_key_id, aws_secret_access_key=secret_access_key)
    else:
        region = SETTINGS["region"]

    # What is on this computer, and what an earlier move put in AWS (it goes along when the key is for another region
    # or account). Your GitHub account and the sign-in app go without their secrets, as the text of their files.
    found = dict(VALUES)
    if SECRETS_PATH.is_file():
        for name, value in json.loads(SECRETS_PATH.read_text()).items():
            if value != "":
                found[name] = value
    account_path = DATA_DIR / "github_account.json"
    if account_path.is_file():
        account = json.loads(account_path.read_text())
        if "token" in account:
            found["GITHUB_SIGN_IN_TOKEN"] = account.pop("token")
        found["GITHUB_ACCOUNT"] = json.dumps(account, indent=2)
    app_path = DATA_DIR / "github_app.json"
    if app_path.is_file():
        app = json.loads(app_path.read_text())
        if "client_secret" in app:
            found["GITHUB_APP_CLIENT_SECRET"] = app.pop("client_secret")
        found["GITHUB_APP"] = json.dumps(app, indent=2)
    found["CLAUDE_TOKENS"] = json.dumps(CLAUDE_SETTINGS, indent=2)

    # Into AWS: what the secret has stays (another computer signed in first), this computer's fill in the rest. Made the
    # first time, then read back.
    exists = True
    values = {}
    try:
        values = json.loads(client.get_secret_value(SecretId=SECRET_NAME)["SecretString"])
    except client.exceptions.ResourceNotFoundException:
        exists = False
    except (BotoCoreError, ClientError) as error:
        raise ValueError(f"Couldn't read AWS Secrets Manager: {error}") from None
    for name, value in found.items():
        if name not in values:
            values[name] = value
    try:
        if exists:
            client.put_secret_value(SecretId=SECRET_NAME, SecretString=json.dumps(values))
        else:
            client.create_secret(Name=SECRET_NAME, Description="Seraph's secrets (github_searcher/secret_vault.py)", SecretString=json.dumps(values))
        kept = json.loads(client.get_secret_value(SecretId=SECRET_NAME)["SecretString"])
    except (BotoCoreError, ClientError) as error:
        raise ValueError(f"AWS didn't take them: {error}") from None
    if kept != values:
        raise ValueError("AWS didn't keep them as they were sent.")

    # A new access key goes in the keyring.
    if access_key_id != "":
        key = json.dumps({"access_key_id": access_key_id, "secret_access_key": secret_access_key})
        stored = subprocess.run(["secret-tool", "store", "--label", "Seraph AWS access key", *KEYRING_ITEM], input=key, capture_output=True, text=True)
        if stored.returncode != 0:
            raise ValueError(f"Couldn't keep the access key in the system keyring: {stored.stderr.strip() or 'secret-tool failed'}")

    SETTINGS = {"kind": "aws", "region": region, "secret_name": SECRET_NAME, "moved_at": datetime.now(UTC).isoformat()}
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    SETTINGS_PATH.write_text(json.dumps(SETTINGS, indent=2))
    CLIENT = client
    VALUES = values

    # This computer takes everything from AWS, like a start: the tokens in os.environ (the agents' Claude one by
    # use_claude()), the files written from it with no secret in them, and secrets.json gone.
    for name, value in VALUES.items():
        if name == CLAUDE or (name.startswith(CLAUDE + "_") and name.removeprefix(CLAUDE + "_").isdigit()):
            continue
        if is_token(name):
            os.environ[name] = value
    for name, path in [("GITHUB_ACCOUNT", account_path), ("GITHUB_APP", app_path), ("CLAUDE_TOKENS", CLAUDE_PATH)]:
        if name in VALUES:
            path.write_text(VALUES[name])
    SECRETS_PATH.unlink(missing_ok=True)
    CLAUDE_SETTINGS.update(json.loads(VALUES["CLAUDE_TOKENS"]))
    use_claude()
    # The search tokens from AWS are used from now on. Imported here: token_balancer imports this file first.
    from github_searcher.token_balancer import BALANCER
    BALANCER.load()
    return status()


def put(name: str, value: str | None) -> None:
    """Keeps one secret in AWS; None removes it. ValueError says why AWS didn't take it."""
    try:
        values = json.loads(CLIENT.get_secret_value(SecretId=SETTINGS["secret_name"])["SecretString"])
        if value is None:
            values.pop(name, None)
        else:
            values[name] = value
        CLIENT.put_secret_value(SecretId=SETTINGS["secret_name"], SecretString=json.dumps(values))
    except (BotoCoreError, ClientError) as error:
        raise ValueError(f"AWS Secrets Manager didn't take it: {error}") from None
    VALUES.clear()
    VALUES.update(values)


# What goes with the secrets in AWS (module docstring): AWS has the last word at every start, and a file it doesn't have
# yet goes there from this computer (where they were kept only, before 12-06). Here, below put().
if SETTINGS is not None:
    for name, path in [("GITHUB_ACCOUNT", DATA_DIR / "github_account.json"), ("GITHUB_APP", DATA_DIR / "github_app.json"), ("CLAUDE_TOKENS", CLAUDE_PATH)]:
        if name in VALUES:
            path.write_text(VALUES[name])
        elif path.is_file():
            put(name, path.read_text())
if os.environ.get("SERAPH_TESTS") != "1" and CLAUDE_PATH.is_file():
    CLAUDE_SETTINGS.update(json.loads(CLAUDE_PATH.read_text()))
# The agents' Claude token in use goes in os.environ (here, below the functions it needs).
use_claude()


if __name__ == "__main__":
    print(json.dumps(status(), indent=2))
