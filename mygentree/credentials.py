"""Access tokens for data repositories, kept per user outside the data folder.

The data folder may itself be a git checkout, a synced folder or part of a backup, so a token saved on
the *Sync* page goes to ``credentials.json`` in a private per-user directory instead (``CREDENTIALS_DIR``;
default ``~/.config/mygentree`` or ``%LOCALAPPDATA%\\myGenTree``): directory mode 700, file mode 600,
keyed by repository address like git's own credential store.
"""

import json
import os
import tempfile
import threading
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

FILE = "credentials.json"
_lock = threading.Lock()


def default_dir():
    if os.name == "nt":
        return Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / "myGenTree"
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "mygentree"


def split_url(url):
    """(address without user info, user name, password) of an http(s) URL; other addresses are kept whole."""
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.password:
        return url, "", ""
    host = parts.hostname + (f":{parts.port}" if parts.port else "")
    return urlunsplit(parts._replace(netloc=host)), parts.username or "", parts.password


def repo_key(url):
    """One key for every spelling of a repository address (credentials, trailing / or .git, host case)."""
    url = split_url(url)[0].strip().rstrip("/")
    url = url[:-4] if url.endswith(".git") else url
    parts = urlsplit(url)
    if parts.scheme in ("http", "https"):
        host = (parts.hostname or "") + (f":{parts.port}" if parts.port else "")
        url = urlunsplit(parts._replace(netloc=host.lower()))
    return url


class CredentialStore:
    def __init__(self, directory):
        self.dir = Path(directory).expanduser()
        self.path = self.dir / FILE

    def _load(self):
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def _save(self, data):
        self.dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        if os.name != "nt":
            os.chmod(self.dir, 0o700)
        fd, tmp = tempfile.mkstemp(dir=self.dir, prefix=".credentials-", suffix=".tmp")  # mode 600
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(data, fh, indent=2, sort_keys=True)
            os.replace(tmp, self.path)
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)

    def get(self, url):
        """The token saved for this repository, or ''."""
        entry = self._load().get(repo_key(url)) if url else None
        return entry.get("token", "") if isinstance(entry, dict) and isinstance(entry.get("token"), str) else ""

    def set(self, url, token):
        """Save (or with an empty token, forget) the token for this repository."""
        with _lock:
            data = self._load()
            if token:
                data[repo_key(url)] = {"token": token}
            elif data.pop(repo_key(url), None) is None:
                return
            self._save(data)

    def delete(self, url):
        self.set(url, "")
