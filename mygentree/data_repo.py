"""Fetch a copy of a data directory kept in a (private) git repository, for *Pull from data repository*."""

import base64
import os
import shlex
import subprocess
from urllib.parse import urlsplit, urlunsplit


class DataRepoError(Exception):
    pass


def display_url(url):
    """``url`` without a password, for showing on pages and in logs."""
    parts = urlsplit(url)
    if parts.scheme in ("http", "https") and parts.password:
        host = parts.hostname + (f":{parts.port}" if parts.port else "")
        return urlunsplit(parts._replace(netloc=f"{parts.username}@{host}"))
    return url


def clone(url, dest, branch="", ssh_key="", username="", password="", timeout=300):
    """Shallow-clone ``url`` into ``dest``; raises DataRepoError with git's message on failure.

    Private repositories: ``ssh_key`` is a private key file for SSH URLs; ``username``/``password``
    (e.g. a personal access token) are sent as HTTP basic auth for https URLs, via the environment so
    they never show up in the process list.
    """
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
    ssh = ["ssh", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=accept-new"]
    if ssh_key:
        ssh += ["-i", ssh_key, "-o", "IdentitiesOnly=yes"]
    env["GIT_SSH_COMMAND"] = " ".join(shlex.quote(arg) for arg in ssh)
    if username or password:
        basic = base64.b64encode(f"{username}:{password}".encode()).decode()
        env.update(GIT_CONFIG_COUNT="1", GIT_CONFIG_KEY_0="http.extraHeader",
                   GIT_CONFIG_VALUE_0=f"Authorization: Basic {basic}")
    cmd = ["git", "clone", "--quiet", "--depth", "1", "--single-branch"]
    if branch:
        cmd += ["--branch", branch]
    cmd += ["--", url, str(dest)]
    try:
        result = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=timeout)
    except FileNotFoundError:
        raise DataRepoError("git is not installed") from None
    except subprocess.TimeoutExpired:
        raise DataRepoError(f"git clone took longer than {timeout} s") from None
    if result.returncode:
        lines = [line for line in result.stderr.splitlines() if line.strip()]
        raise DataRepoError(" ".join(lines[-2:]).replace(url, display_url(url)) or f"git clone failed ({result.returncode})")
