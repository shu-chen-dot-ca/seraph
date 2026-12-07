"""Settings → Account: your GitHub account's token (github_searcher/github_account.py has how it works), who it is,
Connect and Disconnect.

- GET /api/github_account: who the token is and what it may do, never the token.
- PUT /api/github_account {"token"}: Connect. The classic token is checked with GitHub first and goes in the vault.
- DELETE /api/github_account: Disconnect. The token leaves the vault.

The token goes one way: nothing ever sends it back. The app then sends PRs and comments as that account
(backend/repo_automation_api.py keep_drafts).
"""

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from backend.shared import github_account, pr_tracking

router = APIRouter(prefix="/api")


class TokenRequest(BaseModel):
    token: str


@router.get("/github_account")
def account_status() -> dict:
    return github_account.status()


@router.put("/github_account")
def connect(body: TokenRequest) -> dict:
    """Checked with GitHub first: a token that can't open PRs is turned down, with why."""
    try:
        account = github_account.connect(body.token)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error))
    # Your PRs from outside the app show up soon too (keep_prs, backend/github_api.py).
    pr_tracking.wanted = True
    return account


@router.delete("/github_account")
def disconnect() -> dict:
    try:
        github_account.disconnect()
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error))
    return github_account.status()
