"""The files in the service account's Drive that are not where they should be.

    uv run python -m scripts.trashed_files [--credentials FILE] [--folder ID]
    uv run python -m scripts.trashed_files --collect someone@example.com
    uv run python -m scripts.trashed_files --delete-collected [--yes]
    uv run python -m scripts.trashed_files --restore-origin
    uv run python -m scripts.trashed_files --restore-from-activity [--yes]
    uv run python -m scripts.trashed_files --restore "SUPERSTAR THEBLACKLABEL"

Two lists, of the files the account can see (with the ``drive.file`` scope,
those the bot created):

* the trash: name, folder, when it was trashed, size and link;
* the orphans: files and folders loose in the account's own Drive root, which is
  where a file lands when it is taken out of the shared folder. Anything inside a
  folder, including other shared folders, is never an orphan (a loose folder is
  one, with everything in it).

With ``--collect EMAIL`` the orphans are moved into a folder named "Orphans" in
the account's own Drive, which is shared view-only with that address (a Drive
root cannot be shared itself). Each file remembers its folder (``origin``), so
``--restore-origin`` can put every file back where it was.

With ``--delete-collected`` every file and folder in the "Orphans" folder is
deleted for good (not moved to the trash; a folder goes with everything inside
it, which the list shows), after you type DELETE to confirm, or with ``--yes``.
Only that folder is touched; the folder itself is kept.

With ``--restore GAME`` every file (not folder) in the "Orphans" folder is moved into the
border folder's subfolder of that name (a game's name, as the bot names its
folders), made if it is not there. Use it before deleting, to undo a collect.

With ``--restore-from-activity`` the folder a file was taken from is read from
Drive's own activity log instead (for files collected before ``origin`` was
remembered). It needs the Drive Activity API enabled in the service account's
Google Cloud project. It only prints what it would move unless ``--yes`` is given.

A file deleted for good, or a trash that was emptied, is gone and cannot be shown.
"""

import argparse
import sys
import time
from typing import Any

from google.oauth2.service_account import Credentials
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

from config import GoogleSettings
from games.media.drive import FOLDER_MIME, RETRIES, SCOPES

FIELDS = (
    "nextPageToken,files(id,name,mimeType,parents,size,trashedTime,"
    "trashingUser(displayName),webViewLink,appProperties,createdTime)"
)


def list_trashed(files: Any) -> list[dict[str, Any]]:
    """Every trashed file, most recently trashed first."""
    found: list[dict[str, Any]] = []
    token = ""
    while True:
        result = files.list(
            q="trashed=true",
            pageToken=token,
            pageSize=100,
            fields=FIELDS,
            orderBy="modifiedTime desc",
        ).execute(num_retries=RETRIES)
        found.extend(result.get("files", []))
        token = result.get("nextPageToken", "")
        if not token:
            break
    return sorted(found, key=lambda f: f.get("trashedTime", ""), reverse=True)


def _all(files: Any, query: str) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    token = ""
    while True:
        result = files.list(
            q=query, pageToken=token, pageSize=100, fields=FIELDS
        ).execute(num_retries=RETRIES)
        found.extend(result.get("files", []))
        token = result.get("nextPageToken", "")
        if not token:
            return found


COLLECT_FOLDER = "Orphans"
ORIGIN = "origin"  # the file property that remembers where a file was taken from


def collect_folder(files: Any) -> str | None:
    """The id of the account's "Orphans" folder, if it has one."""
    found = _all(
        files,
        f"name='{COLLECT_FOLDER}' and 'root' in parents and trashed=false"
        f" and mimeType='{FOLDER_MIME}'",
    )
    return str(found[0]["id"]) if found else None


def list_orphans(files: Any) -> list[dict[str, Any]]:
    """Files and folders sitting loose in the account's own Drive root.

    That is where a file lands when it is taken out of the shared folder. One in
    any folder (the border folder, another shared folder, the "Orphans" folder)
    is somewhere on purpose and is left alone; so is the "Orphans" folder itself.
    """
    # The root cannot be read directly with this scope, but the "root" alias
    # works in a query. Files shared from elsewhere show no parents, so only
    # files owned by the account count.
    mine = "trashed=false and 'me' in owners"
    loose = _all(files, f"'root' in parents and {mine}")
    parentless = [f for f in _all(files, mine) if not f.get("parents")]
    found = {f["id"]: f for f in [*loose, *parentless]}
    found.pop(collect_folder(files) or "", None)
    return list(found.values())


def collect(
    files: Any, permissions: Any, orphans: list[dict[str, Any]], email: str
) -> str:
    """Move the orphans into the "Orphans" folder and share it view-only.

    Returns the folder's link.
    """
    folder = collect_folder(files)
    if folder is None:
        folder = str(
            files.create(
                body={"name": COLLECT_FOLDER, "mimeType": FOLDER_MIME},
                fields="id",
            ).execute(num_retries=RETRIES)["id"]
        )
    for file in orphans:
        files.update(
            fileId=file["id"],
            addParents=folder,
            removeParents=",".join(file.get("parents", [])),
            body={"appProperties": {ORIGIN: ",".join(file.get("parents", []))}},
            fields="id",
        ).execute(num_retries=RETRIES)
    shared = permissions.list(
        fileId=folder, fields="permissions(emailAddress,role)"
    ).execute(num_retries=RETRIES)
    if not any(
        p.get("emailAddress", "").casefold() == email.casefold()
        for p in shared.get("permissions", [])
    ):
        permissions.create(
            fileId=folder,
            body={"type": "user", "role": "reader", "emailAddress": email},
            fields="id",
        ).execute(num_retries=RETRIES)
    link = files.get(fileId=folder, fields="webViewLink").execute(num_retries=RETRIES)
    return str(link.get("webViewLink", folder))


def collected_files(files: Any, *, folders: bool = True) -> list[dict[str, Any]]:
    """What is in the "Orphans" folder: files and, unless ``folders`` is off, folders."""
    folder = collect_folder(files)
    if folder is None:
        return []
    query = f"'{folder}' in parents and trashed=false"
    if not folders:
        query += f" and mimeType!='{FOLDER_MIME}'"
    return _all(files, query)


def restore(files: Any, root: str, game: str) -> int:
    """Move the files in "Orphans" into the border folder's ``game`` subfolder."""
    found = collected_files(files, folders=False)
    if not found:
        return 0
    kept = collect_folder(files)
    folders = _all(
        files, f"'{root}' in parents and trashed=false and mimeType='{FOLDER_MIME}'"
    )
    target = next((str(f["id"]) for f in folders if f["name"] == game), None)
    if target is None:
        target = str(
            files.create(
                body={"name": game, "mimeType": FOLDER_MIME, "parents": [root]},
                fields="id",
            ).execute(num_retries=RETRIES)["id"]
        )
    for file in found:
        files.update(
            fileId=file["id"], addParents=target, removeParents=kept, fields="id"
        ).execute(num_retries=RETRIES)
    return len(found)


def restore_origin(files: Any) -> tuple[int, int]:
    """Move collected files back to the folders they were taken from.

    Returns ``(moved, left)``; a file moved before the origin was remembered, or
    whose folders are gone, is left where it is.
    """
    kept = collect_folder(files)
    moved = left = 0
    for file in collected_files(files):
        origin = [
            p for p in (file.get("appProperties") or {}).get(ORIGIN, "").split(",") if p
        ]
        if not origin:
            left += 1
            continue
        files.update(
            fileId=file["id"],
            addParents=",".join(origin),
            removeParents=kept,
            fields="id",
        ).execute(num_retries=RETRIES)
        moved += 1
    return moved, left


ACTIVITY_SCOPE = "https://www.googleapis.com/auth/drive.activity.readonly"


def _query(activity: Any, body: dict[str, Any]) -> list[dict[str, Any]]:
    """Every activity of a query, waiting out the per-minute quota (100 queries)."""
    found: list[dict[str, Any]] = []
    token = ""
    while True:
        for attempt in range(6):
            try:
                result = activity.query(body={**body, "pageToken": token}).execute(
                    num_retries=RETRIES
                )
                break
            except HttpError as error:
                if error.resp.status != 429 or attempt == 5:
                    raise
                time.sleep(15 * (attempt + 1))
        found.extend(result.get("activities", []))
        token = result.get("nextPageToken", "")
        if not token:
            return found


def _into(entry: dict[str, Any], kept: str) -> list[str] | None:
    """The folders a move into ``kept`` took things out of, if this is one."""
    for action in entry.get("actions", []):
        move = action.get("detail", {}).get("move")
        if not move:
            continue
        added = {
            p.get("driveItem", {}).get("name") for p in move.get("addedParents", [])
        }
        if f"items/{kept}" in added:
            return [
                p["driveItem"]["name"].removeprefix("items/")
                for p in move.get("removedParents", [])
                if p.get("driveItem", {}).get("name")
            ]
    return None


def moves_into(activity: Any, kept: str) -> dict[str, list[str]]:
    """``{file id: folders it was taken from}`` for what was moved into ``kept``.

    One query for the whole folder, not one per file (Drive Activity allows only
    100 queries a minute). The latest move of a file wins.
    """
    found: dict[str, list[str]] = {}
    body = {"ancestorName": f"items/{kept}", "filter": "detail.action_detail_case:MOVE"}
    for entry in _query(activity, {**body, "pageSize": 100}):  # newest first
        origin = _into(entry, kept)
        if origin is None:
            continue
        for target in entry.get("targets", []):
            name = target.get("driveItem", {}).get("name")
            if name:
                found.setdefault(name.removeprefix("items/"), origin)
    return found


def moved_from(activity: Any, file_id: str, kept: str) -> list[str]:
    """The folders the latest move into ``kept`` took one file out of."""
    body = {
        "itemName": f"items/{file_id}",
        "filter": "detail.action_detail_case:MOVE",
        "pageSize": 20,
    }
    for entry in _query(activity, body):  # newest first
        origin = _into(entry, kept)
        if origin is not None:
            return origin
    return []


def restore_from_activity(
    files: Any, activity: Any, *, apply: bool
) -> tuple[list[tuple[str, list[str]]], int]:
    """Move collected files back to the folders the activity log says.

    Returns ``([(file name, folders)], left)``; nothing is moved unless ``apply``.
    """
    kept = collect_folder(files)
    plan: list[tuple[str, list[str]]] = []
    left = 0
    if kept is None:
        return plan, left
    known = moves_into(activity, kept)
    for file in collected_files(files):
        folders = known.get(file["id"]) or moved_from(activity, file["id"], kept)
        if not folders:
            left += 1
            continue
        plan.append((file["name"], folders))
        if apply:
            files.update(
                fileId=file["id"],
                addParents=",".join(folders),
                removeParents=kept,
                fields="id",
            ).execute(num_retries=RETRIES)
    return plan, left


def delete_files(files: Any, found: list[dict[str, Any]]) -> int:
    """Delete the files and folders for good (a folder with all inside it); returns
    how many were.
    """
    for file in found:
        files.delete(fileId=file["id"]).execute(num_retries=RETRIES)
    return len(found)


def folder_names(files: Any, found: list[dict[str, Any]]) -> dict[str, str]:
    """``{folder id: name}`` for every parent of the files."""
    names: dict[str, str] = {}
    for parent in {p for f in found for p in f.get("parents", [])}:
        try:
            info = files.get(fileId=parent, fields="name").execute(num_retries=RETRIES)
        except HttpError:  # a folder the account cannot see
            continue
        names[parent] = str(info.get("name", parent))
    return names


def describe(
    file: dict[str, Any], folders: dict[str, str], inside: int | None = None
) -> str:
    """One item as lines of text; ``inside`` is how many items a folder holds."""
    where = ", ".join(folders.get(p, p) for p in file.get("parents", [])) or "-"
    if file.get("mimeType") == FOLDER_MIME:
        size = "folder" if inside is None else f"folder, {inside} item(s) inside"
    else:
        size = f"{int(file['size']):,} bytes" if file.get("size") else "-"
    by = (file.get("trashingUser") or {}).get("displayName", "-")
    source = (file.get("appProperties") or {}).get("source", "-")
    return "\n".join(
        [
            file["name"],
            f"    folder:  {where}",
            f"    trashed: {file.get('trashedTime', '-')} by {by}",
            f"    size:    {size}",
            f"    source:  {source}",
            f"    id:      {file['id']}",
            f"    link:    {file.get('webViewLink', '-')}",
        ]
    )


def delete_collected(files: Any, *, assume_yes: bool) -> int:
    found = collected_files(files)
    if not found:
        print(f'There is nothing in the "{COLLECT_FOLDER}" folder.')
        return 0
    folders = {p: COLLECT_FOLDER for f in found for p in f.get("parents", [])}
    for file in found:
        inside = (
            len(_all(files, f"'{file['id']}' in parents and trashed=false"))
            if file.get("mimeType") == FOLDER_MIME
            else None
        )
        print(describe(file, folders, inside), end="\n\n")
    print(f"{len(found)} item(s) will be deleted for good, with all inside any folder.")
    if not assume_yes and input("Type DELETE to confirm: ").strip() != "DELETE":
        print("Nothing was deleted.")
        return 1
    print(f"Deleted {delete_files(files, found)} item(s).")
    return 0


def main(argv: list[str] | None = None) -> int:
    default = GoogleSettings.from_env()
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--credentials", default=str(default.credentials_file))
    parser.add_argument(
        "--folder", default=default.border_folder_id, help="shared folder"
    )
    parser.add_argument(
        "--collect", metavar="EMAIL", help="move orphans into a folder shared with it"
    )
    parser.add_argument(
        "--delete-collected",
        action="store_true",
        help='delete everything in the "Orphans" folder for good',
    )
    parser.add_argument(
        "--restore",
        metavar="GAME",
        help='move the "Orphans" folder\'s files into the border folder of GAME',
    )
    parser.add_argument(
        "--restore-origin",
        action="store_true",
        help='put the "Orphans" folder\'s files back in the folders they came from',
    )
    parser.add_argument(
        "--restore-from-activity",
        action="store_true",
        help="put files back where Drive's activity log says they were",
    )
    parser.add_argument("--yes", action="store_true", help="do not ask to confirm")
    args = parser.parse_args(argv)

    credentials = Credentials.from_service_account_file(  # type: ignore[no-untyped-call]
        args.credentials, scopes=SCOPES
    )
    service = build("drive", "v3", credentials=credentials, static_discovery=True)
    files = service.files()
    if args.restore_from_activity:
        scoped = credentials.with_scopes([*SCOPES, ACTIVITY_SCOPE])
        activity = build(
            "driveactivity", "v2", credentials=scoped, static_discovery=True
        ).activity()
        planned, left = restore_from_activity(files, activity, apply=args.yes)
        for name, back_to in planned:
            print(f"{name}  ->  {', '.join(back_to)}")
        verb = "Moved" if args.yes else "Would move"
        print(f"{verb} {len(planned)} item(s); {left} had no move in the log.")
        if planned and not args.yes:
            print("Run again with --yes to move them.")
        return 0
    if args.restore_origin:
        moved, left = restore_origin(files)
        print(f"Moved {moved} item(s) back; {left} had no folder remembered.")
        return 0
    if args.restore:
        moved = restore(files, args.folder, args.restore)
        print(f'Moved {moved} file(s) into "{args.restore}"; folders stay.')
        return 0
    if args.delete_collected:
        return delete_collected(files, assume_yes=args.yes)
    sections = [
        ("In the trash", list_trashed(files)),
        ("Outside the border folder", list_orphans(files)),
    ]
    folders = folder_names(files, [f for _, found in sections for f in found])
    for title, found in sections:
        print(f"== {title}: {len(found)} ==\n")
        for file in found:
            print(describe(file, folders), end="\n\n")
    if args.collect:
        orphans = sections[1][1]
        link = collect(files, service.permissions(), orphans, args.collect)
        print(f"Moved {len(orphans)} item(s); {args.collect} can view them: {link}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
