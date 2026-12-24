"""Desktop launcher: run myGenTree for the current user on 127.0.0.1 and open it in the browser.

No password is needed: the browser is signed in through a random per-run token
(``/desktop-login``). Starting the launcher again while it runs just reopens the browser.
"""

import json
import os
import secrets
import sys
import urllib.request
import webbrowser
from pathlib import Path

from .__main__ import user_data_dir

INSTANCE_FILE = "desktop-instance.json"


def default_data_dir():
    if os.name == "nt":
        return Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming") / "myGenTree"
    return user_data_dir()


def running_instance(path):
    """Login URL of the launcher recorded in ``path`` if it still answers, else None."""
    try:
        url = json.loads(path.read_text(encoding="utf-8"))["url"]
        base = url.split("/desktop-login", 1)[0]
        with urllib.request.urlopen(base + "/healthz", timeout=2) as resp:
            if json.load(resp).get("status") == "ok":
                return url
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return None


def write_private(path, text):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text)


def main():
    from waitress import create_server

    from . import create_app

    data_dir = Path(os.environ.get("DATA_DIR") or default_data_dir()).resolve()
    data_dir.mkdir(parents=True, exist_ok=True)
    instance = data_dir / INSTANCE_FILE
    url = running_instance(instance)
    if url:
        print("myGenTree is already running; opening it in the browser.", flush=True)
        webbrowser.open(url)
        return

    token = secrets.token_urlsafe(32)
    app = create_app({"DATA_DIR": str(data_dir), "SECRET_KEY": secrets.token_hex(32), "DESKTOP_TOKEN": token})
    server = create_server(app, host="127.0.0.1", port=int(os.environ.get("PORT", "0")), threads=4, ident="myGenTree")
    url = f"http://127.0.0.1:{server.effective_port}/desktop-login?token={token}"
    write_private(instance, json.dumps({"url": url}))
    print(f"myGenTree is running at http://127.0.0.1:{server.effective_port}/\n"
          f"Data folder: {data_dir}\nClose this window (or press Ctrl+C) to stop.", flush=True)
    if not os.environ.get("MYGENTREE_NO_BROWSER"):
        webbrowser.open(url)
    try:
        server.run()
    except KeyboardInterrupt:
        pass
    finally:
        instance.unlink(missing_ok=True)


if __name__ == "__main__":
    sys.exit(main())
