"""FastAPI routes with a parameter that is there only to keep others out."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, FastAPI, Header, HTTPException, Security
from fastapi.security import SecurityScopes

ROLES = {"ann": ["read"], "eve": ["read", "write", "admin"]}


class User:
    """Not something FastAPI could read from a request."""

    def __init__(self, name: str):
        self.name = name


def get_current_user(scopes: SecurityScopes, token: Annotated[str, Header()] = "") -> User:
    if token not in ROLES:
        raise HTTPException(401)
    if not set(scopes.scopes) <= set(ROLES[token]):
        raise HTTPException(403)
    return User(token)


async def get_admin(user: User = Depends(get_current_user)) -> User:
    if "admin" not in ROLES[user.name]:
        raise HTTPException(403)
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]
router = APIRouter()


@router.get("/me")
def me(user: CurrentUser) -> str:
    return user.name


@router.get("/news")
def news(_: CurrentUser) -> str:
    return "news"


@router.get("/help")
def help_page(_user: CurrentUser, topic: str = "all") -> str:
    return topic


@router.get("/users")
def users(admin: User = Depends(get_admin), limit: int = 10) -> int:
    return limit


@router.delete("/users")
async def delete_users(limit: int, admin: Annotated[User, Depends(get_admin)]) -> int:
    return limit


@router.get("/logs")
async def logs(*, admin: User = Depends(get_admin)) -> str:
    return "logs"


@router.post("/news")
def write(user: User = Security(get_current_user, scopes=["write"])) -> str:
    return "written"


app = FastAPI()
app.include_router(router)
