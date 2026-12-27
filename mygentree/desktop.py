"""Desktop launcher: run myGenTree for the current user on 127.0.0.1 and open it in the browser.

usage: myGenTree [DATA_FOLDER]

No password is needed: the browser is signed in through a random per-run token
(``/desktop-login``). Starting the launcher again while it runs just reopens the browser;
starting another version stops the running one first. "Close myGenTree" in the page header
stops it (the Windows build has no console window).
A DATA_FOLDER given on the command line, dropped onto the executable or chosen on the
Settings page is remembered and used by later starts without one.
"""

import json
import os
import re
import secrets
import signal
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

from .storage import user_config_dir, user_data_dir, write_atomic

INSTANCE_FILE = "desktop-instance.json"
SETTINGS_FILE = "desktop.json"
USAGE = "usage: myGenTree [DATA_FOLDER]"


def default_data_dir():
    if os.name == "nt":
        return Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming") / "myGenTree"
    return user_data_dir()


def settings_path():
    return (default_data_dir() if os.name == "nt" else user_config_dir()) / SETTINGS_FILE


def remember_data_dir(data_dir):
    path = settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"data_dir": str(data_dir)}), encoding="utf-8")


def switch_data_dir(app, data_dir):
    """Point the running desktop app at the absolute folder ``data_dir`` and remember it for later starts."""
    from .storage import Storage

    new_storage = Storage(data_dir)
    old_instance = Path(app.config["DATA_DIR"]) / INSTANCE_FILE
    new_instance = new_storage.data_dir / INSTANCE_FILE
    if old_instance.is_file() and old_instance != new_instance:
        write_atomic(new_instance, old_instance.read_text(encoding="utf-8"))
        old_instance.unlink(missing_ok=True)
    app.config["DATA_DIR"] = str(new_storage.data_dir)
    app.extensions["storage"] = new_storage
    remember_data_dir(new_storage.data_dir)


def choose_data_dir(args):
    """``$DATA_DIR``, else the folder in ``args`` (remembered), else the remembered one, else the default.

    Raises ValueError with a user-facing message when the folder cannot be used.
    """
    if os.environ.get("DATA_DIR"):
        return Path(os.environ["DATA_DIR"]).resolve()
    settings = settings_path()
    if args:
        data_dir = Path(args[0]).expanduser().resolve()
        if data_dir.is_file():
            raise ValueError(f"{data_dir} is a file; give the folder that holds tree.json.")
        remember_data_dir(data_dir)
        return data_dir
    try:
        saved = Path(json.loads(settings.read_text(encoding="utf-8"))["data_dir"])
    except (OSError, ValueError, KeyError, TypeError):
        return default_data_dir().resolve()
    if not saved.is_dir():
        raise ValueError(f"Data folder {saved} not found (is its drive connected?).\n"
                         f"To use another folder, start: myGenTree <folder>")
    return saved


def fail(message):
    if sys.stderr is None and os.name == "nt":  # the Windows build has no console window
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, message, "myGenTree", 0x10)  # MB_ICONERROR
    else:
        print(message, file=sys.stderr, flush=True)
    sys.exit(1)


def running_instance(path):
    """``(info, version)`` of the launcher recorded in ``path`` if it still answers, else None.

    ``info`` is the recorded ``{"url": login URL, "pid": process id}`` (older versions wrote no pid).
    """
    try:
        info = json.loads(path.read_text(encoding="utf-8"))
        with urllib.request.urlopen(base_url(info) + "/healthz", timeout=2) as resp:
            health = json.load(resp)
        if health.get("status") == "ok":
            return info, health.get("version")
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        pass
    return None


def base_url(info):
    """``http://127.0.0.1:<port>`` of a recorded launcher; ValueError for anything that is not local."""
    base = info["url"].split("/desktop-login", 1)[0]
    if not re.fullmatch(r"http://127\.0\.0\.1:\d+", base):
        raise ValueError(f"not a local myGenTree address: {base!r}")
    return base


def stop_instance(path, info, timeout=10):
    """Stop the launcher recorded in ``path`` (by its process id); True once it no longer answers."""
    pid = info.get("pid")
    if not isinstance(pid, int) or pid <= 0 or pid == os.getpid():
        return False
    try:
        os.kill(pid, signal.SIGTERM)  # TerminateProcess on Windows; tree.json writes are atomic either way
    except ProcessLookupError:
        pass
    except OSError:
        return False
    deadline = time.monotonic() + timeout
    while running_instance(path):
        if time.monotonic() > deadline:
            return False
        time.sleep(0.2)
    return True


def main(args=None):
    from waitress import create_server

    from . import __version__, create_app

    args = sys.argv[1:] if args is None else args
    if len(args) > 1 or args[:1] in (["-h"], ["--help"]):
        fail(USAGE)
    try:
        data_dir = choose_data_dir(args)
        data_dir.mkdir(parents=True, exist_ok=True)
    except (ValueError, OSError) as e:
        fail(str(e))
    instance = data_dir / INSTANCE_FILE
    running = running_instance(instance)
    if running:
        info, version = running
        if version == __version__:
            print("myGenTree is already running; opening it in the browser.", flush=True)
            webbrowser.open(info["url"])
            return
        print(f"Stopping myGenTree {version}, which is running with this data folder…", flush=True)
        if not stop_instance(instance, info):
            process = f" (process {info['pid']})" if info.get("pid") else ""
            fail(f"myGenTree {version} is still running at {base_url(info)}/{process} with this data folder.\n"
                 f"Close its window (or end that process) and start myGenTree {__version__} again.")

    token = secrets.token_urlsafe(32)
    stop = threading.Event()
    app = create_app({"DATA_DIR": str(data_dir), "SECRET_KEY": secrets.token_hex(32), "DESKTOP_TOKEN": token,
                      "DESKTOP_QUIT": lambda: threading.Timer(0.5, stop.set).start()})  # let the reply reach the browser
    server = create_server(app, host="127.0.0.1", port=int(os.environ.get("PORT", "0")), threads=4, ident="myGenTree")
    url = f"http://127.0.0.1:{server.effective_port}/desktop-login?token={token}"
    write_atomic(instance, json.dumps({"url": url, "pid": os.getpid()}))
    print(f"myGenTree is running at http://127.0.0.1:{server.effective_port}/\n"
          f"Data folder: {data_dir}\nUse “Close myGenTree” in the browser (or press Ctrl+C) to stop.", flush=True)
    if not os.environ.get("MYGENTREE_NO_BROWSER"):
        webbrowser.open(url)
    # waitress only returns once browsers drop their keep-alive connections, so serve from a daemon thread
    threading.Thread(target=server.run, daemon=True).start()
    try:
        while not stop.wait(0.5):  # a timeout keeps Ctrl+C working on Windows
            pass
    except KeyboardInterrupt:
        pass
    finally:
        (Path(app.config["DATA_DIR"]) / INSTANCE_FILE).unlink(missing_ok=True)  # the folder may have been switched


if __name__ == "__main__":
    sys.exit(main())
