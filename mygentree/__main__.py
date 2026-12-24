"""Command line: ``mygentree`` (or ``python -m mygentree``) [init [--force] | hash-password | desktop [DATA_FOLDER]]

Configuration comes from environment variables, completed from the first .env file found:
``$ENV_FILE``, ``./.env``, then the per-user ``~/.config/mygentree/.env`` written by ``mygentree init``.
"""

import getpass
import os
import secrets
import sys
from pathlib import Path

from werkzeug.security import generate_password_hash

USAGE = "usage: mygentree [init [--force] | hash-password | desktop [DATA_FOLDER]]"


def user_config_dir():
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "mygentree"


def user_data_dir():
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "mygentree"


def load_dotenv(path=".env"):
    """Minimal .env loader (KEY=value, optional single/double quotes, # comments).

    Existing environment variables take precedence, matching docker compose behaviour.
    """
    try:
        lines = open(path, encoding="utf-8").read().splitlines()
    except OSError:
        return
    for line in lines:
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key, value = key.strip(), value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        if key and key not in os.environ:
            os.environ[key] = value


def find_env_file():
    """$ENV_FILE, else ./.env, else the per-user config file; None when there is none."""
    if os.environ.get("ENV_FILE"):
        return Path(os.environ["ENV_FILE"])
    for path in (Path(".env"), user_config_dir() / ".env"):
        if path.is_file():
            return path
    return None


def configure():
    """Load the .env file; a relative (or default) DATA_DIR is taken relative to that file."""
    env_file = find_env_file()
    if env_file is None:
        return None
    from_file = "DATA_DIR" not in os.environ
    load_dotenv(env_file)
    if from_file:
        os.environ["DATA_DIR"] = str(env_file.resolve().parent / os.environ.get("DATA_DIR", "data"))
    return env_file


def ask_password():
    password = getpass.getpass("Password: ")
    if password != getpass.getpass("Repeat: "):
        sys.exit("passwords differ")
    if not password:
        sys.exit("empty password")
    return generate_password_hash(password)


def init(force=False):
    """Write the per-user config so ``mygentree`` runs from any directory."""
    path = user_config_dir() / ".env"
    if path.exists() and not force:
        sys.exit(f"{path} already exists; use 'mygentree init --force' to overwrite it")
    username = input("Admin username [admin]: ").strip() or "admin"
    password_hash = ask_password()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "# myGenTree settings; see .env.example in the repository for all options.\n"
        f"SECRET_KEY={secrets.token_hex(32)}\n"
        f"ADMIN_USERNAME={username}\n"
        f"ADMIN_PASSWORD_HASH='{password_hash}'\n"
        f"DATA_DIR={user_data_dir()}\n"
        "# 0.0.0.0 makes the app reachable from other machines on the network.\n"
        "HOST=127.0.0.1\n"
        "PORT=8080\n", encoding="utf-8")
    path.chmod(0o600)
    print(f"Wrote {path}\nData will be stored in {user_data_dir()}\nStart the app with: mygentree")


def main(argv):
    args = argv[1:]
    if args == ["hash-password"]:
        # single quotes keep the '$' characters literal for docker compose and shells
        print(f"ADMIN_PASSWORD_HASH='{ask_password()}'")
        return
    if args[:1] == ["init"] and args[1:] in ([], ["--force"]):
        init(force=bool(args[1:]))
        return
    if args[:1] == ["desktop"] and len(args) <= 2:
        from .desktop import main as desktop

        desktop(args[1:])
        return
    if args:
        sys.exit(USAGE)
    from waitress import serve

    from . import create_app

    env_file = configure()
    host, port = os.environ.get("HOST", "0.0.0.0"), int(os.environ.get("PORT", "8080"))
    print(f"myGenTree: config {env_file or 'environment only'}, data {Path(os.environ.get('DATA_DIR', 'data')).resolve()}",
          flush=True)
    serve(create_app(), host=host, port=port, threads=4, ident="myGenTree")


def cli():
    main(sys.argv)


if __name__ == "__main__":
    cli()
