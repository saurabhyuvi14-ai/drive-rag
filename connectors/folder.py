"""Which Drive folder is connected. A folder chosen on the web page replaces DRIVE_FOLDER_ID from .env."""
import json
import re

import config as C
from connectors import google_drive as gd

FILE = C.BASE_DIR / "data" / "folder.json"
LINK = re.compile(r"(?:/folders/|[?&]id=)([\w-]{10,})")


def current_id() -> str:
    return json.loads(FILE.read_text(encoding="utf-8"))["id"] if FILE.is_file() else C.DRIVE_FOLDER_ID


def service_email() -> str:
    """The address a folder must be shared with. It is empty if there is no usable key file."""
    try:
        return json.loads(C.GOOGLE_KEY_FILE.read_text(encoding="utf-8")).get("client_email", "")
    except (OSError, ValueError):
        return ""


def id_from(link: str) -> str:
    """Accept a folder link, or just the ID."""
    match = LINK.search(link) or re.fullmatch(r"([\w-]{10,})", link)
    if not match:
        raise gd.DriveError("That is not a Google Drive folder link. It should contain /folders/")
    return match[1]


def connect(link: str) -> dict:
    """Check that the folder can really be opened, then remember it."""
    folder = gd.folder_info(gd.connect(), id_from(link))
    FILE.parent.mkdir(exist_ok=True)
    FILE.write_text(json.dumps(folder), encoding="utf-8")
    return folder


def current() -> dict | None:
    folder_id = current_id()
    return gd.folder_info(gd.connect(), folder_id) if folder_id else None
