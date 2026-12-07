"""Secrets (github_searcher/secret_vault.py): what status() shows, how save() sets a token from Settings, and how put()
keeps the secrets in AWS Secrets Manager.

AWS is a fake Secrets Manager kept in memory: nothing here reaches AWS. The data folder is in pytest's temporary
folder, never the real one. The module's SETTINGS, CLIENT, VALUES and CLAUDE_SETTINGS start as on a computer that keeps
its secrets itself, and go back after every test."""

import json
import os

import pytest
from botocore.exceptions import ClientError

from github_searcher import secret_vault

# The tokens Settings keeps on this computer, in DATA_DIR/secrets.json.
SECRETS = {
    "GITHUB_TOKEN": "ghp_first",
    "GITHUB_TOKEN_2": "ghp_second",
    "CLAUDE_CODE_OAUTH_TOKEN": "sk-ant-oat-claude",
}
DENIED = {"Error": {"Code": "AccessDeniedException", "Message": "not allowed"}}


class ResourceNotFound(ClientError):
    """What boto3 raises for a secret that isn't there (a ClientError, as in boto3)."""


class FakeSecretsManager:
    """AWS Secrets Manager in memory. refuse: the one call that answers AccessDenied."""

    class exceptions:
        ResourceNotFoundException = ResourceNotFound

    def __init__(self):
        self.secrets = {}
        self.refuse = ""
        self.created = False

    def get_secret_value(self, SecretId):
        if self.refuse == "get_secret_value":
            raise ClientError(DENIED, "GetSecretValue")
        if SecretId not in self.secrets:
            raise ResourceNotFound({"Error": {"Code": "ResourceNotFoundException", "Message": "no such secret"}}, "GetSecretValue")
        return {"SecretString": self.secrets[SecretId]}

    def put_secret_value(self, SecretId, SecretString):
        if self.refuse == "put_secret_value":
            raise ClientError(DENIED, "PutSecretValue")
        self.secrets[SecretId] = SecretString

    def create_secret(self, Name, Description, SecretString):
        if self.refuse == "create_secret":
            raise ClientError(DENIED, "CreateSecret")
        self.secrets[Name] = SecretString
        self.created = True


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    """The data folder in a temporary folder, with the tokens on this computer, read as at import."""
    data = tmp_path / "data"
    data.mkdir()
    monkeypatch.setattr(secret_vault, "PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(secret_vault, "DATA_DIR", data)
    monkeypatch.setattr(secret_vault, "SECRETS_PATH", data / "secrets.json")
    monkeypatch.setattr(secret_vault, "SETTINGS", None)
    monkeypatch.setattr(secret_vault, "CLIENT", None)
    monkeypatch.setattr(secret_vault, "VALUES", dict(SECRETS))
    # The one Claude token set is in use, as use_claude() puts it at import.
    monkeypatch.setattr(secret_vault, "CLAUDE_PATH", data / "claude_tokens.json")
    monkeypatch.setattr(secret_vault, "CLAUDE_SETTINGS", {"in_use": "CLAUDE_CODE_OAUTH_TOKEN", "names": {}, "limits": {}, "limited_at": {}})
    (data / "secrets.json").write_text(json.dumps(SECRETS))
    return tmp_path


@pytest.fixture(autouse=True)
def environment(monkeypatch):
    """The tokens save() puts in os.environ go back to what they were after every test."""
    for name in ["GITHUB_TOKEN", "GITHUB_TOKEN_2", "GITHUB_TOKEN_3", "CLAUDE_CODE_OAUTH_TOKEN", "CLAUDE_CODE_OAUTH_TOKEN_VM", "GITHUB_ACCOUNT_TOKEN"]:
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def in_aws(home, monkeypatch):
    """The secrets in AWS (ca-central-1), read at start: nothing on this computer's disk."""
    aws = FakeSecretsManager()
    aws.secrets[secret_vault.SECRET_NAME] = json.dumps({"GITHUB_TOKEN": "ghp_first"})
    monkeypatch.setattr(secret_vault, "SETTINGS", {"region": "ca-central-1", "secret_name": secret_vault.SECRET_NAME})
    monkeypatch.setattr(secret_vault, "CLIENT", aws)
    monkeypatch.setattr(secret_vault, "VALUES", {"GITHUB_TOKEN": "ghp_first"})
    (home / "data" / "secrets.json").unlink()
    return aws


def test_status_on_this_computer_shows_the_tokens_and_what_is_on_disk():
    assert secret_vault.status() == {
        "kind": "computer",
        "tokens": [
            {"name": "GITHUB_TOKEN", "end": "irst"},
            {"name": "GITHUB_TOKEN_2", "end": "cond"},
            {"name": "CLAUDE_CODE_OAUTH_TOKEN", "end": "aude"},
        ],
        "on_disk": ["GITHUB_TOKEN", "GITHUB_TOKEN_2", "CLAUDE_CODE_OAUTH_TOKEN"],
        "claude": {"in_use": "CLAUDE_CODE_OAUTH_TOKEN", "names": {}, "limits": {}, "limited_at": {}},
    }


def test_status_with_aws_names_the_secret_and_its_console_page(in_aws, monkeypatch):
    monkeypatch.setattr(secret_vault, "VALUES", {"GITHUB_TOKEN": "ghp_first", "CLAUDE_CODE_OAUTH_TOKEN": "sk-ant-oat-claude", "SERAPH_REPO": "owner/seraph"})

    status = secret_vault.status()

    assert status["kind"] == "aws"
    assert status["region"] == "ca-central-1"
    assert status["secret_name"] == "seraph/secrets"
    assert status["names"] == ["CLAUDE_CODE_OAUTH_TOKEN", "GITHUB_TOKEN", "SERAPH_REPO"]
    assert status["tokens"] == [{"name": "GITHUB_TOKEN", "end": "irst"}, {"name": "CLAUDE_CODE_OAUTH_TOKEN", "end": "aude"}]
    assert status["on_disk"] == []
    assert status["console_url"] == "https://ca-central-1.console.aws.amazon.com/secretsmanager/secret?name=seraph%2Fsecrets&region=ca-central-1"


def test_status_never_gives_a_value(in_aws, monkeypatch):
    values = {**SECRETS, "GITHUB_ACCOUNT_TOKEN": "ghp_account", "CLAUDE_CODE_OAUTH_TOKEN_VM": "sk-ant-oat-fix"}
    monkeypatch.setattr(secret_vault, "VALUES", values)

    shown = json.dumps(secret_vault.status())

    for value in values.values():
        assert value not in shown


def test_save_on_this_computer_keeps_the_token_in_secrets_json_only_for_this_user(home):
    secret_vault.save("CLAUDE_CODE_OAUTH_TOKEN_VM", "sk-ant-oat-fix")

    path = home / "data" / "secrets.json"
    assert json.loads(path.read_text()) == {**SECRETS, "CLAUDE_CODE_OAUTH_TOKEN_VM": "sk-ant-oat-fix"}
    assert oct(path.stat().st_mode & 0o777) == "0o600"
    assert secret_vault.VALUES["CLAUDE_CODE_OAUTH_TOKEN_VM"] == "sk-ant-oat-fix"
    assert os.environ["CLAUDE_CODE_OAUTH_TOKEN_VM"] == "sk-ant-oat-fix"


def test_save_none_removes_the_token(home, monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN_2", "ghp_second")

    secret_vault.save("GITHUB_TOKEN_2", None)

    assert "GITHUB_TOKEN_2" not in json.loads((home / "data" / "secrets.json").read_text())
    assert "GITHUB_TOKEN_2" not in secret_vault.VALUES
    assert "GITHUB_TOKEN_2" not in os.environ


def test_save_with_aws_puts_the_token_there_and_nothing_on_disk(in_aws, home):
    secret_vault.save("GITHUB_TOKEN_3", "ghp_third")

    assert json.loads(in_aws.secrets["seraph/secrets"]) == {"GITHUB_TOKEN": "ghp_first", "GITHUB_TOKEN_3": "ghp_third"}
    assert not (home / "data" / "secrets.json").exists()
    assert os.environ["GITHUB_TOKEN_3"] == "ghp_third"


def test_the_account_token_is_kept_but_never_goes_in_the_environment(in_aws):
    # Every program the app starts gets os.environ; the token that sends as you stays in VALUES.
    secret_vault.save("GITHUB_ACCOUNT_TOKEN", "ghp_account")

    assert json.loads(in_aws.secrets["seraph/secrets"])["GITHUB_ACCOUNT_TOKEN"] == "ghp_account"
    assert secret_vault.VALUES["GITHUB_ACCOUNT_TOKEN"] == "ghp_account"
    assert "GITHUB_ACCOUNT_TOKEN" not in os.environ


@pytest.mark.parametrize("name", ["GITHUB_SIGN_IN_TOKEN", "GITHUB_APP_CLIENT_SECRET", "GITHUB_TOKEN_OLD", "SERAPH_REPO", "PATH"])
def test_save_takes_only_the_tokens(home, name):
    with pytest.raises(ValueError, match="isn't one of the tokens"):
        secret_vault.save(name, "value")

    assert json.loads((home / "data" / "secrets.json").read_text()) == SECRETS


def test_put_adds_one_value(in_aws):
    secret_vault.put("GITHUB_ACCOUNT_TOKEN", "ghp_new")

    assert json.loads(in_aws.secrets["seraph/secrets"]) == {"GITHUB_TOKEN": "ghp_first", "GITHUB_ACCOUNT_TOKEN": "ghp_new"}
    assert secret_vault.VALUES == {"GITHUB_TOKEN": "ghp_first", "GITHUB_ACCOUNT_TOKEN": "ghp_new"}


def test_put_makes_the_secret_the_first_time(in_aws):
    in_aws.secrets = {}

    secret_vault.put("GITHUB_TOKEN", "ghp_first")

    assert in_aws.created is True
    assert json.loads(in_aws.secrets["seraph/secrets"]) == {"GITHUB_TOKEN": "ghp_first"}


def test_put_none_removes_one_value(in_aws):
    in_aws.secrets["seraph/secrets"] = json.dumps({"GITHUB_TOKEN": "ghp_first", "GITHUB_ACCOUNT_TOKEN": "ghp_old"})

    secret_vault.put("GITHUB_ACCOUNT_TOKEN", None)

    assert json.loads(in_aws.secrets["seraph/secrets"]) == {"GITHUB_TOKEN": "ghp_first"}
    assert secret_vault.VALUES == {"GITHUB_TOKEN": "ghp_first"}


def test_disconnecting_twice_is_fine(in_aws):
    secret_vault.put("GITHUB_ACCOUNT_TOKEN", None)

    assert json.loads(in_aws.secrets["seraph/secrets"]) == {"GITHUB_TOKEN": "ghp_first"}


def test_naming_a_claude_token_goes_to_aws(in_aws, monkeypatch):
    in_aws.secrets["seraph/secrets"] = json.dumps({"GITHUB_TOKEN": "ghp_first", "CLAUDE_CODE_OAUTH_TOKEN": "sk-ant-oat-claude"})
    monkeypatch.setattr(secret_vault, "VALUES", {"GITHUB_TOKEN": "ghp_first", "CLAUDE_CODE_OAUTH_TOKEN": "sk-ant-oat-claude"})

    secret_vault.name_claude("CLAUDE_CODE_OAUTH_TOKEN", "Work")

    kept = json.loads(json.loads(in_aws.secrets["seraph/secrets"])["CLAUDE_TOKENS"])
    assert kept["names"] == {"CLAUDE_CODE_OAUTH_TOKEN": "Work"}


@pytest.mark.parametrize("refuse", ["get_secret_value", "put_secret_value"])
def test_put_refused_keeps_what_was_there(in_aws, refuse):
    in_aws.refuse = refuse

    with pytest.raises(ValueError, match="didn't take it"):
        secret_vault.put("GITHUB_ACCOUNT_TOKEN", "ghp_new")

    assert json.loads(in_aws.secrets["seraph/secrets"]) == {"GITHUB_TOKEN": "ghp_first"}
    assert secret_vault.VALUES == {"GITHUB_TOKEN": "ghp_first"}
