"""File-backed storage: canonical JSON, atomic writes, backups, media paths."""

import json
import os
import shutil
import tempfile
import threading
from datetime import datetime, timezone
from pathlib import Path

from .model import SCHEMA_VERSION, empty_tree

_write_lock = threading.Lock()


def user_config_dir():
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "mygentree"


def user_data_dir():
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "mygentree"


# app-wide display settings kept in settings.json next to tree.json: key -> (allowed values, default)
SETTINGS = {
    # which life status to show on profiles, lists and tree cards
    "life_status": (("none", "deceased", "both"), "deceased"),
    # how dates are shown: "iso" = 1980-03-12, "text" = 12 March 1980 (stored values are never changed)
    "date_format": (("iso", "text"), "iso"),
}


class Storage:
    def __init__(self, data_dir):
        # absolute: Flask's send_from_directory resolves relative paths against the package, not the cwd
        self.data_dir = Path(data_dir).resolve()
        self.tree_path = self.data_dir / "tree.json"
        self.settings_path = self.data_dir / "settings.json"
        self.media_dir = self.data_dir / "media"
        self.portrait_dir = self.data_dir / "portraits"
        self.backup_dir = self.data_dir / "backups"
        self.tmp_dir = self.data_dir / "tmp"
        # sync with a data repository: config.json (credentials; never synced) and base.json (copy after the last sync)
        self.sync_dir = self.data_dir / "sync"
        for d in (self.data_dir, self.media_dir, self.portrait_dir, self.backup_dir, self.tmp_dir):
            d.mkdir(parents=True, exist_ok=True)

    def load(self):
        if not self.tree_path.exists():
            return empty_tree()
        with open(self.tree_path, encoding="utf-8") as fh:
            tree = json.load(fh)
        return normalize_tree(tree)

    def save(self, tree):
        tree["schema_version"] = SCHEMA_VERSION
        self._write(self.tree_path, dumps(tree))

    def load_settings(self):
        """Display settings; unknown keys and invalid values fall back to the defaults."""
        try:
            stored = json.loads(self.settings_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            stored = {}
        return clean_settings(stored)

    def save_settings(self, settings):
        self._write(self.settings_path, dumps(settings))

    def load_sync(self, name):
        """``sync/<name>.json`` as a dict; {} when missing or unreadable."""
        try:
            data = json.loads((self.sync_dir / f"{name}.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def save_sync(self, name, data):
        self.sync_dir.mkdir(exist_ok=True)
        self._write(self.sync_dir / f"{name}.json", dumps(data))

    def clear_sync(self):
        for name in ("config", "base"):
            (self.sync_dir / f"{name}.json").unlink(missing_ok=True)

    @staticmethod
    def _write(path, text):
        with _write_lock:
            write_atomic(path, text)

    def backup(self, label="backup"):
        """Copy tree.json to backups/ with a UTC timestamp. Returns the path or None."""
        if not self.tree_path.exists():
            return None
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        target = self.backup_dir / f"tree-{stamp}-{label}.json"
        n = 1
        while target.exists():
            n += 1
            target = self.backup_dir / f"tree-{stamp}-{label}-{n}.json"
        with _write_lock:
            shutil.copy2(self.tree_path, target)
        return target

    def list_backups(self):
        return sorted(self.backup_dir.glob("tree-*.json"), reverse=True)

    def path_in(self, folder, name):
        """Path of file ``name`` in the "media" or "portraits" folder; ValueError unless it is a
        plain file name that stays inside that folder (symlinks pointing elsewhere included)."""
        directory = {"media": self.media_dir, "portraits": self.portrait_dir}[folder]
        path = (directory / name).resolve() if safe_name(name) else None
        if path is None or path.parent != directory:
            raise ValueError(f"unsafe file name {name!r}")
        return path

    def media_path(self, name):
        return self.path_in("media", name)

    def portrait_path(self, name):
        return self.path_in("portraits", name)

    def free_portrait_name(self, stem, ext):
        """``stem.ext`` or ``stem-2.ext``, ``stem-3.ext``… — whichever does not exist yet."""
        candidate, n = f"{stem}.{ext}", 1
        while (self.portrait_dir / candidate).exists():
            n += 1
            candidate = f"{stem}-{n}.{ext}"
        return candidate


def clean_settings(stored):
    """Display settings from a parsed settings.json; unknown keys and invalid values fall back to the defaults."""
    if not isinstance(stored, dict):
        stored = {}
    return {key: stored[key] if stored.get(key) in allowed else default
            for key, (allowed, default) in SETTINGS.items()}


def extension(filename):
    """Lower-case extension without the dot; '' when there is none."""
    return filename.rsplit(".", 1)[-1].lower() if "." in filename else ""


def safe_name(name):
    """True for a plain, visible file name: no directory parts, not ".", ".." or a dotfile."""
    return isinstance(name, str) and bool(name) and not name.startswith(".") and not any(c in name for c in "/\\")


def write_atomic(path, text):
    """Replace ``path`` with ``text`` via a temporary file and a rename; the result is readable by
    its owner only (mkstemp creates files with mode 600)."""
    path = Path(path)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def dumps(tree):
    return json.dumps(tree, ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def normalize_tree(tree):
    """Fill in missing collections/keys so old or hand-edited files load."""
    if not isinstance(tree, dict):
        raise ValueError("tree must be a JSON object")
    base = empty_tree()
    for key, default in base.items():
        tree.setdefault(key, default)
    version = tree.get("schema_version")
    if version != SCHEMA_VERSION:
        raise ValueError(f"unsupported schema_version {version!r}; expected {SCHEMA_VERSION}")
    from . import model

    _drop_sources(tree)
    factories = {"people": model.new_person, "families": model.new_family, "media": model.new_media}
    for coll, factory in factories.items():
        if not isinstance(tree[coll], dict):
            raise ValueError(f"{coll} must be an object keyed by ID")
        for rid, record in tree[coll].items():
            if not isinstance(record, dict):
                raise ValueError(f"{coll}/{rid} must be an object")
            full = factory()
            full.update(record)
            if coll == "people" and "patronymic" not in record:  # trees saved before the field existed
                full["given_names"], full["patronymic"] = model.split_patronymic(full["given_names"])
            if coll == "people":
                full["alternative_names"] = model.distinct_alternative_names(full)
                full["photos"] = model.clean_photos(full)
            full["id"] = rid
            tree[coll][rid] = full
    if not isinstance(tree["start_person"], str) or tree["start_person"] not in tree["people"]:
        tree["start_person"] = ""
    return tree


def _drop_sources(tree):
    """Sources and citations are no longer supported; strip them from trees saved by older versions."""
    tree.pop("sources", None)
    for coll in ("people", "families"):
        for record in tree[coll].values() if isinstance(tree[coll], dict) else ():
            if isinstance(record, dict):
                record.pop("sources", None)
                for ev in record.get("events", []):
                    if isinstance(ev, dict):
                        ev.pop("sources", None)
