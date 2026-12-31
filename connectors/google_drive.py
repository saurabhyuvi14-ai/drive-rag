"""Read-only Google Drive connector: list a shared folder and download its documents.
Try it: python -m connectors.google_drive"""
from google.auth.exceptions import GoogleAuthError
from google.oauth2 import service_account
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

import config as C

SCOPES = ["https://www.googleapis.com/auth/drive.readonly"]  # can never change the Drive
FOLDER = "application/vnd.google-apps.folder"
GOOGLE_DOC = "application/vnd.google-apps.document"
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
SUPPORTED = {
    "application/pdf": "pdf",
    GOOGLE_DOC: "gdoc",
    DOCX: "docx",
    "text/plain": "txt",
}
# Only text documents and folders are requested, so images, videos and sheets are never listed or downloaded.
WANTED = " or ".join(f"mimeType = '{m}'" for m in [FOLDER, *SUPPORTED])
RETRIES = 3  # repeats a call after a rate limit or a temporary server error


class DriveError(RuntimeError):
    """Drive cannot be used: bad key, folder not shared, or a failed request."""


def connect():
    if not C.GOOGLE_KEY_FILE.is_file():
        raise DriveError(f"Key file not found: {C.GOOGLE_KEY_FILE}")
    try:
        creds = service_account.Credentials.from_service_account_file(C.GOOGLE_KEY_FILE, scopes=SCOPES)
    except ValueError as e:
        raise DriveError("The key file is not a valid service account key") from e
    return build("drive", "v3", credentials=creds, cache_discovery=False)


def _run(request):
    try:
        return request.execute(num_retries=RETRIES)
    except HttpError as e:
        if e.status_code == 404:
            raise DriveError("File or folder not found. Is it shared with the service account?") from e
        raise DriveError(f"Google Drive error {e.status_code}: {e.reason}") from e
    except (GoogleAuthError, OSError) as e:
        raise DriveError(f"Cannot reach Google Drive: {e}") from e


def folder_info(drive, folder_id: str) -> dict:
    """Return the folder's id, name and link. Raise DriveError if it is not shared or not a folder."""
    f = _run(drive.files().get(fileId=folder_id, fields="id, name, mimeType, webViewLink", supportsAllDrives=True))
    if f["mimeType"] != FOLDER:
        raise DriveError("That link opens a file. Paste the link of a folder.")
    return {"id": f["id"], "name": f["name"], "url": f.get("webViewLink", "")}


def list_files(drive, folder_id: str) -> list[dict]:
    """Return supported files in the folder and its subfolders, except SKIP_FOLDERS."""
    if not folder_id:
        raise DriveError("DRIVE_FOLDER_ID is empty. Add it to .env")
    _run(drive.files().get(fileId=folder_id, fields="id", supportsAllDrives=True))  # clear error if not shared

    files, folders, seen = {}, [(folder_id, "")], {folder_id}  # a folder is (id, path)
    while folders:
        current, path = folders.pop()
        query, token = f"'{current}' in parents and trashed = false and ({WANTED})", None
        while True:  # Drive returns long lists one page at a time
            page = _run(drive.files().list(
                q=query, pageToken=token, pageSize=100,
                fields="nextPageToken, files(id, name, mimeType, modifiedTime, webViewLink)",
                supportsAllDrives=True, includeItemsFromAllDrives=True,
            ))
            for f in page.get("files", []):
                if f["mimeType"] == FOLDER:
                    if f["id"] not in seen and f["name"].strip().lower() not in C.SKIP_FOLDERS:
                        seen.add(f["id"])
                        folders.append((f["id"], f"{path}/{f['name']}".lstrip("/")))
                elif f["mimeType"] in SUPPORTED:
                    files[f["id"]] = {
                        "doc_id": f["id"],
                        "file_name": f["name"],
                        "folder": path,
                        "type": SUPPORTED[f["mimeType"]],
                        "modified": f["modifiedTime"],  # tells us later whether to sync again
                        "url": f.get("webViewLink", ""),
                        "source": "gdrive",
                    }
            token = page.get("nextPageToken")
            if not token:
                break
    return sorted(files.values(), key=lambda f: f["file_name"].lower())


def download(drive, file: dict) -> bytes:
    """Return the file's bytes. A Google Doc has no bytes of its own, so export it as DOCX,
    which keeps headings and tables (plain text would lose them)."""
    if file["type"] == "gdoc":
        return _run(drive.files().export(fileId=file["doc_id"], mimeType=DOCX))
    return _run(drive.files().get_media(fileId=file["doc_id"], supportsAllDrives=True))


if __name__ == "__main__":
    try:
        drive = connect()
        found = list_files(drive, C.DRIVE_FOLDER_ID)
        for f in found:
            print(f"{f['type']:5} {len(download(drive, f)):>9,} bytes  {f['file_name']}")
        print(f"\n{len(found)} document(s) found")
    except DriveError as e:
        raise SystemExit(f"Error: {e}")
