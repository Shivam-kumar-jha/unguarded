"""A small notes API. Its tests run every line. Would they notice a missing access check?"""

from typing import Annotated, Any

from fastapi import Depends, FastAPI, Header, HTTPException

app = FastAPI()

USERS: dict[str, dict[str, Any]] = {
    "ann-token": {"id": 1, "name": "Ann", "is_admin": False},
    "ben-token": {"id": 2, "name": "Ben", "is_admin": False},
    "eve-token": {"id": 3, "name": "Eve", "is_admin": True},
}
NOTES: dict[int, dict[str, Any]] = {
    1: {"owner_id": 1, "text": "Ann's note"},
    2: {"owner_id": 2, "text": "Ben's note"},
}


def get_current_user(token: Annotated[str, Header()] = "") -> dict[str, Any]:
    user = USERS.get(token)
    if user is None:
        raise HTTPException(401, "Log in first")
    return user


CurrentUser = Annotated[dict[str, Any], Depends(get_current_user)]


def require_admin(current_user: CurrentUser) -> None:
    if not current_user["is_admin"]:
        raise HTTPException(403, "Admins only")


@app.get("/notes/{note_id}")
def read_note(note_id: int, current_user: CurrentUser) -> dict[str, Any]:
    note = NOTES.get(note_id)
    if note is None or note["owner_id"] != current_user["id"]:
        raise HTTPException(404, "No such note")
    return note


@app.put("/notes/{note_id}")
def edit_note(note_id: int, text: str, current_user: CurrentUser) -> dict[str, Any]:
    note = NOTES.get(note_id)
    if note is None or note["owner_id"] != current_user["id"]:
        raise HTTPException(404, "No such note")
    note["text"] = text
    return note


@app.get("/users", dependencies=[Depends(require_admin)])
def list_users() -> list[str]:
    return [user["name"] for user in USERS.values()]


@app.delete("/notes", dependencies=[Depends(require_admin)])
def delete_all_notes() -> None:
    NOTES.clear()
