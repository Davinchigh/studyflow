"""Optional sign-in: whether this plan is saved, and claiming it for an account."""
from fastapi import APIRouter, Request

from ..services import accounts

router = APIRouter()


@router.get("/api/account")
def account(request: Request):
    """Whether sign-in is available, and whether this plan is saved to the signed-in account."""
    return accounts.account_status(request)


@router.post("/api/account/claim")
def claim_workspace(request: Request):
    """Save the current plan to the signed-in account, or return the plan the account already has."""
    return accounts.claim_workspace(request)
