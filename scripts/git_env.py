"""Starts git with git's repository-location variables cleared: the one place in Python that does.

git exports GIT_DIR, GIT_INDEX_FILE, GIT_WORK_TREE and the rest of the variables that
`git rev-parse --local-env-vars` lists to its hooks and to the commands of `git rebase
--exec`. A script or test started from one, which starts git with the environment it was
given, acts on the caller's repository and not on the tree it names: a fixture's `git init`
or `git commit` lands in the caller's repository, and a read gives the caller's commit.

    git_env.run(["git", "-C", str(root), "rev-parse", "HEAD"], capture_output=True, ...)

is subprocess.run with env= the environment the caller gives (os.environ by default) less
every variable on git's list, removed after anything the caller adds, so that a caller's
env= cannot put one back. environment() gives that environment, for a launcher that hands it
to everything it starts.

The list is git's own, read at run time from the git that PATH finds, once a process for each
PATH. The query runs with no GIT_ variable at all, so that it reads nothing of the caller's.
When git cannot give the list (no git, a failed query, an empty answer, a line that is not a
variable name, or a list without GIT_DIR, which cannot be git's), GitEnvError is raised and
no git is started. scripts/git_env.sh does the same for shell scripts, cmake/ItchGitEnv.cmake
for a configure, and scripts/test_git_env.py holds every place that starts git to it.
"""

from __future__ import annotations

import os
import re
import subprocess

QUERY = ("git", "rev-parse", "--local-env-vars")
NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\Z")

_lists = {}


class GitEnvError(Exception):
    """git's list of its repository-location variables could not be had, so nothing was
    cleared and no git was started. It is not an OSError, a ValueError or a subprocess
    error, so that no handler that takes those for git's own failure carries on past it."""


def local_env_vars(env=None):
    """git's list of its repository-location variables, as a tuple, from the git that env's
    PATH (os.environ's by default) finds."""
    env = os.environ if env is None else env
    path = env.get("PATH")
    if path in _lists:
        return _lists[path]
    query_env = {key: value for key, value in env.items() if not key.startswith("GIT_")}
    what = "`git rev-parse --local-env-vars`"
    try:
        done = subprocess.run(QUERY, env=query_env, cwd=os.path.abspath(os.sep),
                              stdin=subprocess.DEVNULL, capture_output=True, text=True,
                              check=False)
    except FileNotFoundError:
        raise GitEnvError("git_env: git was not found on PATH, so git's repository-location "
                          "variables cannot be listed or cleared; no git was started") from None
    except OSError as error:
        raise GitEnvError(f"git_env: git could not be started ({error.strerror}), so git's "
                          "repository-location variables cannot be listed or cleared; no git "
                          "was started") from None
    if done.returncode != 0:
        said = done.stderr.strip().splitlines()
        raise GitEnvError(f"git_env: {what} exited {done.returncode}"
                          + (f" ({said[-1]})" if said else "")
                          + ", so nothing was cleared and no git was started")
    names = done.stdout.splitlines()
    if not names:
        raise GitEnvError(f"git_env: {what} printed nothing, which is not git's list, so "
                          "nothing was cleared and no git was started")
    for name in names:
        if not NAME.match(name):
            raise GitEnvError(f"git_env: {what} printed {name!r}, which is not a variable "
                              "name, so nothing was cleared and no git was started")
    if "GIT_DIR" not in names:
        raise GitEnvError(f"git_env: {what} printed a list without GIT_DIR, which cannot be "
                          "git's, so nothing was cleared and no git was started")
    _lists[path] = tuple(names)
    return _lists[path]


def environment(env=None):
    """A copy of env (os.environ by default) less every variable on git's list."""
    cleared = dict(os.environ if env is None else env)
    names = local_env_vars(cleared)
    for name in names:
        cleared.pop(name, None)
    return cleared


def run(argv, *, env=None, **kwargs):
    """subprocess.run(argv, env=environment(env), **kwargs) for a git command, given as a
    list whose first word is git."""
    if isinstance(argv, (str, bytes)) or not argv or argv[0] != "git" or kwargs.get("shell"):
        raise GitEnvError("git_env: run takes a git command as a list whose first word is "
                          "git, and no shell; nothing was started")
    return subprocess.run(list(argv), env=environment(env), **kwargs)
