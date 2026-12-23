"""Run the application: python -m mygentree [hash-password]"""

import getpass
import os
import sys

from werkzeug.security import generate_password_hash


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


def main(argv):
    if argv[1:] == ["hash-password"]:
        password = getpass.getpass("Password to hash: ")
        if password != getpass.getpass("Repeat: "):
            sys.exit("passwords differ")
        # single quotes keep the '$' characters literal for docker compose and shells
        print(f"ADMIN_PASSWORD_HASH='{generate_password_hash(password)}'")
        return
    from waitress import serve

    from . import create_app

    load_dotenv(os.environ.get("ENV_FILE", ".env"))
    port = int(os.environ.get("PORT", "8080"))
    serve(create_app(), host=os.environ.get("HOST", "0.0.0.0"), port=port, threads=4, ident="myGenTree")


if __name__ == "__main__":
    main(sys.argv)
