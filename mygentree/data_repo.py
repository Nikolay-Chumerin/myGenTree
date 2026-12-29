"""A copy of the data directory kept in a (private) git repository: *Pull from data repository* and *Sync*."""

import base64
import os
import shlex
import subprocess
from urllib.parse import urlsplit, urlunsplit

# GitHub (and Gitea) accept any user name with a token as the password; git needs a non-empty one
TOKEN_USERNAME = "x-access-token"

# the Windows desktop build has no console, so each git (and the ssh/https helpers it starts) would
# otherwise pop up a console window of its own
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class DataRepoError(Exception):
    pass


class PushRejected(DataRepoError):
    """The repository changed between the clone and the push."""


def display_url(url):
    """``url`` without a password, for showing on pages and in logs."""
    parts = urlsplit(url)
    if parts.scheme in ("http", "https") and parts.password:
        host = parts.hostname + (f":{parts.port}" if parts.port else "")
        return urlunsplit(parts._replace(netloc=f"{parts.username}@{host}"))
    return url


def same_host(url, other):
    """Whether two repository addresses point at the same server (local paths count as one)."""
    def host(u):
        if "://" in u:
            return (urlsplit(u).hostname or "").lower()
        return u.split(":", 1)[0].rsplit("@", 1)[-1].lower() if ":" in u.split("/", 1)[0] else ""
    return bool(other) and host(url) == host(other)


def _env(ssh_key="", username="", password=""):
    """Environment for git: never prompt, SSH key and HTTP basic auth.

    Credentials go through the environment so they never show up in the process list.
    """
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "LC_ALL": "C"}
    ssh = ["ssh", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=accept-new"]
    if ssh_key:
        ssh += ["-i", ssh_key, "-o", "IdentitiesOnly=yes"]
    env["GIT_SSH_COMMAND"] = " ".join(shlex.quote(arg) for arg in ssh)
    if username or password:
        basic = base64.b64encode(f"{username or TOKEN_USERNAME}:{password}".encode()).decode()
        env.update(GIT_CONFIG_COUNT="1", GIT_CONFIG_KEY_0="http.extraHeader",
                   GIT_CONFIG_VALUE_0=f"Authorization: Basic {basic}")
    return env


def _git(cmd, env, url="", timeout=300):
    """Run ``cmd``; return stdout or raise DataRepoError with git's last lines (password removed)."""
    try:
        result = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=timeout,
                                creationflags=_NO_WINDOW)
    except FileNotFoundError:
        raise DataRepoError("git is not installed") from None
    except subprocess.TimeoutExpired:
        raise DataRepoError(f"git {cmd[1] if cmd[1] != '-C' else cmd[3]} took longer than {timeout} s") from None
    if result.returncode:
        lines = [line for line in result.stderr.splitlines() if line.strip()]
        message = " ".join(lines[-2:])
        if url:
            message = message.replace(url, display_url(url))
        raise DataRepoError(message or f"git failed ({result.returncode})")
    return result.stdout


def clone(url, dest, branch="", ssh_key="", username="", password="", timeout=300):
    """Shallow-clone ``url`` into ``dest``; raises DataRepoError with git's message on failure.

    Private repositories: ``ssh_key`` is a private key file for SSH URLs; ``username``/``password``
    (e.g. a personal access token) are sent as HTTP basic auth for https URLs.
    """
    cmd = ["git", "clone", "--quiet", "--depth", "1", "--single-branch"]
    if branch:
        cmd += ["--branch", branch]
    cmd += ["--", url, str(dest)]
    _git(cmd, _env(ssh_key, username, password), url, timeout)


def checkout(url, dest, branch="", ssh_key="", username="", password="", timeout=300):
    """Clone ``url`` into ``dest`` for a sync; returns ``(branch, commit)``.

    ``commit`` is "" when the repository (or the requested branch) has no commits yet: an empty
    repository or a new branch starts from an empty working copy that the sync then pushes.
    """
    env = _env(ssh_key, username, password)
    try:
        clone(url, dest, branch, ssh_key, username, password, timeout)
    except DataRepoError as exc:
        if not branch or "not found in upstream" not in str(exc):
            raise
        _git(["git", "init", "--quiet", str(dest)], env)
        _git(["git", "-C", str(dest), "remote", "add", "origin", "--", url], env)
    try:
        commit = _git(["git", "-C", str(dest), "rev-parse", "--verify", "--quiet", "HEAD"], env).strip()
    except DataRepoError:
        commit = ""
    if not commit and branch:  # without a branch an empty clone already names the repository's default one
        _git(["git", "-C", str(dest), "symbolic-ref", "HEAD", f"refs/heads/{branch}"], env)
    current = _git(["git", "-C", str(dest), "symbolic-ref", "--short", "HEAD"], env).strip()
    return current, commit


def commit_and_push(dest, url, branch, message, author="myGenTree", ssh_key="", username="", password="", timeout=300):
    """Commit every change in ``dest`` and push it to ``branch``; returns the new commit or "" if nothing changed.

    Raises PushRejected when somebody else pushed in the meantime.
    """
    env = _env(ssh_key, username, password)
    git = ["git", "-C", str(dest)]
    _git(git + ["add", "--all"], env)
    if not _git(git + ["status", "--porcelain"], env).strip():
        return ""
    _git(git + ["-c", f"user.name={author}", "-c", "user.email=mygentree@localhost",
                "-c", "commit.gpgsign=false", "commit", "--quiet", "--message", message], env)
    try:
        _git(git + ["push", "--quiet", "origin", f"HEAD:refs/heads/{branch}"], env, url, timeout)
    except DataRepoError as exc:
        if any(word in str(exc) for word in ("rejected", "fetch first", "non-fast-forward")):
            raise PushRejected(str(exc)) from None
        raise
    return _git(git + ["rev-parse", "HEAD"], env).strip()
