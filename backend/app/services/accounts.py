"""Saved-plan ownership: whether this plan belongs to the signed-in account."""
from datetime import datetime, timezone

from fastapi import HTTPException, Request

from .. import auth, workspaces


def account_status(request: Request):
    """Whether sign-in is available, and whether this plan is saved to the signed-in account."""
    workspace = request.headers.get("x-workspace", "").lower()
    user = workspaces.current_user.get()
    return {"sign_in_available": auth.enabled(), "signed_in": user is not None,
            "saved": user is not None and workspaces._owner(workspace) == user}


def claim_workspace(request: Request):
    """Save the current plan to the signed-in account, or return the plan the account already has."""
    user = workspaces.current_user.get()
    if user is None:
        raise HTTPException(status_code=401, detail="Sign in to save your plan.")
    workspace = request.headers.get("x-workspace", "").lower()
    with workspaces._accounts() as db:
        mine = db.execute("SELECT workspace FROM accounts WHERE user_id=?", (user,)).fetchone()
        if mine:
            return {"workspace": mine["workspace"], "switched": mine["workspace"] != workspace}
        taken = db.execute("SELECT user_id FROM accounts WHERE workspace=?", (workspace,)).fetchone()
        if taken:
            raise HTTPException(status_code=409, detail="This plan already belongs to another account.")
        # A simultaneous claim (a double click, or two tabs) may insert first: read what won
        # instead of failing on the unique key.
        inserted = db.execute("INSERT INTO accounts(user_id,workspace,created_at) VALUES(?,?,?) ON CONFLICT DO NOTHING",
                              (user, workspace, datetime.now(timezone.utc).isoformat())).rowcount
        if not inserted:
            mine = db.execute("SELECT workspace FROM accounts WHERE user_id=?", (user,)).fetchone()
            if mine:
                return {"workspace": mine["workspace"], "switched": mine["workspace"] != workspace}
            raise HTTPException(status_code=409, detail="This plan already belongs to another account.")
    workspaces.remember_owner(workspace, user)
    # created: this account is new, so the app can offer a fresh start and a short tour.
    # existing: this browser already had a plan, so the app must ask before clearing anything.
    return {"workspace": workspace, "switched": False, "created": True, "existing": workspaces._workspace_exists(workspace)}
