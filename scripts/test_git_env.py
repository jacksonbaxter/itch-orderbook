#!/usr/bin/env python3
"""Every place that starts git clears git's repository-location variables first.

git exports GIT_DIR, GIT_INDEX_FILE, GIT_WORK_TREE and the rest of what `git rev-parse
--local-env-vars` lists to its hooks and to the commands of `git rebase --exec`. A test or
check started from one, which starts git with the environment it was given, acts on the
caller's repository: a fixture's `git init` or `git commit` lands there, and a read gives the
caller's commit. scripts/git_env.py, scripts/git_env.sh and cmake/ItchGitEnv.cmake clear the
variables, each with the list git itself gives, and stop when it gives none.

The list this test holds them to is its own: it asks git for it at the start, with no GIT_
variable at all, from the root folder, and never takes it from a helper. Helper, ShellHelper
and CMakeHelper hold each helper to that list: Python's local_env_vars() gives exactly it, and
the shell and CMake helpers, given every name on it, leave none set.

Each place is run for real here, from a scratch copy of the tree with a git history of its own
(the target), with the variables pointing at a scratch repository built for the purpose (the
caller), and with a stand-in git first on PATH that records which of the listed variables each
git it started was given, and its arguments, before it runs the real git. For each place: it
started what its registry entry says it starts, each call into a helper giving its own git; no
git it started was given a listed variable; the caller is byte for byte as it was, every file
under it .git included, hashed before and after with no git run in between; and it gave what it
gives with no variable set, the target's commit and not the caller's. The variables are set as
a caller sets them, GIT_DIR or not: GIT_INDEX_FILE alone, absolute and naming the caller's
index, as `git commit <path>` gives its pre-commit hook (a plain repository's hook is given
GIT_INDEX_FILE alone too, relative); GIT_WORK_TREE with GIT_PREFIX and GIT_CONFIG_PARAMETERS
and no GIT_DIR; GIT_DIR with GIT_INDEX_FILE, then with GIT_WORK_TREE as well; and every
variable on git's list. A stand-in that cannot give the list, and for each place a missing
helper, stops it with the helper's message and no other git. CMakeConfigure configures this
project's CMakeLists.txt for real, into scratch build folders. CMakeHelper and CMakeConfigure
also put a second stand-in where CMake's finder looks first, ahead of PATH, whose list holds
NEWER_NAME as well, as a git of another version lists names the git on PATH does not: that
name must be cleared, and no start of that git, the one the fetched code starts, may hold it.
They put one such stand-in in the folder GIT_ROOT names too. Where CMP0144 is made NEW, as a
configure given CMAKE_POLICY_DEFAULT_CMP0144 makes it for the fetched code, the finder searches
that folder first, and the helper must ask that git, with git on PATH or without; where it is
left unset, as the fetched code's policy versions leave it, the helper must not start it.

Completeness scans every text file of the tree, by walking it, for git started other than
through a helper, by one rule: outside the helpers, this test, comments and docstrings, a
string or word that is git itself used as a program (an argv element, an assignment's value, a
quoted command word, a lookup's argument), or git followed by an option, a placeholder or one
of the commands the local git lists, anywhere in a string or a command line. The commands are
the local git's, so a start of a command the local git does not know is not flagged on that
host, unless another rule takes it. It reads every file but .git and Python's caches at any
depth and what the tree's .gitignore says is not part of it, and skips only Markdown, which is
prose, and of a fault file all but each fault's command, the one thing of it that is run.
SCAN_ALLOWED lists, each with its reason, the strings it takes for git started that start
nothing; one that is a hit only for a command word is expected only where the local git lists
that word. What a static scan cannot see is a command assembled from pieces at run time, a name
that is not git's, or a program reached some other way: for the registered places the proof is
the runs in Sites and CMakeConfigure, not the scan, which only makes a new place without a run
fail.

Every scratch folder is in the system temp folder, and the test refuses to start if that lies
inside a git work tree. The test's own git, which builds the scratch repositories, never goes
through a helper: it is started with every variable whose name starts GIT_ removed from the
environment the test was given, and before each start the test checks that none of git's list
is held. The variables are only ever set for a child the test starts, and only through
run_child and in_process. What keeps git's search away from this tree, or from one around it
such as the checkout around a fault-matrix copy, is that every child the test starts works in
and on a copy inside the scratch folder, which is refused if it lies inside a work tree. The
only exceptions are the test's and the helper's own queries of git (for its list of variables,
and the test's for git's version and command names), which run from the root folder with no
GIT_ variable. check_child, which own_git and run_child call before each start and in_process
before a call that starts the git it is given, is a guard against a slip in this test and not a
sandbox: it covers the working folder and the absolute paths the test itself hands a child, and
not a path glued to an option (-S/outer), a relative path, a path inside an argument that holds
white space, a link inside the scratch folder that points out of it, a variable not on git's
list, or what a child's own children are given. Nothing here runs git against the tree the test
is in, which may have no .git at all, as in an export or a fault-matrix copy. A setUpModule
that fails removes its scratch folder; a run killed from outside, by a timeout, leaves it.

    python3 -B scripts/test_git_env.py [Helper|ShellHelper|CMakeHelper|Completeness|Sites|
                                        CMakeConfigure]
"""

from __future__ import annotations

import ast
import collections
import concurrent.futures
import difflib
import fnmatch
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
import zlib
from dataclasses import dataclass, field
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

import git_env  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parent.parent
CALLER_TAG = "v9.8.7"
QUERY_ARGS = ["rev-parse", "--local-env-vars"]
JOBS = max(2, min(8, os.cpu_count() or 2))
CMAKE_JOBS = max(1, min(4, os.cpu_count() or 1))
# The GIT_ variables the test sets for itself: its scratch repositories read no config of this
# machine's. Neither is on git's list, which the test checks.
OWN_SETTINGS = ("GIT_CONFIG_GLOBAL", "GIT_CONFIG_NOSYSTEM")

# What each helper says when git cannot give the list, by the stand-in's mode. The places are
# run with the first five; the helpers themselves with all seven.
FAILURES = ("notfound", "nonzero", "empty", "badline", "nogitdir")
HELPER_FAILURES = FAILURES + ("nonzero-list", "emptyline")
SAID = {"notfound": "git was not found on PATH", "nonzero": "exited 3",
        "nonzero-list": "exited 3", "empty": "printed nothing",
        "emptyline": "printed '', which is not a variable name",
        "badline": "printed 'not a name', which is not a variable name",
        "nogitdir": "a list without GIT_DIR"}
CMAKE_SAID = {**SAID, "nonzero": "failed (3)", "nonzero-list": "failed (3)",
              "emptyline": "printed an empty line"}
# What the CMake helper says when the list query goes to what it takes as a git that starts,
# and the query could not be started or did not run to its end.
UNFINISHED = ("could not be started or did not run to an end",
              "could not be had and nothing was cleared")

# The one name more that a stand-in of mode "longer" lists, as a git of another version lists
# names the git on PATH does not. It is on no git's list, which the tests that use it check.
NEWER_NAME = "GIT_ZQ_NEWER_NAME"

US, RS = "\x1f", "\x1e"
STAND_IN = """#!/bin/sh
# test_git_env.py's stand-in for git: it records which of git's listed variables it was
# started with, every GIT_ variable it holds, and its arguments, then runs the real git
# (mode ok), gives the real git's list and @NEWER@ (mode longer), or fails to give the list.
rec=start
for name in @NAMES@; do
  if eval "test \\"\\${$name+set}\\" = set"; then
    eval "rec=\\"\\$rec@US@var \\$name=\\${$name}\\""
  fi
done
for name in $(env | sed -n 's/^\\(GIT_[A-Za-z0-9_]*\\)=.*/\\1/p'); do
  eval "rec=\\"\\$rec@US@gitvar \\$name=\\${$name}\\""
done
for arg in "$@"; do rec="$rec@US@arg $arg"; done
# Each start's record is a file of its own, named by the next number free in the records folder,
# which it takes by creating that file under noclobber: the shell opens it O_EXCL, so of starts
# at once one gets each number. Numbered so, and not by process id, which comes round again,
# the records read in number order are in the order made; starts made at once, in the order
# they took their numbers.
n=0
for taken in "@RECORDS@"/*; do
  if test -e "$taken"; then n=$((n + 1)); fi
done
set -C
n=$((n + 1))
until { printf '%s@RS@\\n' "$rec" >"@RECORDS@/$n"; } 2>/dev/null; do
  n=$((n + 1))
  if test "$n" -gt 100000; then echo "stand-in git: no record could be made" >&2; exit 96; fi
done
set +C
case "@MODE@:$1 $2" in
  ok:*) exec "@REAL@" "$@" ;;
  "longer:rev-parse --local-env-vars") "@REAL@" "$@" || exit $?; echo @NEWER@; exit 0 ;;
  longer:*) exec "@REAL@" "$@" ;;
  "nonzero:rev-parse --local-env-vars") echo "stand-in git: no list" >&2; exit 3 ;;
  "nonzero-list:rev-parse --local-env-vars") "@REAL@" "$@"; exit 3 ;;
  "empty:rev-parse --local-env-vars") exit 0 ;;
  "emptyline:rev-parse --local-env-vars") printf 'GIT_DIR\\n\\nGIT_INDEX_FILE\\n'; exit 0 ;;
  "badline:rev-parse --local-env-vars") printf 'GIT_DIR\\nnot a name\\n'; exit 0 ;;
  "nogitdir:rev-parse --local-env-vars") printf '%s\\n' @NOT_GIT_DIR@; exit 0 ;;
  killed-*:--version*) exec "@REAL@" "$@" ;;
  "killed-"*":rev-parse --local-env-vars") mode=@MODE@; kill -"${mode#killed-}" $$; exit 98 ;;
esac
echo "stand-in git: mode @MODE@ refuses: $*" >&2
exit 97
"""
# A child the shell launchers start: it records which listed variables it was given.
RECORDING_STUB = """#!/bin/sh
rec=""
for name in @NAMES@; do
  if eval "test \\"\\${$name+set}\\" = set"; then rec="$rec $name"; fi
done
printf '%s %s\\n' "$(basename "$0")" "$rec" >>"$STUB_RECORDS/$$"
exit 0
"""

PRELUDE = """\
import json, sys
from pathlib import Path
root = Path(sys.argv[1])
sys.path.insert(0, str(root / "scripts"))
def result(value):
    print("RESULT " + json.dumps(value), flush=True)
"""

TOY_CHECK = """\
import os, sys, tempfile
from pathlib import Path
names = os.environ["ITCH_GIT_ENV_TEST_NAMES"].split()
handle, _ = tempfile.mkstemp(dir=os.environ["ITCH_GIT_ENV_TEST_SEEN"])
os.write(handle, " ".join(name for name in names if name in os.environ).encode())
os.close(handle)
if "good" not in Path(__file__).with_name("payload.txt").read_text():
    print("CHECK FAILED: payload is broken")
    sys.exit(1)
"""

# Each place in Python that calls into git_env, by file and function: the run in Sites that
# drives it, and for each of its calls into git_env, in order, a piece of the arguments of the
# git that call must start, which the stand-in must have recorded in every clean run ({target}
# is the target's root). None is a call that starts no git of its own: it gives its cleared
# environment to what it starts, and its run shows that from what those were given.
# Completeness counts each function's calls against these. A run may start more gits than its
# pieces name, as the mm_report and as_tables_report runs do, whose `git` wrapper is called
# twice and whose `status` start no piece names; so a new place registered under such a run,
# with a piece a spare start holds, passes without being run. The count of calls and the
# one-to-one match hold a place to its run; they do not prove that a wrongly registered place
# was run.
PYTHON_SITES = {
    ("scripts/bench_driver.py", "git_commit"): (
        "bench_driver_git_commit",
        ["-C {target} rev-parse --short=12 HEAD", "-C {target} status --porcelain -- bench"]),
    ("scripts/check_predictions.py", "git"): (
        "check_predictions_git", ["-C {target} rev-parse HEAD"]),
    ("scripts/mm_report.py", "git"): (
        "mm_report_git", ["-C {target} rev-parse --short=12 HEAD"]),
    ("scripts/as_tables_report.py", "git"): (
        "as_tables_report_git", ["-C {target} rev-parse --short=12 HEAD"]),
    ("scripts/review_report.py", "history"): (
        "review_report_history", ["-C {target} rev-parse --is-shallow-repository"]),
    ("scripts/commit_ids.py", "history"): (
        "commit_ids_history",
        ["-C {target} rev-parse --is-shallow-repository", "-C {target} log --format=%H %T HEAD"]),
    ("scripts/commit_ids.py", "tracked"): (
        "commit_ids_tracked", ["-C {target} ls-files -z"]),
    ("scripts/demo.py", "git_commit"): (
        "demo_git_commit",
        ["-C {target} rev-parse --short=12 HEAD",
         "-C {target} status --porcelain --untracked-files=no"]),
    ("scripts/wasm_bench.py", "the_engine"): (
        "wasm_bench_the_engine", ["-C {target} status --porcelain -- docs"]),
    ("scripts/fault_matrix.py", "git_description"): (
        "fault_matrix_git_description", ["rev-parse --short HEAD", "status --porcelain --"]),
    ("scripts/fault_matrix.py", "command_environment"): (
        "fault_matrix_command_environment", [None]),
    # The matrix asks for the list once before it copies a tree: the same run shows it.
    ("scripts/fault_matrix.py", "run_selected"): (
        "fault_matrix_command_environment", [None]),
    ("scripts/test_driver_records.py",
     "RunRecordParts.test_the_tree_state_counts_cmake_presets"): (
        "test_driver_records_scratch_repo",
        ["init -q", "add CMakePresets.json", "commit -q -m x"]),
    ("scripts/test_check_predictions.py", "History.git"): (
        "test_check_predictions_history",
        ["-c user.email=fixture@example.org -c commit.gpgsign=false"]),
    # The inner test reads the run log at each rewording commit, resolved through the map: it
    # runs in a target of its own (Target.make_rewordings), whose history and map hold them.
    ("scripts/test_check_predictions.py", "run_log_at"): (
        "test_check_predictions_rewordings", ["-C {target} show"]),
    ("scripts/test_commit_ids.py", "Scratch.git"): (
        "test_commit_ids_scratch",
        ["-c user.email=fixture@example.org -c commit.gpgsign=false -c init.defaultBranch=main"]),
}
# The shell scripts that source scripts/git_env.sh, by the run in Sites that drives each and
# what each must start; and the CMake file that includes the helper.
SHELL_SITES = {
    "scripts/check_real_day.sh": (
        "check_real_day_sh",
        ["status --porcelain -- include src tests tools fuzz scripts cmake CMakeLists.txt",
         "rev-parse --short HEAD"]),
    "scripts/check.sh": ("check_sh", []),
}
# CMakeLists.txt includes it, and stops the configure where it is missing.
CMAKE_SITES = {"CMakeLists.txt": "include(ItchGitEnv OPTIONAL RESULT_VARIABLE ...)"}
MISSING_HELPER = "cmake/ItchGitEnv.cmake is missing"
# The test files that are places, by the cases that use their git, and the one case each runs
# with a stand-in that cannot give the list.
UNITTEST_SITES = {
    "test_driver_records_scratch_repo": (
        "scripts/test_driver_records.py",
        "RunRecordParts.test_the_tree_state_counts_cmake_presets",
        "RunRecordParts.test_the_tree_state_counts_cmake_presets"),
    "test_check_predictions_history": (
        "scripts/test_check_predictions.py", "History",
        "History.test_prediction_before_result_passes"),
    "test_check_predictions_rewordings": (
        "scripts/test_check_predictions.py",
        "Rewordings.test_the_entries_are_the_rewording_commits_changes",
        "Rewordings.test_the_entries_are_the_rewording_commits_changes"),
    "test_commit_ids_scratch": (
        "scripts/test_commit_ids.py", "Resolve",
        "Resolve.test_a_word_of_the_history_resolves_by_its_start"),
}
# The test files run in a target of their own, by the name of their run; the rest run in the
# Python target.
UNITTEST_TARGETS = {"test_check_predictions_rewordings": "build_rewordings"}
# What a place that stops for want of the list exits with, where it is more than non-zero.
STOP_CODES = {"fault_matrix_command_environment": 2}


# ---- the scratch area, git's list, and the test's own git

def enclosing_work_tree(path):
    """The first folder at or above path that holds a .git, or None."""
    for folder in (path, *path.parents):
        if (folder / ".git").exists():
            return folder
    return None


def without_git_variables(env):
    """env less every variable whose name starts GIT_: what the test's own git is given."""
    return {key: value for key, value in env.items() if not key.startswith("GIT_")}


def inside(path, root):
    path = Path(os.path.normpath(path))
    return path == root or root in path.parents


class Scratch:
    """The folder every scratch tree goes in, git's list, and what the runs share."""

    root = None
    names = ()
    commands = ()
    base = {}
    real_git = ""
    no_git_path = ""
    programs = set()
    counter = 0
    lock = threading.Lock()

    @classmethod
    def ensure(cls):
        if cls.root is not None:
            return cls
        temp = Path(tempfile.gettempdir()).resolve()
        inside_tree = enclosing_work_tree(temp)
        if inside_tree is not None:
            raise AssertionError(f"test_git_env: refusing to start: the system temp folder {temp} "
                                 f"lies inside the git work tree {inside_tree}, and every scratch "
                                 "repository must be outside any. Set TMPDIR elsewhere.")
        root = Path(tempfile.mkdtemp(prefix="test_git_env_")).resolve()
        try:
            inside_tree = enclosing_work_tree(root)
            if inside_tree is not None:
                raise AssertionError(f"test_git_env: refusing to start: {root} lies inside the "
                                     f"git work tree {inside_tree}")
            cls.root = root
            cls.set_up(root)
        except BaseException:
            cls.root = None
            shutil.rmtree(root, ignore_errors=True)
            raise
        return cls

    @classmethod
    def set_up(cls, root):
        inherited = without_git_variables(os.environ)
        path = inherited.get("PATH", os.defpath)
        real = shutil.which("git", path=path)
        if real is None:
            raise AssertionError("test_git_env: no git on PATH, so nothing can be run")
        cls.real_git = str(Path(real).resolve())
        cls.programs = {cls.real_git, sys.executable}
        names = own_query(QUERY_ARGS, inherited).splitlines()
        bad = [name for name in names if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name)]
        if "GIT_DIR" not in names or bad:
            raise AssertionError(f"test_git_env: git gave {names!r}, which is not its list")
        cls.names = tuple(names)
        clash = [name for name in OWN_SETTINGS if name in cls.names]
        if clash:
            raise AssertionError(f"test_git_env: git lists {clash}, which the test sets for its "
                                 "own repositories")
        # GIT_CONFIG_GLOBAL, which keeps the user's own git config from the scratch
        # repositories, is read from git 2.32 on; an older git would ignore it.
        version = own_query(["--version"], inherited).strip()
        number = re.search(r"(\d+)\.(\d+)", version)
        if number is None or (int(number.group(1)), int(number.group(2))) < (2, 32):
            raise AssertionError(
                f"test_git_env: `git --version` gave {version!r}, which holds no version the "
                "test can read, so nothing can be run" if number is None else
                f"test_git_env: {version!r} is older than git 2.32, which GIT_CONFIG_GLOBAL "
                "needs, so nothing can be run")
        cls.commands = tuple(own_query(["--list-cmds=main,nohelpers"], inherited).split())
        if "describe" not in cls.commands:
            raise AssertionError("test_git_env: git did not list its commands")
        (root / "gitconfig").write_text("", encoding="utf-8")
        (root / "no-hooks").mkdir()
        base = dict(inherited)
        base.update(GIT_CONFIG_GLOBAL=str(root / "gitconfig"), GIT_CONFIG_NOSYSTEM="1",
                    PYTHONDONTWRITEBYTECODE="1")
        cls.base = base
        cls.check_own_environment(base)
        cls.no_git_path = cls.path_without_git(path)

    @classmethod
    def cleanup(cls):
        if cls.root is not None:
            shutil.rmtree(cls.root, ignore_errors=True)
            cls.root = None

    @classmethod
    def check_own_environment(cls, env):
        """The test's own check before it starts its own git: no GIT_ variable but its own."""
        leaked = sorted(name for name in env
                        if name in cls.names or
                        (name.startswith("GIT_") and name not in OWN_SETTINGS))
        if leaked:
            raise AssertionError("test_git_env: refusing to start git for its own scratch "
                                 f"repositories, since its environment holds {', '.join(leaked)}")

    @classmethod
    def program(cls, name, path=None):
        """A program by name on PATH, which run_child may be given as an absolute path."""
        found = shutil.which(name, path=path or cls.base.get("PATH", os.defpath))
        if found is not None:
            cls.programs.add(found)
        return found

    @classmethod
    def path_without_git(cls, path):
        """PATH with every folder that holds a git replaced by a folder of links to the rest."""
        kept = []
        for number, entry in enumerate(path.split(os.pathsep)):
            folder = Path(entry)
            if not entry or not folder.is_dir():
                continue
            if not any(child.name == "git" or child.name.startswith("git-")
                       for child in folder.iterdir()):
                kept.append(entry)
                continue
            links = cls.root / "no-git-path" / str(number)
            links.mkdir(parents=True)
            for child in folder.iterdir():
                if child.name == "git" or child.name.startswith("git-"):
                    continue
                if child.is_file() and os.access(child, os.X_OK):
                    (links / child.name).symlink_to(child)
            kept.append(str(links))
        joined = os.pathsep.join(kept)
        if shutil.which("git", path=joined) is not None:
            raise AssertionError(f"test_git_env: a git is still reachable through {joined}")
        return joined

    @classmethod
    def folder(cls, label):
        with cls.lock:
            cls.counter += 1
            number = cls.counter
        path = cls.root / "runs" / f"{number:04d}-{label}"
        path.mkdir(parents=True)
        return path


def own_query(args, inherited):
    """git's own answer, read by the test itself with no GIT_ variable at all, from the root
    folder: its list, its version, and its commands for the scan."""
    env = without_git_variables(inherited)
    done = subprocess.run([shutil.which("git", path=env.get("PATH", os.defpath)), *args],
                          env=env, cwd=os.path.abspath(os.sep), stdin=subprocess.DEVNULL,
                          capture_output=True, text=True, check=False)
    if done.returncode != 0:
        raise AssertionError(f"test_git_env: git {' '.join(args)} failed: {done.stderr.strip()}")
    return done.stdout


def own_git(*args, cwd=None):
    """The test's own git, for its scratch repositories: no GIT_ variable but its own config,
    checked before each start, and pointed only at the scratch folder."""
    scratch = Scratch.ensure()
    env = dict(scratch.base)
    scratch.check_own_environment(env)
    cwd = cwd or scratch.root
    identity = ["-c", "user.name=fixture", "-c", "user.email=fixture@example.org",
                "-c", "commit.gpgsign=false", "-c", "tag.gpgsign=false",
                "-c", "init.defaultBranch=main",
                "-c", f"core.hooksPath={scratch.root / 'no-hooks'}"]
    argv = [scratch.real_git, *identity, *args]
    check_child(argv, cwd, env)
    done = subprocess.run(argv, cwd=cwd, env=env, capture_output=True, text=True,
                          stdin=subprocess.DEVNULL, check=False)
    if done.returncode != 0:
        raise AssertionError(f"test_git_env: its own `git {' '.join(args)}` failed: "
                             f"{done.stderr.strip()}")
    return done.stdout


def check_child(argv, cwd, env):
    """The check before a child the test starts, a guard against a slip in this test and not a
    sandbox. Its working folder must be inside the scratch folder, and so must every absolute
    path among its arguments, alone or after an `=`, and every absolute path a variable on git's
    list holds. Its first word, and an argument that is one of the programs the test runs (its
    git, its python and each it looked up by name, such as bash), are exempt: they are what is
    run, not where it points. It does not see a path glued to an option (-S/outer), a relative
    path, a path inside an argument that holds white space, a link inside the scratch folder
    that points out of it, a variable not on git's list, or what a child's own children are
    given."""
    root = Scratch.root
    problems = []
    if cwd is None or not inside(Path(cwd).resolve(), root):
        problems.append(f"its working folder {cwd} is not inside {root}")
    for word in [str(word) for word in argv[1:]]:
        for value in (word, word.split("=", 1)[1] if "=" in word else ""):
            if value.startswith("/") and not re.search(r"\s", value) and \
                    value not in Scratch.programs and not inside(value, root):
                problems.append(f"it is pointed at {value}")
    for name in Scratch.names:
        value = env.get(name, "")
        if value.startswith("/") and not inside(value, root):
            problems.append(f"{name} names {value}")
    if problems:
        raise AssertionError(f"test_git_env: refusing to start {argv[:3]}: " + "; ".join(problems))


def commit_all(tree, message):
    own_git("-C", str(tree), "add", "-A")
    own_git("-C", str(tree), "commit", "-q", "-m", message)
    return own_git("-C", str(tree), "rev-parse", "HEAD").strip()


def copy_tree(source, target, names):
    ignore = shutil.ignore_patterns("__pycache__", "*.pyc")
    for name in names:
        path = source / name
        if path.is_dir():
            shutil.copytree(path, target / name, ignore=ignore, symlinks=True)
        elif path.is_file():
            (target / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, target / name)


# ---- the caller, and what changed in it

@dataclass
class Snapshot:
    hashes: dict
    texts: dict


def snapshot(root):
    """Every file and folder under root, .git included, by its hash; git's small files whole."""
    hashes, texts = {}, {}
    for folder, dirs, files in os.walk(root):
        dirs.sort()
        relative = Path(folder).relative_to(root).as_posix()
        hashes[relative + "/"] = "folder"
        for name in sorted(files) + [d for d in dirs if os.path.islink(os.path.join(folder, d))]:
            path = Path(folder) / name
            key = (path.relative_to(root)).as_posix()
            if path.is_symlink():
                hashes[key] = "link to " + os.readlink(path)
                continue
            data = path.read_bytes()
            hashes[key] = hashlib.sha256(data).hexdigest()
            if key in (".git/config", ".git/HEAD", ".git/packed-refs", ".git/shallow") or \
                    key.startswith(".git/refs/"):
                texts[key] = data.decode("utf-8", errors="replace")
    return Snapshot(hashes, texts)


def object_summary(path):
    try:
        data = zlib.decompress(path.read_bytes())
    except (OSError, zlib.error):
        return "unreadable"
    header, _, body = data.partition(b"\0")
    kind = header.split(b" ")[0].decode("ascii", errors="replace")
    if kind == "commit":
        text = body.decode("utf-8", errors="replace").strip()
        return "commit: " + " | ".join(line for line in text.splitlines() if line)[:400]
    return kind


def describe_change(before, after, root, name="the caller repository"):
    """What changed under root, or "" if nothing did: files, refs, commits, config."""
    if before.hashes == after.hashes:
        return ""
    added = sorted(set(after.hashes) - set(before.hashes))
    removed = sorted(set(before.hashes) - set(after.hashes))
    changed = sorted(key for key in set(before.hashes) & set(after.hashes)
                     if before.hashes[key] != after.hashes[key])
    lines = [f"{name} {root} changed:"]
    for key in sorted(set(before.texts) | set(after.texts)):
        old, new = before.texts.get(key), after.texts.get(key)
        if old != new and key != ".git/config":
            lines.append(f"  ref {key}: {old!r} -> {new!r}")
    for key in added:
        if re.fullmatch(r"\.git/objects/[0-9a-f]{2}/[0-9a-f]{38,62}", key):
            name = key[len(".git/objects/"):].replace("/", "")
            lines.append(f"  new object {name}: {object_summary(root / key)}")
    if before.texts.get(".git/config") != after.texts.get(".git/config"):
        diff = difflib.unified_diff((before.texts.get(".git/config") or "").splitlines(),
                                    (after.texts.get(".git/config") or "").splitlines(),
                                    ".git/config before", ".git/config after", lineterm="")
        lines += ["  config: " + line for line in diff]
    if ".git/index" in changed:
        lines.append("  .git/index was written")
    lines += [f"  added {key}" for key in added if not key.startswith(".git/objects/")]
    lines += [f"  removed {key}" for key in removed]
    lines += [f"  changed {key}" for key in changed if key != ".git/index"]
    return "\n".join(lines)


class Caller:
    """The scratch caller: a commit, a tag a version describe matches, tracked files changed
    since, and a shallow file, so that a read of it differs from a read of any target."""

    template = None

    @classmethod
    def build(cls):
        if cls.template is not None:
            return cls.template
        root = Scratch.ensure().root / "caller-template"
        root.mkdir()
        for name in ("scripts/tool.py", "docs/page.html", "include/x.hpp", "src/x.cpp",
                     "bench/x.cpp", "tools/x.cpp", "tests/x.cpp", "fuzz/x.cpp", "cmake/x.cmake",
                     "CMakeLists.txt", "CMakePresets.json", "results/predictions.md"):
            (root / name).parent.mkdir(parents=True, exist_ok=True)
            (root / name).write_text(f"the caller's {name}\n", encoding="utf-8")
        own_git("init", "-q", str(root))
        head = commit_all(root, "the caller's commit")
        own_git("-C", str(root), "tag", "-a", CALLER_TAG, "-m", "the caller's tag")
        for name in ("scripts/tool.py", "docs/page.html", "include/x.hpp", "CMakePresets.json"):
            (root / name).write_text("changed in the caller\n", encoding="utf-8")
        (root / ".git" / "shallow").write_text(head + "\n", encoding="ascii")
        cls.template = root
        return root

    @classmethod
    def copy(cls, folder):
        caller = folder / "caller"
        shutil.copytree(cls.build(), caller, symlinks=True)
        return caller


SET_LABELS = ("index", "tree", "dir", "dir-tree", "every")


def variable_sets(caller):
    """(label, variables) as callers set them: GIT_INDEX_FILE alone, absolute, naming the
    caller's index, as `git commit <path>` gives its pre-commit hook; GIT_WORK_TREE with
    GIT_PREFIX and GIT_CONFIG_PARAMETERS and no GIT_DIR; GIT_DIR with GIT_INDEX_FILE, then with
    GIT_WORK_TREE too; and every variable on git's list."""
    git_dir = caller / ".git"
    config = "'user.name'='the caller' 'user.email'='caller@example.org'"
    index = {"GIT_INDEX_FILE": str(git_dir / "index")}
    tree = {"GIT_WORK_TREE": str(caller), "GIT_PREFIX": "scripts/",
            "GIT_CONFIG_PARAMETERS": config}
    directory = {"GIT_DIR": str(git_dir), **index}
    known = {"GIT_DIR": git_dir, "GIT_WORK_TREE": caller, "GIT_INDEX_FILE": git_dir / "index",
             "GIT_OBJECT_DIRECTORY": git_dir / "objects",
             "GIT_ALTERNATE_OBJECT_DIRECTORIES": git_dir / "objects", "GIT_COMMON_DIR": git_dir,
             "GIT_CONFIG": git_dir / "config", "GIT_GRAFT_FILE": git_dir / "info" / "grafts",
             "GIT_SHALLOW_FILE": git_dir / "shallow", "GIT_CONFIG_PARAMETERS": config,
             "GIT_CONFIG_COUNT": "0", "GIT_IMPLICIT_WORK_TREE": "1",
             "GIT_NO_REPLACE_OBJECTS": "1", "GIT_REPLACE_REF_BASE": "refs/replace/",
             "GIT_PREFIX": "scripts/"}
    every = {name: str(known.get(name, git_dir)) for name in Scratch.names}
    sets = [("index", index), ("tree", tree), ("dir", directory),
            ("dir-tree", {**directory, "GIT_WORK_TREE": str(caller)}), ("every", every)]
    for label, variables in sets:
        unlisted = sorted(set(variables) - set(Scratch.names))
        if unlisted:
            raise AssertionError(f"test_git_env: the set {label} names {unlisted}, which git no "
                                 "longer lists: change the set")
    return sets


def variables_of(label):
    return lambda caller: dict(variable_sets(caller))[label]


# ---- the stand-in and the runs

@dataclass
class Start:
    variables: dict
    argv: list
    git_variables: dict = field(default_factory=dict)

    def query(self):
        return self.argv == QUERY_ARGS

    def text(self):
        given = " ".join(f"{name}={value}" for name, value in self.variables.items())
        return f"`git {' '.join(self.argv)}` started with {given or 'none of them'}"


def stand_in(folder, mode):
    """A stand-in git in folder/bin, recording into folder/records; returns the bin folder."""
    bin_dir, records = folder / "bin", folder / "records"
    bin_dir.mkdir()
    records.mkdir()
    names = Scratch.names
    text = (STAND_IN.replace("@NAMES@", " ".join(names)).replace("@US@", US)
            .replace("@RS@", RS).replace("@RECORDS@", str(records)).replace("@MODE@", mode)
            .replace("@REAL@", Scratch.real_git).replace("@NEWER@", NEWER_NAME)
            .replace("@NOT_GIT_DIR@", " ".join(name for name in names if name != "GIT_DIR")))
    (bin_dir / "git").write_text(text, encoding="utf-8")
    (bin_dir / "git").chmod(0o755)
    return bin_dir


def start_stand_in(argv, folder, env):
    """A stand-in, argv being a shell, the stand-in and its arguments, started from folder after
    the check; the child, its output and errors piped."""
    argv = [str(word) for word in argv]
    check_child(argv, folder, env)
    return subprocess.Popen(argv, cwd=folder, env=env, stdin=subprocess.DEVNULL,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)


def read_starts(folder):
    """The starts the stand-in in folder made, in the order they were made: each start's record
    is the file of folder/records named by the number it took, the next free one, so they are read
    in number order, and not by name as text, where 10 comes before 9."""
    starts = []
    records = folder / "records"
    for path in sorted(records.iterdir(), key=lambda path: int(path.name)) \
            if records.is_dir() else ():
        for record in path.read_text(encoding="utf-8", errors="replace").split(RS + "\n"):
            if not record:
                continue
            fields = record.split(US)
            variables = dict(f[4:].split("=", 1) for f in fields[1:] if f.startswith("var "))
            held = dict(f[7:].split("=", 1) for f in fields[1:] if f.startswith("gitvar "))
            starts.append(Start(variables, [f[4:] for f in fields[1:] if f.startswith("arg ")],
                                held))
    return starts


def missing_pieces(starts, pieces, target=None):
    """The pieces left without a start of their own. Each piece that is not None needs a start
    other than the list query that holds it, and a start serves one piece only, so N equal
    pieces need N starts that hold it. Pieces and starts are matched as a whole, by augmenting
    paths, so that where pieces overlap no order of matching makes a piece look missing."""
    started = [" ".join(start.argv) for start in starts if not start.query()]
    wanted = [piece.replace("{target}", str(target)) if target is not None else piece
              for piece in pieces if piece is not None]
    serves = {}

    def place(piece, tried):
        for index, text in enumerate(started):
            if wanted[piece] in text and index not in tried:
                tried.add(index)
                if index not in serves or place(serves[index], tried):
                    serves[index] = piece
                    return True
        return False

    return [wanted[piece] for piece in range(len(wanted)) if not place(piece, set())]


@dataclass
class Run:
    label: str
    variables: dict
    code: int = 0
    output: str = ""
    result: object = None
    starts: list = field(default_factory=list)
    change: str = ""
    folder: Path = None
    wrote: list = field(default_factory=list)

    def problems(self, expected=None, baseline=None, started=True, pieces=(), target=None):
        found = []
        carried = [start for start in self.starts if start.variables]
        if carried:
            found.append("git was started with git's repository-location variables:\n" +
                         "\n".join("  " + start.text() for start in carried))
        if started and not [start for start in self.starts if not start.query()]:
            found.append("no git was started other than the list query, so the place was not "
                         "exercised")
        missing = missing_pieces(self.starts, pieces, target)
        if missing:
            found.append("the place did not start what its registry entry says, so it was not "
                         f"run as registered: left without a start of their own {missing}; it "
                         "started\n" +
                         "\n".join("  " + start.text() for start in self.starts))
        if self.change:
            found.append(self.change)
        if expected is not None and self.result != expected:
            found.append(f"it gave {self.result!r}, not {expected!r}, the target's own")
        if baseline is not None and self.result != baseline.result:
            found.append(f"it gave {self.result!r}, and with no variable set {baseline.result!r}")
        return found

    def report(self, problems):
        shown = ", ".join(f"{k}={v}" for k, v in self.variables.items()) or "no variable"
        tail = "\n".join(self.output.strip().splitlines()[-25:])
        return (f"[{self.label}] with {shown}: exit {self.code}\n" + "\n".join(problems) +
                f"\n  its output ended:\n{tail}")


def child_environment(bin_dir, variables, extra=None, path=None):
    """The environment of a run: the test's base, which holds no GIT_ variable but its own,
    the stand-in first on PATH, then the variables. The test checks for itself that the
    listed ones it holds are exactly those it means to set."""
    scratch = Scratch.ensure()
    env = dict(scratch.base)
    scratch.check_own_environment(env)
    rest = path if path is not None else env.get("PATH", os.defpath)
    env["PATH"] = os.pathsep.join(str(p) for p in (bin_dir, rest) if p)
    env.update(extra or {})
    env.update(variables)
    held = {name: env[name] for name in env if name in scratch.names}
    if held != variables:
        raise AssertionError(f"test_git_env: refusing to start a run whose environment holds "
                             f"{held}, not the {variables} it means to set")
    return env


def run_child(label, argv, cwd, variables=None, mode="ok", extra=None, path=None,
              hash_also=None, timeout=600):
    """argv from cwd with the variables set and a stand-in git of the mode; the caller, and
    each (name, tree) of hash_also, hashed before and after."""
    folder = Scratch.folder(label)
    caller = Caller.copy(folder)
    variables = dict(variables(caller) if callable(variables) else (variables or {}))
    if mode == "notfound":
        bin_dir = None
        path = Scratch.no_git_path if path is None else path
    else:
        bin_dir = stand_in(folder, mode)
    env = child_environment(bin_dir, variables, extra, path)
    argv = [str(word).replace("{run}", str(folder)) for word in argv]
    check_child(argv, cwd, env)
    trees = [("the caller repository", caller), *(hash_also or ())]
    before = [snapshot(tree) for _, tree in trees]
    try:
        done = subprocess.run(argv, cwd=cwd, env=env, capture_output=True, text=True,
                              timeout=timeout, stdin=subprocess.DEVNULL, check=False)
        code, output = done.returncode, done.stdout + done.stderr
    except subprocess.TimeoutExpired as error:
        code, output = -1, f"timed out after {timeout} s: {error}"
    changes = [describe_change(old, snapshot(tree), tree, name)
               for old, (name, tree) in zip(before, trees)]
    result = None
    for line in output.splitlines():
        if line.startswith("RESULT "):
            result = json.loads(line[len("RESULT "):])
    return Run(label, variables, code, output, result, read_starts(folder),
               "\n".join(change for change in changes if change), folder)


def in_process(call, env, argv=None, cwd=None):
    """A call into git_env from this process, given env: if it starts git with argv, the check
    before every child runs first."""
    if argv is not None:
        check_child(argv, cwd, env)
    return call()


def in_parallel(calls, jobs=JOBS):
    """The calls side by side. Each tree a run hashes, its caller and any it adds with
    hash_also, is its own. Runs side by side share only what they read, temporary folders they
    make under names of their own, and a shared target's .git/index, which git may refresh
    (a `git status` or `git describe --dirty` that can take the lock) and no run hashes."""
    with concurrent.futures.ThreadPoolExecutor(max_workers=jobs) as pool:
        futures = [pool.submit(call) for call in calls]
        return [future.result() for future in futures]


def flat(text):
    """text with its line breaks and runs of spaces made one space, as CMake wraps messages."""
    return " ".join(text.split())


def setUpModule():
    try:
        Scratch.ensure()
        Caller.build()
    except BaseException:
        Scratch.cleanup()
        raise


def tearDownModule():
    Scratch.cleanup()


# ---- the stand-in itself

class StandIn(unittest.TestCase):
    """The stand-in git and read_starts, through which every test here reads its starts. The
    stand-in is run in mode nonzero, in which it starts no git: it fails the list query and
    refuses anything else."""

    # Process ids in neither number order nor text order, as they come once they come round
    # again, and more than nine, so that numbers read as text (10 before 2) would show too.
    PIDS = (99998, 99999, 100, 101, 1000, 1001, 10000, 2, 30, 300, 3000, 4)

    def setUp(self):
        self.scratch = Scratch.ensure()
        found = Scratch.program("bash")
        self.shells = sorted({path for path in (found, "/bin/bash", "/bin/sh")
                              if path and os.access(path, os.X_OK)})
        Scratch.programs.update(self.shells)

    def test_starts_are_read_in_the_order_made_whatever_their_process_ids(self):
        """Started one after another, each copy of the stand-in with its process id ($$) written
        as the next of PIDS, under the system's sh and each bash: read_starts gives them in the
        order they were started."""
        for shell in self.shells:
            with self.subTest(shell=shell):
                folder = Scratch.folder("stand-in-order")
                bin_dir = stand_in(folder, "nonzero")
                text = (bin_dir / "git").read_text(encoding="utf-8")
                env = child_environment(bin_dir, {})
                for index, pid in enumerate(self.PIDS):
                    copy = bin_dir / f"git-{index}"
                    copy.write_text(text.replace("$$", str(pid)), encoding="utf-8")
                    out, err = start_stand_in([shell, copy, "start", str(index)], folder,
                                              env).communicate(timeout=60)
                    self.assertIn("mode nonzero refuses: start", err, out)
                self.assertEqual([start.argv for start in read_starts(folder)],
                                 [["start", str(index)] for index in range(len(self.PIDS))],
                                 "the starts were not read in the order they were made")

    def test_starts_made_at_once_each_keep_a_record_of_their_own(self):
        """Sixteen starts at once under the system's sh and each bash, each holding a GIT_
        variable of 8,000 characters: each record is whole, each is read once, and they take
        the numbers 1 to 16."""
        long = "x" * 8000
        for shell in self.shells:
            with self.subTest(shell=shell):
                folder = Scratch.folder("stand-in-at-once")
                bin_dir = stand_in(folder, "nonzero")
                env = child_environment(bin_dir, {}, extra={"GIT_TEST_LONG": long})
                children = [start_stand_in([shell, bin_dir / "git", "at-once", str(index)],
                                           folder, env) for index in range(16)]
                for child in children:
                    child.communicate(timeout=60)
                starts = read_starts(folder)
                self.assertEqual(sorted(path.name for path in (folder / "records").iterdir()),
                                 sorted(str(number) for number in range(1, 17)))
                self.assertEqual(sorted(start.argv[1] for start in starts),
                                 sorted(str(index) for index in range(16)))
                self.assertEqual([start.argv[0] for start in starts], ["at-once"] * 16)
                self.assertEqual([start.git_variables.get("GIT_TEST_LONG") for start in starts],
                                 [long] * 16, "a record was cut or mixed with another")


# ---- the helpers themselves

class Helper(unittest.TestCase):
    """scripts/git_env.py, called directly."""

    def setUp(self):
        self.scratch = Scratch.ensure()
        self.folder = Scratch.folder("helper")
        self.caller = Caller.copy(self.folder)

    def env_with(self, mode, variables):
        folder = Scratch.folder(f"helper-{mode}")
        if mode == "notfound":
            env = child_environment(None, {}, path=self.scratch.no_git_path)
        else:
            env = child_environment(stand_in(folder, mode), {})
        return folder, {**env, **variables}

    def test_the_list_is_the_one_git_gives(self):
        folder, env = self.env_with("ok", {})
        names = in_process(lambda: git_env.local_env_vars(env), env)
        self.assertEqual(tuple(names), self.scratch.names,
                         "git_env.local_env_vars() is not the list git gives")
        self.assertEqual([start.argv for start in read_starts(folder)], [QUERY_ARGS])

    def test_every_listed_variable_is_cleared_and_others_kept(self):
        kept = {"GIT_AUTHOR_DATE": "@1793433600 +0000", "GIT_COMMITTER_DATE": "@1793433600 +0000",
                "GIT_EDITOR": "true", "GIT_TEST_KEEP": "kept", "GIT_PAGER": "",
                "PATH": self.scratch.base.get("PATH", ""), "HOME": str(self.scratch.root)}
        for label, variables in variable_sets(self.caller):
            with self.subTest(variables=label):
                given = {**kept, **variables}
                cleared = in_process(lambda given=given: git_env.environment(given), given)
                self.assertEqual(sorted(name for name in cleared if name in self.scratch.names),
                                 [], "git_env.environment left listed variables in")
                self.assertEqual(cleared, kept, "git_env.environment changed what it should keep")
                self.assertEqual(given, {**kept, **variables}, "it changed its argument")

    def test_a_callers_env_cannot_put_one_back(self):
        target = self.folder / "target"
        target.mkdir()
        own_git("init", "-q", str(target))
        for label, variables in variable_sets(self.caller):
            with self.subTest(variables=label):
                folder, env = self.env_with("ok", {"GIT_AUTHOR_DATE": "@1793433600 +0000",
                                                   **variables})
                before = snapshot(self.caller)
                argv = ["git", "-C", str(target), "rev-parse", "--absolute-git-dir"]
                done = in_process(lambda: git_env.run(argv, env=env, cwd=target,
                                                      capture_output=True, text=True,
                                                      check=False), env, argv, target)
                ident = ["git", "-C", str(target), "-c", "user.name=fixture", "-c",
                         "user.email=fixture@example.org", "var", "GIT_AUTHOR_IDENT"]
                said = in_process(lambda: git_env.run(ident, env=env, cwd=target,
                                                      capture_output=True, text=True,
                                                      check=False), env, ident, target)
                starts = read_starts(folder)
                self.assertEqual(describe_change(before, snapshot(self.caller), self.caller), "")
                self.assertEqual([start.text() for start in starts if start.variables], [])
                self.assertEqual(len(starts), 3, [start.text() for start in starts])
                self.assertEqual(done.stdout.strip(), str((target / ".git").resolve()),
                                 done.stderr)
                self.assertTrue(said.stdout.strip().endswith("1793433600 +0000"),
                                f"GIT_AUTHOR_DATE was not kept: {said.stdout!r} {said.stderr!r}")

    def test_the_query_carries_no_git_variable(self):
        folder, env = self.env_with("ok", {**dict(variable_sets(self.caller))["every"],
                                           "GIT_EDITOR": "true", "GIT_TRACE": "/dev/stdout"})
        names = in_process(lambda: git_env.local_env_vars(env), env)
        self.assertEqual(tuple(names), self.scratch.names)
        starts = read_starts(folder)
        self.assertEqual([start.argv for start in starts], [QUERY_ARGS])
        self.assertEqual(starts[0].git_variables, {}, starts[0].text())

    def test_without_a_list_nothing_is_cleared_and_no_git_starts(self):
        for mode in HELPER_FAILURES:
            with self.subTest(mode=mode):
                every = dict(variable_sets(self.caller))["every"]
                folder, env = self.env_with(mode, every)
                kept = dict(env)
                status = ["git", "status"]
                for call, argv in (
                        (lambda: git_env.local_env_vars(env), None),
                        (lambda: git_env.environment(env), None),
                        (lambda: git_env.run(status, env=env, cwd=self.caller,
                                             capture_output=True, check=False), status)):
                    with self.assertRaises(git_env.GitEnvError) as caught:
                        in_process(call, env, argv, self.caller)
                    self.assertIn(SAID[mode], str(caught.exception))
                    self.assertTrue(str(caught.exception).startswith("git_env: "))
                self.assertEqual(env, kept, "it changed the environment it was given")
                starts = read_starts(folder)
                self.assertEqual([start.text() for start in starts if not start.query()], [],
                                 "a git other than the list query was started")
                if mode != "notfound":
                    self.assertEqual(len(starts), 3)

    def test_the_error_is_no_kind_a_handler_takes_for_gits_own(self):
        for kind in (OSError, ValueError, LookupError, RuntimeError, TypeError,
                     subprocess.SubprocessError):
            self.assertFalse(issubclass(git_env.GitEnvError, kind), kind)

    def test_only_a_git_command_list_is_run(self):
        for argv in (["sh", "-c", "true"], "git status", []):
            with self.subTest(argv=argv), self.assertRaises(git_env.GitEnvError):
                git_env.run(argv, capture_output=True)
        with self.assertRaises(git_env.GitEnvError):
            git_env.run(["git", "status"], shell=True, capture_output=True)


class ShellHelper(unittest.TestCase):
    """scripts/git_env.sh, sourced by a bash that has the variables set, a function named like
    one of them, and no compgen; by the system's bash and the one PATH finds, if another."""

    SCRIPT = ('enable -n compgen 2>/dev/null\n'
              'GIT_COMMON_DIR() { :; }\n'
              'source "$1" || exit 90\n'
              'shift\n'
              'if ! git_env_clear; then\n'
              '  echo CLEAR_FAILED\n'
              '  for name in "$@"; do\n'
              '    if [ -n "${!name+set}" ]; then echo "set $name=${!name}"; fi\n'
              '  done\n'
              '  exit 91\n'
              'fi\n'
              'declare -F GIT_COMMON_DIR >/dev/null && echo FUNCTION_KEPT\n'
              'for name in "$@"; do\n'
              '  if [ -n "${!name+set}" ]; then echo "set $name=${!name}"; fi\n'
              'done\n')

    @classmethod
    def setUpClass(cls):
        # A copy in the scratch folder, as every path a child is given must be inside it.
        cls.helper = Scratch.ensure().root / "shell-helper" / "git_env.sh"
        cls.helper.parent.mkdir()
        shutil.copy2(REPO_ROOT / "scripts" / "git_env.sh", cls.helper)

    def setUp(self):
        self.scratch = Scratch.ensure()
        found = Scratch.program("bash")
        self.bashes = sorted({path for path in (found, "/bin/bash")
                              if path and os.access(path, os.X_OK)})
        Scratch.programs.update(self.bashes)
        self.assertTrue(self.bashes, "no bash")
        self.kept = {"GIT_AUTHOR_DATE": "@1793433600 +0000", "GIT_EDITOR": "true",
                     "GIT_TEST_KEEP": "kept", "GIT_TRACE": "/dev/stdout"}

    def run_bash(self, bash, mode, label):
        names = [*self.scratch.names, *self.kept]
        return run_child(f"shell-helper-{mode}-{label}",
                         [bash, "-c", self.SCRIPT, "bash", str(self.helper), *names],
                         self.scratch.root, variables_of(label), mode=mode, extra=self.kept)

    def test_every_listed_variable_is_unset_and_others_kept(self):
        runs = in_parallel([lambda bash=bash, label=label: (bash, label, self.run_bash(
            bash, "ok", label)) for bash in self.bashes for label in SET_LABELS])
        for bash, label, run in runs:
            with self.subTest(bash=bash, variables=label):
                self.assertEqual(run.code, 0, run.output)
                still = [line for line in run.output.splitlines() if line.startswith("set ")
                         and line[4:].split("=")[0] in self.scratch.names]
                self.assertEqual(still, [], "git_env_clear left listed variables set")
                kept = sorted(line for line in run.output.splitlines() if line.startswith("set "))
                self.assertEqual(kept, sorted(f"set {k}={v}" for k, v in self.kept.items()),
                                 "git_env_clear unset what it should keep")
                self.assertIn("FUNCTION_KEPT", run.output, "git_env_clear removed a function "
                              "named like a listed variable")
                self.assertEqual([start.argv for start in run.starts], [QUERY_ARGS])
                self.assertEqual(run.starts[0].git_variables, {},
                                 "the list query carried GIT_ variables")
                self.assertEqual(run.change, "")

    def test_without_a_list_nothing_is_cleared(self):
        runs = in_parallel([lambda bash=bash, mode=mode: (bash, mode, self.run_bash(
            bash, mode, "every")) for bash in self.bashes for mode in HELPER_FAILURES])
        for bash, mode, run in runs:
            with self.subTest(bash=bash, mode=mode):
                self.assertEqual(run.code, 91, run.output)
                self.assertIn("CLEAR_FAILED", run.output)
                self.assertIn("git_env: ", run.output)
                self.assertIn(SAID[mode], flat(run.output))
                held = sorted(line for line in run.output.splitlines() if line.startswith("set "))
                self.assertEqual(held, sorted(f"set {k}={v}" for k, v in
                                              {**run.variables, **self.kept}.items()),
                                 "git_env_clear cleared something though it had no list")
                self.assertEqual([start.text() for start in run.starts if not start.query()], [])
                self.assertEqual(run.change, "")


def project_minimum_required():
    """The cmake_minimum_required line of the tree's CMakeLists.txt, which sets the policies
    the helper runs under in the project's configure. It reads a call on one line, outside a
    line comment, so it misses one split over lines and does not tell one inside a bracket
    comment from code."""
    for line in (REPO_ROOT / "CMakeLists.txt").read_text(encoding="utf-8").splitlines():
        code = line.split("#", 1)[0].strip()
        if re.match(r"^cmake_minimum_required\s*\(.*\)$", code, re.IGNORECASE):
            return code
    raise AssertionError("test_git_env: no cmake_minimum_required(...) call on one line of "
                         "CMakeLists.txt, outside a line comment, was found, so the CMake helper "
                         "cannot be tested under the policies it runs under")


class CMakeHelper(unittest.TestCase):
    """cmake/ItchGitEnv.cmake, included by a script cmake runs, which then writes out each
    variable it can still see. The script begins with the project's own cmake_minimum_required
    line, so the helper runs under the policies the project's configure sets for it, and not
    under those a bare script has, which differ between CMake versions (CMP0057, which IN_LIST
    needs, is unset in a bare script on CMake 3.x and always set on CMake 4)."""

    SCRIPT = """\
@MINIMUM@
include("${HELPER}")
foreach(name IN LISTS NAMES)
  if(DEFINED ENV{${name}})
    file(WRITE "${OUT}/${name}" "$ENV{${name}}")
  endif()
endforeach()
"""
    KEPT = {"GIT_TEST_SEMICOLONS": "a;b;;c", "GIT_TEST_NEWLINE": "first\nsecond",
            "GIT_PAGER": "", "GIT_TRACE": "/dev/stdout", "GIT_EDITOR": "true",
            "ITCH_NOT_GIT": "x;y"}

    @classmethod
    def setUpClass(cls):
        cls.scratch = Scratch.ensure()
        cls.cmake = Scratch.program("cmake")
        if cls.cmake is None:
            raise AssertionError("test_git_env: cmake is not on PATH, so the helper cannot be "
                                 "checked; put cmake on PATH (it is not skipped)")
        folder = cls.scratch.root / "cmake-helper"
        folder.mkdir()
        cls.script = folder / "script.cmake"
        cls.script.write_text(cls.SCRIPT.replace("@MINIMUM@", project_minimum_required()),
                              encoding="utf-8")
        # A copy in the scratch folder, as every path a child is given must be inside it.
        cls.helper = folder / "ItchGitEnv.cmake"
        shutil.copy2(REPO_ROOT / "cmake" / "ItchGitEnv.cmake", cls.helper)

    def run_script(self, label, variables, mode="ok", path=None, kept=None, extra_args=()):
        kept = self.KEPT if kept is None else kept
        out = Scratch.folder(f"cmake-helper-out-{label}")
        names = ";".join([*self.scratch.names, *kept])
        run = run_child(f"cmake-helper-{label}",
                        [self.cmake, f"-DHELPER={self.helper}",
                         f"-DOUT={out}", f"-DNAMES={names}", *extra_args, "-P", str(self.script)],
                        self.scratch.root, variables, mode=mode, extra=kept, path=path)
        run.result = {path.name: path.read_text(encoding="utf-8") for path in out.iterdir()}
        return run

    def test_every_listed_variable_is_unset_and_others_kept(self):
        runs = in_parallel([lambda label=label: (label, self.run_script(label, variables_of(
            label))) for label in SET_LABELS])
        for label, run in runs:
            with self.subTest(variables=label):
                self.assertEqual(run.code, 0, run.output)
                self.assertEqual(sorted(set(run.result) & set(self.scratch.names)), [],
                                 "the helper left listed variables set")
                self.assertEqual(run.result, self.KEPT, "the helper did not keep the others as "
                                 "they were")
                # The stand-in first on PATH is git by name and the finder's git both: asked by
                # name, then by the finder, which first starts it for its version.
                self.assertEqual([start.argv for start in run.starts],
                                 [QUERY_ARGS, ["--version"], QUERY_ARGS])
                self.assertEqual([{k: v for k, v in start.git_variables.items() if v}
                                  for start in run.starts], [{}, {}, {}],
                                 "git was started with GIT_ variables with a value")

    def test_git_found_only_by_the_finder(self):
        folder = Scratch.folder("cmake-helper-finder")
        bin_dir = stand_in(folder, "ok")
        run = self.run_script("finder", variables_of("every"), mode="notfound",
                              extra_args=[f"-DCMAKE_PROGRAM_PATH={bin_dir}"])
        self.assertEqual(run.code, 0, run.output)
        starts = read_starts(folder)
        self.assertEqual([start.text() for start in starts
                          if not start.query() and start.argv[:1] != ["--version"]], [],
                         "the finder's git was started other than for its version and the list")
        self.assertEqual([start.text() for start in starts if start.variables], [],
                         "the finder's git was started with listed variables")
        self.assertTrue(any(start.query() for start in starts), run.output)
        self.assertEqual(sorted(set(run.result) & set(self.scratch.names)), [])
        self.assertEqual(run.result, self.KEPT)

    def finder_longer(self, label, mode):
        """A run of the script with the stand-in first on PATH giving git's list, and a second,
        of the mode, where CMake's finder looks first, with NEWER_NAME set as well: (the run,
        the second stand-in's starts)."""
        self.assertNotIn(NEWER_NAME, self.scratch.names, "git now lists the test's extra name")
        folder = Scratch.folder(f"cmake-helper-{label}-finder")
        bin_dir = stand_in(folder, mode)
        run = self.run_script(label, variables_of("every"),
                              kept={**self.KEPT, NEWER_NAME: "the caller's"},
                              extra_args=[f"-DCMAKE_PROGRAM_PATH={bin_dir}"])
        return run, read_starts(folder)

    def test_a_name_only_the_finders_git_lists_is_unset(self):
        """git by name and the git CMake's finder names differ, and only the finder's lists
        NEWER_NAME: the helper asks both, and unsets every name on either list."""
        run, finders = self.finder_longer("finder-longer", "longer")
        self.assertEqual(run.code, 0, run.output)
        self.assertTrue(any(start.query() for start in run.starts), run.output)
        self.assertTrue(any(start.query() for start in finders),
                        "the helper did not ask the git the finder names for its list")
        self.assertNotIn(NEWER_NAME, run.result,
                         "a name only the finder's git lists was left set")
        self.assertEqual(run.result, self.KEPT)
        self.assertEqual([start.text() for start in run.starts + finders
                          if {k: v for k, v in start.git_variables.items() if v}], [],
                         "git was started with GIT_ variables with a value")

    def test_a_finders_git_without_a_list_stops_the_script(self):
        """git by name gives its list, and the git the finder names cannot: the script stops
        with the helper's message for it, naming that git."""
        modes = [mode for mode in HELPER_FAILURES if mode != "notfound"] + ["killed-SEGV"]
        runs = in_parallel([lambda mode=mode: (mode, *self.finder_longer(f"finder-{mode}", mode))
                            for mode in modes])
        for mode, run, finders in runs:
            with self.subTest(mode=mode):
                said = UNFINISHED if mode.startswith("killed-") else (CMAKE_SAID[mode],)
                errors = cmake_errors(run.output)
                self.assertTrue(all(text in errors for text in said) and
                                "cmake-helper-finder-" in errors,
                                f"the helper did not stop with its message for the finder's git "
                                f"of mode {mode}: {errors or run.output[-600:]}")
                self.assertNotEqual(run.code, 0, run.output)
                self.assertTrue(any(start.query() for start in finders), run.output)

    def root_run(self, label, mode="ok", new=True, var=False, camel=False):
        """A run of the script with NEWER_NAME set and a stand-in of mode "longer" in the folder
        GIT_ROOT names, as a variable of the environment or, with var, given with -D; with
        camel, a second where the environment's Git_ROOT points; and with new, CMP0144 made NEW
        where a policy version leaves it unset, as it is for the fetched code's finder: (the
        run, the GIT_ROOT stand-in's starts, the Git_ROOT one's)."""
        self.assertNotIn(NEWER_NAME, self.scratch.names, "git now lists the test's extra name")
        upper = Scratch.folder(f"cmake-helper-{label}-upper-root")
        stand_in(upper, "longer")
        kept = {**self.KEPT, NEWER_NAME: "the caller's"}
        extra_args = ["-DCMAKE_POLICY_DEFAULT_CMP0144=NEW"] if new else []
        if var:
            extra_args.append(f"-DGIT_ROOT={upper}")
        else:
            kept["GIT_ROOT"] = str(upper)
        camel_folder = None
        if camel:
            camel_folder = Scratch.folder(f"cmake-helper-{label}-camel-root")
            stand_in(camel_folder, "longer")
            kept["Git_ROOT"] = str(camel_folder)
        run = self.run_script(label, variables_of("every"), mode=mode, kept=kept,
                              extra_args=extra_args)
        run.kept = kept
        return run, read_starts(upper), read_starts(camel_folder) if camel else []

    def test_a_name_only_the_git_root_git_lists_is_unset(self):
        """Where CMP0144 is NEW for the fetched code, its finder names the git in the folder
        GIT_ROOT points at before git by name: the helper's finder names it too, and asks it,
        with no git started with GIT_ROOT or any other GIT_ variable that has a value."""
        run, upper, _ = self.root_run("upper-root")
        self.assertEqual(run.code, 0, run.output)
        self.assertTrue(any(start.query() for start in run.starts), run.output)
        self.assertTrue(any(start.query() for start in upper),
                        "the helper did not ask the git in the folder GIT_ROOT points at")
        self.assertNotIn(NEWER_NAME, run.result,
                         "a name only the GIT_ROOT git lists was left set")
        self.assertEqual(run.result, {**self.KEPT, "GIT_ROOT": run.kept["GIT_ROOT"]})
        self.assertEqual([start.text() for start in run.starts + upper
                          if {k: v for k, v in start.git_variables.items() if v}], [],
                         "git was started with GIT_ variables with a value")

    def test_with_no_git_by_name_the_git_root_git_is_asked(self):
        """No git on PATH, and CMP0144 NEW for the fetched code: the git in the folder GIT_ROOT
        points at is the one the fetched code's finder names, so the helper's finds it, asks
        it and clears its names, and does not take the machine for one without git."""
        run, upper, _ = self.root_run("upper-root-no-git", mode="notfound")
        self.assertEqual(run.code, 0, run.output)
        self.assertNotIn("git environment: no git can be started", flat(run.output))
        self.assertTrue(any(start.query() for start in upper),
                        "the helper did not ask the git in the folder GIT_ROOT points at")
        self.assertEqual(sorted(set(run.result) & {*self.scratch.names, NEWER_NAME}), [],
                         "the helper left set names the GIT_ROOT git lists")
        self.assertEqual(run.result, {**self.KEPT, "GIT_ROOT": run.kept["GIT_ROOT"]})
        self.assertEqual([start.text() for start in upper
                          if {k: v for k, v in start.git_variables.items() if v}], [],
                         "git was started with GIT_ variables with a value")

    def test_the_finder_searches_the_roots_as_the_fetched_codes_does(self):
        """With CMP0144 left unset, as the fetched code's policy versions leave it, its finder
        searches no GIT_ROOT, of the environment or given with -D, and the helper's does not
        either: git by name is the git it names, and the GIT_ROOT git is never started. Where
        CMP0144 is NEW, with Git_ROOT and GIT_ROOT both set, the finder searches Git_ROOT first,
        and the helper's names that git too."""
        cases = [("unset-env", dict(new=False)), ("unset-var", dict(new=False, var=True)),
                 ("new-both", dict(camel=True))]
        runs = in_parallel([lambda label=label, how=how: (label, *self.root_run(label, **how))
                            for label, how in cases])
        for label, run, upper, camel in runs:
            with self.subTest(case=label):
                self.assertEqual(run.code, 0, run.output)
                self.assertEqual([start.text() for start in upper], [],
                                 "the git in the folder GIT_ROOT points at was started")
                if label == "new-both":
                    self.assertTrue(any(start.query() for start in camel),
                                    "the helper did not ask the git Git_ROOT points at")
                    self.assertNotIn(NEWER_NAME, run.result)
                else:
                    self.assertEqual(run.result, run.kept,
                                     "the helper changed what git by name does not list")

    def test_no_git_to_start_keeps_everything(self):
        for label, extra in (("no-git", ["-DCMAKE_DISABLE_FIND_PACKAGE_Git=ON"]),
                             ("cached-git", [f"-DGIT_EXECUTABLE={Scratch.root}/no-such/git"])):
            with self.subTest(case=label):
                run = self.run_script(label, variables_of("dir-tree"), mode="notfound",
                                      extra_args=extra)
                self.assertEqual(run.code, 0, run.output)
                self.assertIn("git environment: no git can be started", flat(run.output))
                self.assertEqual(run.result, {**self.KEPT, **run.variables},
                                 "with nothing to clear, the helper changed the environment")

    def test_without_a_list_the_script_stops(self):
        runs = in_parallel([lambda mode=mode: (mode, self.run_script(
            f"stopped-{mode}", variables_of("every"), mode=mode))
            for mode in HELPER_FAILURES if mode != "notfound"])
        for mode, run in runs:
            with self.subTest(mode=mode):
                self.assertNotEqual(run.code, 0, run.output)
                self.assertIn(CMAKE_SAID[mode], cmake_errors(run.output),
                              "the helper did not stop with its message for the mode")
                self.assertEqual([start.text() for start in run.starts if not start.query()], [])


def cmake_errors(output):
    """The text of every `CMake Error` block of a configure's output, flattened."""
    blocks, current = [], None
    for line in output.splitlines():
        if line.startswith("CMake Error"):
            current = [line]
            blocks.append(current)
        elif line.startswith(("CMake Warning", "CMake Deprecation", "-- ")):
            current = None
        elif current is not None:
            current.append(line)
    return " | ".join(flat("\n".join(block)) for block in blocks)


# ---- every place is found

STARTERS = {"run", "Popen", "call", "check_call", "check_output", "getoutput",
            "getstatusoutput", "system", "popen", "execl", "execle", "execlp", "execlpe", "execv",
            "execve", "execvp", "execvpe", "spawnl", "spawnle", "spawnlp", "spawnlpe", "spawnv",
            "spawnve", "spawnvp", "spawnvpe", "posix_spawn", "posix_spawnp", "spawn",
            "create_subprocess_exec", "create_subprocess_shell", "startfile"}
GIT_ATTRIBUTES = {"run", "environment", "local_env_vars"}
# The helpers, which start git on purpose, and this test, whose own starts and children are
# held by check_child and test_the_tests_own_starts_are_checked rather than by the scan.
UNSCANNED = {"scripts/git_env.py": "the Python helper", "scripts/git_env.sh": "the shell helper",
             "cmake/ItchGitEnv.cmake": "the CMake helper", "scripts/test_git_env.py": "this test"}
# Formats in which nothing is run: a mention of git in one starts nothing.
PROSE_SUFFIXES = {".md": "Markdown: prose, of which nothing is run"}
# Each string the scan would take for git started, which is not: by (file, function or
# <module>, the string), how many times it occurs there, the command word that alone makes it
# a hit (or None), and why it starts nothing. The command words are the local git's, so an
# entry tied to a word is expected that many times where the local git lists the word and not
# at all where it does not (git 2.54 lists history, git 2.47 does not); every other entry is
# expected exactly that many times on any host, so a stale entry fails everywhere.
SCAN_ALLOWED = {
    ("scripts/review_report.py", "main", "commits not checked: no full git history here"):
        (1, "history", "a line of the report, prose that names git's history"),
    ("scripts/test_check_sh.py", "CheckSh.setUp", "git"):
        (2, None, "the fixture's link to git: its name in the stubs folder, and shutil.which's "
                  "lookup of the git it links to; neither starts anything"),
}


def scan_allowed_count(key):
    """How many times SCAN_ALLOWED's entry key is expected with the local git's commands."""
    count, word, _ = SCAN_ALLOWED[key]
    return count if word is None or word in Scratch.commands else 0
C_FAMILY = {".c", ".cc", ".cpp", ".cxx", ".h", ".hh", ".hpp", ".hxx", ".js", ".mjs", ".cjs",
            ".ts", ".css", ".m", ".mm", ".java", ".go", ".rs", ".swift"}
MARKUP = {".html", ".htm", ".svg", ".xml"}
SHELL_SUFFIXES = {".sh", ".bash", ".zsh", ".ksh", ".dash"}


def git_patterns():
    """(rules, word): the scan's rules on a text, and git as a program, alone or as a path."""
    commands = "|".join(sorted(map(re.escape, Scratch.commands), key=len, reverse=True))
    word = r"(?:(?<=[\s\"'`(=;&|{\[,])|^)(?:[^\s\"'`()=;&|<>]*/)?git(?![\w.@-])"
    rules = [
        # git followed by an option, a placeholder or one of git's commands.
        re.compile(word + r"[\"'`]?(?:\s|\\\n)+[\"'`]?(?:-|[$%{@]|(?:" + commands +
                   r")(?![\w-]))", re.MULTILINE),
        # git quoted whole, as an argv element or a command word.
        re.compile(r"([\"'`])(?:[^\s\"'`]*/)?git\1"),
        # git as an assignment's value, or as the last word of a command or an argument list.
        re.compile(r"=\s*[\"']?(?:[^\s\"'`;&|()]*/)?git[\"']?(?=[ \t]*(?:$|[;&|)\]},]))",
                   re.MULTILINE),
        re.compile(word + r"(?=[ \t]*(?:$|[;&|)\]><,]))", re.MULTILINE),
    ]
    return rules, re.compile(r"\A(?:\S*/)?git\Z")


CMAKE_FINDS_GIT = re.compile(r"find_package\s*\(\s*Git\b|\bGIT_EXECUTABLE\b|\bGIT_REPOSITORY\b",
                             re.IGNORECASE)


def git_hits(text, rules):
    """(offset, what) for each place a text starts git by the scan's rule."""
    hits = []
    for rule in rules:
        hits += [(match.start(), match.group(0).strip()) for match in rule.finditer(text)]
    return sorted(set(hits))


def blank(text, start, end):
    """text with start:end made spaces, its line breaks kept, so that offsets and lines hold."""
    return text[:start] + re.sub(r"[^\n]", " ", text[start:end]) + text[end:]


def strip_hash_comments(text):
    """Comments that start with #: a whole line, or after a space outside quotes on its line."""
    lines = text.split("\n")
    for number, line in enumerate(lines):
        quote = None
        for index, char in enumerate(line):
            if quote:
                if char == quote:
                    quote = None
                elif char == "\\" and quote == '"':
                    continue
            elif char in "'\"":
                quote = char
            elif char == "#" and (index == 0 or line[index - 1] in " \t") and \
                    not line[:index].rstrip().endswith("$"):
                lines[number] = line[:index] + " " * (len(line) - index)
                break
    return "\n".join(lines)


def strip_c_comments(text):
    """// and /* */ comments, outside "", '' and `` strings."""
    out, index, quote = text, 0, None
    while index < len(text):
        char = text[index]
        if quote:
            if char == "\\":
                index += 2
                continue
            if char == quote:
                quote = None
        elif char in "\"'`":
            quote = char
        elif text.startswith("//", index):
            end = text.find("\n", index)
            end = len(text) if end < 0 else end
            out = blank(out, index, end)
            index = end
            continue
        elif text.startswith("/*", index):
            end = text.find("*/", index + 2)
            end = len(text) if end < 0 else end + 2
            out = blank(out, index, end)
            index = end
            continue
        index += 1
    return out


def strip_markup_comments(text):
    for match in re.finditer(r"<!--.*?-->", text, re.DOTALL):
        text = blank(text, match.start(), match.end())
    return text


def first_line(path):
    try:
        with open(path, "rb") as stream:
            return stream.readline(200)
    except OSError:
        return b""


def is_shell(path):
    line = first_line(path)
    return path.suffix in SHELL_SUFFIXES or (
        line.startswith(b"#!") and re.search(rb"\b(?:ba|z|k|da)?sh\b", line) is not None
        and b"python" not in line)


def is_python(path):
    line = first_line(path)
    return path.suffix == ".py" or (line.startswith(b"#!") and b"python" in line)


def ignored_paths(root):
    """The tree's own .gitignore, read here: (names ignored at any depth, patterns of paths
    from the top). Only the forms it uses are read; any other stops the scan, so that no
    pattern can hide more than it says."""
    path = root / ".gitignore"
    anywhere, anchored = set(), []
    if not path.is_file():
        return anywhere, anchored
    for line in path.read_text(encoding="utf-8").splitlines():
        entry = line.strip()
        if not entry or entry.startswith("#"):
            continue
        if entry.startswith("!") or "**" in entry or "\\" in entry:
            raise AssertionError(f"test_git_env: .gitignore's {entry!r} is a form the scan does "
                                 "not read")
        if entry.startswith("/"):
            anchored.append(entry.strip("/"))
        elif "/" not in entry.rstrip("/"):
            anywhere.add(entry.rstrip("/"))
        else:
            raise AssertionError(f"test_git_env: .gitignore's {entry!r} is a form the scan does "
                                 "not read")
    return anywhere, anchored


def tree_files(root):
    """Every file of the tree, by the file system: all but .git and Python's caches at any
    depth, and what the tree's .gitignore says is not part of it (its build folders and data at
    the top among them). A link to a folder is not followed."""
    anywhere, anchored = ignored_paths(root)
    anywhere |= {".git", "__pycache__"}
    for folder, dirs, files in os.walk(root):
        relative = Path(folder).relative_to(root)
        keep = []
        for name in sorted(dirs):
            rel = (relative / name).as_posix()
            if name in anywhere or any(fnmatch.fnmatchcase(rel, pattern) for pattern in anchored):
                continue
            if not os.path.islink(os.path.join(folder, name)):
                keep.append(name)
        dirs[:] = keep
        for name in sorted(files):
            rel = (relative / name).as_posix()
            if name in anywhere or any(fnmatch.fnmatchcase(rel, pattern) for pattern in anchored):
                continue
            path = Path(folder) / name
            if path.is_file() and not path.is_symlink():
                yield path


def read_text(path):
    data = path.read_bytes()
    if b"\0" in data:
        return None
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return None


class PythonScan(ast.NodeVisitor):
    """The strings that start git, and the calls into git_env, of one Python file."""

    def __init__(self, relative, rules, alone):
        self.relative = relative
        self.rules, self.alone = rules, alone
        self.scope = []
        self.violations = []
        self.hits = []
        self.places = collections.Counter()
        self.allowed = set()
        self.docstrings = set()

    def where(self, node):
        return f"{self.relative}:{node.lineno}"

    def qualname(self):
        return ".".join(self.scope) or "<module>"

    def visit_scope(self, node):
        self.scope.append(node.name)
        self.generic_visit(node)
        self.scope.pop()

    visit_FunctionDef = visit_AsyncFunctionDef = visit_ClassDef = visit_scope

    def visit_Expr(self, node):
        if isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
            self.docstrings.add(id(node.value))
        self.generic_visit(node)

    def visit_ImportFrom(self, node):
        if node.module == "git_env":
            self.violations.append(f"{self.where(node)}: `from git_env import` hides its calls "
                                   "from this scan; call git_env.run")
        self.generic_visit(node)

    def visit_Import(self, node):
        for alias in node.names:
            if alias.name == "git_env" and alias.asname not in (None, "git_env"):
                self.violations.append(f"{self.where(node)}: git_env imported as {alias.asname}")
        self.generic_visit(node)

    @staticmethod
    def is_helper_call(node):
        return (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and isinstance(node.func.value, ast.Name) and node.func.value.id == "git_env"
                and node.func.attr in GIT_ATTRIBUTES)

    def visit_Call(self, node):
        if self.is_helper_call(node):
            self.places[(self.relative, self.qualname())] += 1
            if node.func.attr == "run" and node.args and isinstance(node.args[0], ast.List) and \
                    node.args[0].elts and isinstance(node.args[0].elts[0], ast.Constant):
                self.allowed.add(id(node.args[0].elts[0]))
        self.generic_visit(node)

    def check(self, node, text):
        if id(node) in self.docstrings or id(node) in self.allowed:
            return
        if self.alone.match(text) or git_hits(text, self.rules):
            self.hits.append((node.lineno, self.qualname(), text))

    def visit_Constant(self, node):
        if isinstance(node.value, str):
            self.check(node, node.value)

    def visit_JoinedStr(self, node):
        text = "".join(part.value if isinstance(part, ast.Constant) else "{}"
                       for part in node.values)
        self.check(node, text)
        for part in node.values:
            if isinstance(part, ast.FormattedValue):
                self.visit(part)


def bound_and_spread(tree, scan):
    """A git argv bound to a name is allowed when every use of the name in its function is
    spread first into a list given straight to git_env.run."""
    def visit(node, scope):
        for child in ast.iter_child_nodes(node):
            inner = child if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef,
                                                ast.ClassDef)) else scope
            if isinstance(child, ast.Assign) and len(child.targets) == 1 and \
                    isinstance(child.targets[0], ast.Name) and \
                    isinstance(child.value, (ast.List, ast.Tuple)) and child.value.elts and \
                    isinstance(child.value.elts[0], ast.Constant) and \
                    scan.alone.match(str(child.value.elts[0].value)):
                if spread_only(scope, child.targets[0].id):
                    scan.allowed.add(id(child.value.elts[0]))
            visit(child, inner)
    visit(tree, tree)


def spread_only(scope, name):
    uses = [inner for inner in ast.walk(scope)
            if isinstance(inner, ast.Name) and inner.id == name and isinstance(inner.ctx, ast.Load)]
    good = set()
    for call in ast.walk(scope):
        if PythonScan.is_helper_call(call) and call.func.attr == "run" and call.args and \
                isinstance(call.args[0], ast.List) and call.args[0].elts and \
                isinstance(call.args[0].elts[0], ast.Starred) and \
                isinstance(call.args[0].elts[0].value, ast.Name) and \
                call.args[0].elts[0].value.id == name:
            good.add(id(call.args[0].elts[0].value))
    return bool(uses) and all(id(use) in good for use in uses)


def scan_python(relative, text, rules, alone):
    """(violations, hits, places) of one Python file."""
    try:
        tree = ast.parse(text, filename=relative)
    except SyntaxError:
        return [], None, collections.Counter()
    scan = PythonScan(relative, rules, alone)
    bound_and_spread(tree, scan)
    scan.visit(tree)
    return scan.violations, scan.hits, scan.places


def json_strings(value, path=()):
    if isinstance(value, dict):
        for key, inner in value.items():
            yield path + (key,), key
            yield from json_strings(inner, path + (key,))
    elif isinstance(value, list):
        for number, inner in enumerate(value):
            yield from json_strings(inner, path + (number,))
    elif isinstance(value, str):
        yield path, value


def scan_tree(root):
    """(hits, places, shell): every place outside the helpers and this test that starts git by
    the scan's rule, as (file, line, scope, text); the calls into git_env by (file, function);
    and the shell scripts, with their hits."""
    rules, alone = git_patterns()
    hits, places, shell, violations = [], collections.Counter(), {}, []
    for path in tree_files(root):
        relative = path.relative_to(root).as_posix()
        if relative in UNSCANNED or path.suffix in PROSE_SUFFIXES:
            continue
        text = read_text(path)
        if text is None:
            continue
        if is_python(path):
            found, python_hits, counted = scan_python(relative, text, rules, alone)
            violations += found
            places += counted
            if python_hits is not None:
                hits += [(relative, line, scope, what) for line, scope, what in python_hits]
                continue
        if path.suffix == ".json":
            try:
                document = json.loads(text)
            except ValueError:
                document = None
            if document is not None:
                # A fault's command is the one thing of a fault file that is run: its
                # mutations are the planted code of a fault-matrix copy, the rest prose.
                faults = relative.startswith("scripts/faults/") and isinstance(document, dict)
                for where, value in json_strings(document):
                    if faults and not (len(where) > 2 and where[0] == "faults" and
                                       where[2] == "command"):
                        continue
                    if alone.match(value) or git_hits(value, rules):
                        hits.append((relative, 0, "/".join(map(str, where)), value))
                continue
        if path.suffix in C_FAMILY:
            code = strip_c_comments(text)
        elif path.suffix in MARKUP:
            code = strip_markup_comments(text)
        else:
            code = strip_hash_comments(text)
        found = [(code.count("\n", 0, offset) + 1, what) for offset, what in git_hits(code, rules)]
        if path.name == "CMakeLists.txt" or path.suffix == ".cmake":
            found += [(code.count("\n", 0, match.start()) + 1, match.group(0))
                      for match in CMAKE_FINDS_GIT.finditer(code)]
        if is_shell(path):
            shell[relative] = (code.split("\n"), sorted(found))
            continue
        hits += [(relative, line, "", what) for line, what in found]
    return hits, places, shell, violations


def shell_clearing(lines):
    """(source line, call line, problems) of a shell script's clearing, by line index."""
    problems = []

    def stops(index):
        line = lines[index]
        if re.search(r"\|\|\s*exit\b|\|\|\s*\{.*\bexit\b.*\}", line):
            return True
        if re.search(r"\|\|\s*\{\s*$", line):
            for later in lines[index + 1:]:
                if re.match(r"^\s*\}", later):
                    return False
                if re.search(r"\bexit\s+[1-9]", later):
                    return True
        return False

    source = next((i for i, line in enumerate(lines)
                   if re.match(r"^\s*(?:source|\.)\s+\S*git_env\.sh\b", line)), None)
    call = next((i for i, line in enumerate(lines) if re.match(r"^\s*git_env_clear\b", line)),
                None)
    if source is None:
        problems.append("it does not source scripts/git_env.sh")
    elif not stops(source):
        problems.append(f"line {source + 1} sources scripts/git_env.sh with no explicit stop "
                        "when it cannot be read")
    if call is None:
        problems.append("it does not call git_env_clear")
    elif not stops(call):
        problems.append(f"line {call + 1} calls git_env_clear with no explicit stop on failure")
    if source is not None and call is not None and call < source:
        problems.append("it calls git_env_clear before it sources the helper")
    return source, call, problems


def first_action(lines):
    """The index of the first line that does more than set the script up: not a comment, a
    blank, `set`, an assignment, or a `cd ... || exit`."""
    for index, line in enumerate(lines):
        text = line.strip()
        if not text or text.startswith("#!") or text.startswith("set ") or \
                re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", text) or \
                re.match(r"^cd\s.*\|\|\s*exit\s+\d+$", text):
            continue
        return index
    return len(lines)


class Completeness(unittest.TestCase):
    """Every place that starts git, found by walking the tree, goes through a helper, and has
    a run in Sites or CMakeConfigure."""

    SELF = "scripts/test_git_env.py"

    @classmethod
    def setUpClass(cls):
        Scratch.ensure()
        cls.hits, cls.places, cls.shell, cls.violations = scan_tree(REPO_ROOT)

    def test_nothing_but_the_helpers_starts_git(self):
        counted = collections.Counter()
        problems = list(self.violations)
        for relative, line, scope, what in self.hits:
            key = (relative, scope, what)
            if key in SCAN_ALLOWED:
                counted[key] += 1
                continue
            where = f"{relative}:{line}" + (f" ({scope})" if scope else "")
            problems.append(f"{where}: {what!r} starts git other than through a helper")
        for key, (_, word, _) in SCAN_ALLOWED.items():
            count = scan_allowed_count(key)
            if counted[key] != count:
                unlisted = f", as the local git does not list {word}" if not count else ""
                problems.append(f"SCAN_ALLOWED's {key} is there {counted[key]} times, not "
                                f"{count}{unlisted}")
        self.assertEqual(problems, [], "\n".join(problems))

    def test_every_helper_call_is_a_registered_site(self):
        places = collections.Counter({place: count for place, count in self.places.items()
                                      if place[0] != self.SELF})
        problems = []
        for place, count in sorted(places.items()):
            if place not in PYTHON_SITES:
                problems.append(f"{place} calls git_env with no run in Sites: add it to "
                                "PYTHON_SITES with a run that drives it")
            elif count != len(PYTHON_SITES[place][1]):
                problems.append(f"{place} calls git_env {count} times, and PYTHON_SITES gives "
                                f"{len(PYTHON_SITES[place][1])}: register what each starts")
        problems += [f"{place} in PYTHON_SITES no longer calls git_env"
                     for place in sorted(set(PYTHON_SITES) - set(places))]
        tests = {name[len("test_"):] for name in dir(Sites) if name.startswith("test_")}
        problems += [f"{run} has no test in Sites" for run, _ in PYTHON_SITES.values()
                     if run not in tests]
        self.assertEqual(problems, [], "\n".join(problems))

    def test_every_shell_script_that_runs_git_clears_first(self):
        problems, sourcing = [], set()
        for relative, (code, found) in sorted(self.shell.items()):
            sources = any(re.match(r"^\s*(?:source|\.)\s+\S*git_env\.sh\b", line)
                          for line in code)
            if sources:
                sourcing.add(relative)
            if not found and not sources and relative not in SHELL_SITES:
                continue
            source, call, issues = shell_clearing(code)
            first = first_action(code)
            if source is not None and call is not None:
                early = [(line, what) for line, what in found if line - 1 <= max(source, call)]
                if early:
                    issues.append(f"git started on line {early[0][0]} ({early[0][1]!r}) before "
                                  "the clearing")
                if min(source, call) > first:
                    issues.append(f"line {first + 1} runs before the clearing")
            problems += [f"{relative}: {issue}" for issue in issues]
        self.assertEqual(problems, [], "\n".join(problems))
        self.assertEqual(sorted(sourcing), sorted(SHELL_SITES),
                         "the scripts that source scripts/git_env.sh are not SHELL_SITES")

    def test_the_configure_clears_before_any_dependency(self):
        problems = []
        lines = (REPO_ROOT / "CMakeLists.txt").read_text(encoding="utf-8").splitlines()
        code = [line.split("#", 1)[0] for line in lines]
        include = next((i for i, line in enumerate(code)
                        if re.match(r"^\s*include\s*\(\s*ItchGitEnv\b", line)), None)
        dependency = re.compile(r"^\s*(?:include\s*\(\s*ItchDependencies\b|FetchContent_|"
                                r"ExternalProject_|add_subdirectory\s*\(|find_package\s*\(|"
                                r"itch_require_)", re.IGNORECASE)
        first = next((i for i, line in enumerate(code) if dependency.match(line)), len(code))
        if include is None:
            problems.append("CMakeLists.txt does not include(ItchGitEnv)")
        elif include > first:
            problems.append(f"CMakeLists.txt includes ItchGitEnv on line {include + 1}, after "
                            f"line {first + 1} adds dependencies")
        else:
            # The include is OPTIONAL with a RESULT_VARIABLE, so that a missing helper gives one
            # message: the stop that follows it, before any dependency.
            found = re.match(r"^\s*include\s*\(\s*ItchGitEnv\s+OPTIONAL\s+RESULT_VARIABLE\s+"
                             r"(\w+)\s*\)\s*$", code[include])
            between = "\n".join(code[include + 1:first])
            stop = found and re.search(
                r"^\s*if\s*\(\s*NOT\s+" + found.group(1) + r"\s*\)\s*\n\s*message\s*\(\s*"
                r"FATAL_ERROR\b[^)]*\)\s*\n\s*endif\s*\(\s*\)", between, re.MULTILINE)
            if not stop:
                problems.append(f"CMakeLists.txt line {include + 1} does not include ItchGitEnv "
                                "OPTIONAL with a RESULT_VARIABLE followed, before any dependency, "
                                "by `if(NOT <it>)`, a FATAL_ERROR and `endif()`, so a missing "
                                "helper would not stop the configure")
        including = sorted(path.relative_to(REPO_ROOT).as_posix()
                           for path in tree_files(REPO_ROOT)
                           if (path.name == "CMakeLists.txt" or path.suffix == ".cmake")
                           and re.search(r"^\s*include\s*\(\s*ItchGitEnv",
                                         path.read_text(encoding="utf-8"), re.MULTILINE))
        if including != sorted(CMAKE_SITES):
            problems.append(f"ItchGitEnv is included by {including}, not {sorted(CMAKE_SITES)}")
        self.assertEqual(problems, [], "\n".join(problems))

    def test_the_tests_own_starts_are_checked(self):
        """This test is not scanned: each process it starts is started in own_query, own_git,
        run_child or start_stand_in, which check first, and each call into git_env is the body
        of a lambda in Helper, the form in which Helper gives its calls to in_process to check
        first, or is in test_only_a_git_command_list_is_run, whose calls start nothing. The
        check goes by the names of the module and of the innermost enclosing function as
        written, so it catches the direct slip and not a start reached by another name or
        through another module: a nested function given an allowed name, an alias (sp =
        subprocess), getattr, __import__, sys.modules or a module it does not know all get past
        it, and it does not see whether each such lambda reaches in_process."""
        tree = ast.parse((REPO_ROOT / self.SELF).read_text(encoding="utf-8"))
        starting = {"own_query", "own_git", "run_child", "start_stand_in"}
        problems = []

        def visit(node, scopes):
            for child in ast.iter_child_nodes(node):
                inner = scopes + [child.name] if isinstance(
                    child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) else scopes
                if isinstance(child, ast.Call) and isinstance(child.func, ast.Attribute) and \
                        isinstance(child.func.value, ast.Name):
                    module, name = child.func.value.id, child.func.attr
                    where = ".".join(scopes) or "<module>"
                    if module == "git_env" and name in GIT_ATTRIBUTES:
                        if "Helper" not in scopes[:1] or not (
                                isinstance(node, ast.Lambda) or
                                scopes[-1] == "test_only_a_git_command_list_is_run"):
                            problems.append(f"line {child.lineno}: git_env.{name} in {where}, "
                                            "not in a lambda of Helper's for in_process")
                    elif module in ("subprocess", "os", "asyncio") and name in STARTERS and \
                            scopes[-1:] not in [[function] for function in starting]:
                        problems.append(f"line {child.lineno}: {module}.{name} in {where}, "
                                        "which does not check first")
                visit(child, inner)
        visit(tree, [])
        for name, check in (("own_git", "check_child"), ("run_child", "check_child"),
                            ("start_stand_in", "check_child"),
                            ("in_process", "check_child"), ("own_git", "check_own_environment"),
                            ("own_query", "without_git_variables")):
            function = next(node for node in ast.walk(tree)
                            if isinstance(node, ast.FunctionDef) and node.name == name)
            called = {inner.func.id if isinstance(inner.func, ast.Name) else inner.func.attr
                      for inner in ast.walk(function) if isinstance(inner, ast.Call)
                      and isinstance(inner.func, (ast.Name, ast.Attribute))}
            if check not in called:
                problems.append(f"{name} does not call {check}")
        self.assertEqual(problems, [], "\n".join(problems))

    def test_each_piece_needs_a_start_of_its_own(self):
        """missing_pieces matches pieces to starts one to one."""
        def starts(*texts):
            return [Start({}, QUERY_ARGS), *(Start({}, text.split()) for text in texts)]
        head = "-C /t rev-parse --short=12 HEAD"
        self.assertEqual(missing_pieces(starts(head), ["-C {target} rev-parse --short=12 HEAD"] * 2,
                                        "/t"), [head])
        self.assertEqual(missing_pieces(starts(head, head), [head, head]), [])
        self.assertEqual(missing_pieces(starts("rev-parse HEAD"), ["rev-parse", "HEAD"]), ["HEAD"])
        self.assertEqual(missing_pieces(starts(), [None]), [])
        # The first piece fits both starts and the second only the first: a greedy first fit
        # would leave the second without one.
        self.assertEqual(missing_pieces(starts("status --porcelain -- bench", "status x"),
                                        ["status", "-- bench"]), [])


# ---- every place, run with the variables set

class Target:
    """The scratch copies the places run in, each with a git history of its own."""

    python = None
    rewordings = None
    shell = None
    check = None
    no_helper = None
    lock = threading.Lock()

    @classmethod
    def build_python(cls):
        with cls.lock:
            return cls.python or cls.make_python()

    @classmethod
    def build_rewordings(cls):
        with cls.lock:
            return cls.rewordings or cls.make_rewordings()

    @classmethod
    def build_shell(cls):
        with cls.lock:
            return cls.shell or cls.make_shell()

    @classmethod
    def build_check(cls):
        with cls.lock:
            return cls.check or cls.make_check()

    @classmethod
    def build_no_helper(cls):
        with cls.lock:
            if cls.no_helper is None:
                root = Scratch.ensure().root / "target-no-helper"
                copy_tree(REPO_ROOT, root, ["scripts"])
                (root / "scripts" / "git_env.py").unlink()
                cls.no_helper = root
            return cls.no_helper

    @classmethod
    def make_python(cls):
        root = Scratch.ensure().root / "target"
        root.mkdir()
        copy_tree(REPO_ROOT, root, ["scripts", "tests/fixtures/predictions",
                                    "tests/fixtures/bench_results", "CMakePresets.json"])
        (root / "results").mkdir(exist_ok=True)
        (root / "results" / "predictions.md").write_text(
            "# Predictions\n\n## P-0001: a fixture's prediction\n\nIt holds.\n", encoding="utf-8")
        (root / ".gitignore").write_text("/build/\n__pycache__/\n", encoding="utf-8")
        own_git("init", "-q", str(root))
        head = commit_all(root, "the target's commit")
        cls.python = TargetInfo(root, head, own_git("-C", str(root), "rev-parse", "--short=12",
                                                     "HEAD").strip(),
                                own_git("-C", str(root), "rev-parse", "--short", "HEAD").strip())
        return cls.python

    @classmethod
    def make_rewordings(cls):
        """The target of the Rewordings case: a history in which a log is reworded at each of
        Rewordings.STEPS, those ids of the earlier history mapped to its commits by its own
        scripts/commit_ids.csv, and its scripts/run_log_rewordings.json listing what each step
        changed, so that the case passes there by reading the log at every step."""
        source = (REPO_ROOT / "scripts" / "test_check_predictions.py").read_text(encoding="utf-8")
        steps = next(ast.literal_eval(node.value) for node in ast.walk(ast.parse(source))
                     if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") == "STEPS")
        root = Scratch.ensure().root / "target-rewordings"
        root.mkdir()
        copy_tree(REPO_ROOT, root, ["scripts"])
        (root / "results").mkdir()
        (root / ".gitignore").write_text("/build/\n__pycache__/\n", encoding="utf-8")
        own_git("init", "-q", str(root))
        log = ["# Run log", "", "| Run | Outcome |", "|---|---|"] + [
            f"| P-{number} | as it was |" for number in range(len(steps))]
        rows, changed = {}, {}

        def commit(number):
            (root / "results" / "run_log.md").write_text("\n".join(log) + "\n", encoding="utf-8")
            (root / "results" / "step.txt").write_text(f"{number}\n", encoding="utf-8")
            return commit_all(root, f"step {number}")

        def digest(line):
            return hashlib.sha256(line.encode("utf-8")).hexdigest()

        for number, (before, after) in enumerate(steps):
            rows[before] = commit(2 * number)
            line = log[4 + number]
            log[4 + number] = f"| P-{number} | reworded |"
            changed[digest(line)] = digest(log[4 + number])
            rows[after] = commit(2 * number + 1)
        (root / "scripts" / "run_log_rewordings.json").write_text(
            json.dumps({"lines": changed}), encoding="utf-8")
        (root / "scripts" / "commit_ids.csv").write_text("".join(
            f"{line}\n" for line in ["cited_id,commit,tree"] + [
                f"{cited},{commit},{own_git('-C', str(root), 'rev-parse', commit + '^{tree}').strip()}"
                for cited, commit in sorted(rows.items())]), encoding="utf-8")
        head = commit_all(root, "the target's map")
        cls.rewordings = TargetInfo(root, head, "", "")
        return cls.rewordings

    @classmethod
    def make_shell(cls):
        root = Scratch.ensure().root / "target-real-day"
        (root / "scripts").mkdir(parents=True)
        for name in ("check_real_day.sh", "git_env.sh"):
            shutil.copy2(REPO_ROOT / "scripts" / name, root / "scripts" / name)
        (root / "scripts" / "data_manifest.json").write_text(
            json.dumps({"days": {"01022020": {"name": "day.itch"}}}), encoding="utf-8")
        (root / "scripts" / "oracle_report.py").write_text("print('-O2')\n", encoding="utf-8")
        for name in ("include/x.hpp", "src/x.cpp", "tools/itch_map_compare.cpp"):
            (root / name).parent.mkdir(parents=True, exist_ok=True)
            (root / name).write_text("// the target's\n", encoding="utf-8")
        tools = root / "build" / "release" / "tools"
        tools.mkdir(parents=True)
        (tools / "itch_map_compare").write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        (tools / "itch_map_compare").chmod(0o755)
        (root / "stubs").mkdir()
        (root / "stubs" / "cmake").write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        (root / "stubs" / "cmake").chmod(0o755)
        own_git("init", "-q", str(root))
        head = commit_all(root, "the target's commit")
        cls.shell = TargetInfo(root, head, "", own_git("-C", str(root), "rev-parse", "--short",
                                                        "HEAD").strip())
        return cls.shell

    @classmethod
    def make_check(cls):
        root = Scratch.ensure().root / "check-template"
        (root / "repo" / "scripts").mkdir(parents=True)
        for name in ("check.sh", "git_env.sh", "symbolizer_env.sh"):
            shutil.copy2(REPO_ROOT / "scripts" / name, root / "repo" / "scripts" / name)
        (root / "stubs").mkdir()
        stub = RECORDING_STUB.replace("@NAMES@", " ".join(Scratch.names))
        for name in ("python3", "cmake", "ctest", "ninja"):
            (root / "stubs" / name).write_text(stub, encoding="utf-8")
            (root / "stubs" / name).chmod(0o755)
        cls.check = root
        return root


@dataclass
class TargetInfo:
    root: Path
    head: str
    short12: str
    short: str


SNIPPETS = {
    "bench_driver_git_commit": (
        "import bench_driver\nresult(bench_driver.git_commit(root, False))\n",
        lambda t: f"{t.short12} (clean)", []),
    "check_predictions_git": (
        "import check_predictions\n"
        "code = check_predictions.main(['--root', str(root), '--require', 'P-0001'])\n"
        "result([code, check_predictions.git(root, 'rev-parse', 'HEAD')])\n",
        lambda t: [0, t.head + "\n"], []),
    "mm_report_git": (
        "import mm_report\n"
        "result([mm_report.git(root, 'status', '--porcelain', '--untracked-files=no'),\n"
        "        mm_report.git(root, 'rev-parse', '--short=12', 'HEAD')])\n",
        lambda t: ["", t.short12], []),
    "as_tables_report_git": (
        "import as_tables_report\n"
        "result([as_tables_report.git(root, 'status', '--porcelain', '--untracked-files=no'),\n"
        "        as_tables_report.git(root, 'rev-parse', '--short=12', 'HEAD')])\n",
        lambda t: ["", t.short12], []),
    "review_report_history": (
        "import review_report\nresult(review_report.history(root))\n", lambda t: True, []),
    "commit_ids_history": (
        "import commit_ids\nstate, commits = commit_ids.history(root)\n"
        "result([state, sorted(commits)])\n",
        lambda t: ["full", [t.head]], []),
    "commit_ids_tracked": (
        "import commit_ids\nresult('scripts/commit_ids.py' in commit_ids.tracked(root))\n",
        lambda t: True, []),
    "demo_git_commit": (
        "import demo\nresult(demo.git_commit(root))\n", lambda t: f"{t.short12} (clean)", []),
    "wasm_bench_the_engine": (
        "import hashlib, wasm_bench\n"
        "local = Path(sys.argv[2])\n"
        "local.mkdir(parents=True)\n"
        "(local / 'itch_demo.mjs').write_text('// a stand-in\\n')\n"
        "(local / 'itch_demo.wasm').write_bytes(b'\\0asm')\n"
        "(local / 'engine.json').write_text(json.dumps({'commit': sys.argv[3],\n"
        "    'wasm_sha256': hashlib.sha256(b'\\0asm').hexdigest()}))\n"
        "result(wasm_bench.the_engine(local, sys.argv[3], False)['commit'])\n",
        lambda t: f"{t.short12} (clean)",
        [lambda t: "{run}/local", lambda t: f"{t.short12} (clean)"]),
    "fault_matrix_git_description": (
        "import fault_matrix\nresult(fault_matrix.git_description(root))\n",
        lambda t: t.short, []),
    "fault_matrix_command_environment": (
        "import os, fault_matrix\n"
        "toy, seen = Path(sys.argv[2]), Path(sys.argv[3])\n"
        "os.environ.update(ITCH_GIT_ENV_TEST_SEEN=str(seen), ITCH_GIT_ENV_TEST_NAMES=sys.argv[5])\n"
        "(toy / 'faults').mkdir(parents=True)\n"
        "seen.mkdir()\n"
        "(toy / 'payload.txt').write_text('good\\n')\n"
        "(toy / 'check.py').write_text(sys.argv[4])\n"
        "(toy / 'faults' / 'toy.json').write_text(json.dumps({'area': 'toy',\n"
        "    'tree': ['check.py', 'payload.txt'], 'faults': [{'id': 'toy-payload',\n"
        "    'breaks': 'the payload', 'check': 'check.py',\n"
        "    'mutations': [{'file': 'payload.txt', 'old': 'good', 'new': 'bad'}],\n"
        "    'command': ['{python}', '{tree}/check.py'],\n"
        "    'expect': {'signature': 'CHECK FAILED'}}]}))\n"
        "code = fault_matrix.main(['--root', str(toy), '--faults-dir', str(toy / 'faults'),\n"
        "    '--build-root', str(toy.parent / 'work'), '--out', str(toy.parent / 'report.md')])\n"
        "result([code, sorted(path.read_text() for path in seen.iterdir())])\n"
        "sys.exit(code)\n",
        lambda t: [0, ["", ""]],
        [lambda t: "{run}/toy", lambda t: "{run}/seen", lambda t: TOY_CHECK,
         lambda t: " ".join(Scratch.names)]),
}


def pieces_of(run_name):
    return [piece for name, pieces in PYTHON_SITES.values() if name == run_name
            for piece in pieces]


class Sites(unittest.TestCase):
    """Each place that starts git, run with the variables pointing at a scratch caller."""

    def expect_clean(self, runs, expected=None, started=True, pieces=(), target=None):
        baseline, *rest = runs
        problems = baseline.problems(expected, started=started, pieces=pieces, target=target)
        if problems:
            self.fail("with no variable set:\n" + baseline.report(problems))
        for run in rest:
            with self.subTest(variables=run.label):
                problems = run.problems(expected, baseline, started, pieces, target)
                if problems:
                    self.fail(run.report(problems))

    def labelled(self, name, argv, cwd, **kwargs):
        def call(label, variables):
            return lambda: run_child(f"{name}-{label}", argv, cwd, variables, **kwargs)
        sets = [("none", {})] + [(label, variables_of(label)) for label in SET_LABELS]
        return in_parallel([call(label, variables) for label, variables in sets])

    def failing(self, name, argv, cwd, modes=FAILURES, **kwargs):
        def call(mode):
            return lambda: (mode, run_child(f"{name}-{mode}", argv, cwd, variables_of("dir-tree"),
                                            mode=mode, **kwargs))
        return in_parallel([call(mode) for mode in modes])

    def expect_stopped(self, results, said=SAID, code=None):
        for mode, run in results:
            with self.subTest(mode=mode):
                problems = []
                if run.code == 0:
                    problems.append("it went on and exited 0")
                elif code is not None and run.code != code:
                    problems.append(f"it exited {run.code}, not {code}")
                if code is not None and "Traceback" in run.output:
                    problems.append("it stopped with a traceback")
                if said[mode] not in flat(run.output) or "git_env" not in run.output:
                    problems.append(f"it did not say {said[mode]!r}")
                others = [start.text() for start in run.starts if not start.query()]
                if others:
                    problems.append("it started git other than the list query:\n  " +
                                    "\n  ".join(others))
                if run.change:
                    problems.append(run.change)
                if problems:
                    self.fail(run.report(problems))

    # Python places, driven in a child from the target.

    def snippet(self, name):
        target = Target.build_python()
        code, expected, args = SNIPPETS[name]
        return ([sys.executable, "-B", "-c", PRELUDE + code, str(target.root),
                 *(arg(target) for arg in args)], target, expected(target))

    def check_snippet(self, name):
        argv, target, expected = self.snippet(name)
        self.expect_clean(self.labelled(name, argv, target.root), expected,
                          pieces=pieces_of(name), target=target.root)

    def check_snippet_fails_closed(self, name):
        argv, target, _ = self.snippet(name)
        self.expect_stopped(self.failing(name, argv, target.root), code=STOP_CODES.get(name))

    def check_unittest(self, name):
        target = getattr(Target, UNITTEST_TARGETS.get(name, "build_python"))()
        script, cases, _ = UNITTEST_SITES[name]
        runs = self.labelled(name, [sys.executable, "-B", str(target.root / script), cases],
                             target.root)
        for run in runs:
            ok = re.search(r"^OK\b.*$", run.output, re.MULTILINE)
            run.result = ok.group(0) if run.code == 0 and ok else f"exit {run.code}"
        self.expect_clean(runs, runs[0].result if runs[0].code == 0 else "OK",
                          pieces=pieces_of(name), target=target.root)

    def check_unittest_fails_closed(self, name):
        target = getattr(Target, UNITTEST_TARGETS.get(name, "build_python"))()
        script, _, case = UNITTEST_SITES[name]
        self.expect_stopped(self.failing(name, [sys.executable, "-B", str(target.root / script),
                                                case], target.root))

    def test_python_places_without_the_helper_stop_at_import(self):
        root = Target.build_no_helper()
        files = sorted({file for file, _ in PYTHON_SITES} |
                       {file for file, _, _ in UNITTEST_SITES.values()})
        runs = in_parallel([lambda file=file: (file, run_child(
            f"no-helper-{Path(file).stem}",
            [sys.executable, "-B", "-c", "import sys; sys.path.insert(0, sys.argv[1]); "
             f"import {Path(file).stem}", str(root / "scripts")],
            root, variables_of("dir-tree"))) for file in files])
        for file, run in runs:
            with self.subTest(file=file):
                problems = []
                if run.code == 0:
                    problems.append("it imported without scripts/git_env.py")
                if "No module named 'git_env'" not in run.output:
                    problems.append("it did not stop at the import of git_env")
                if run.starts:
                    problems.append("it started git:\n  " +
                                    "\n  ".join(start.text() for start in run.starts))
                if run.change:
                    problems.append(run.change)
                if problems:
                    self.fail(run.report(problems))

    # The shell places.

    def stopped_problems(self, run, said, stopped_line):
        problems = []
        if run.code == 0:
            problems.append("it went on and exited 0")
        if said not in flat(run.output) or stopped_line not in flat(run.output):
            problems.append(f"it did not say {said!r} and {stopped_line!r}")
        others = [start.text() for start in run.starts if not start.query()]
        if others:
            problems.append("it started git other than the list query:\n  " + "\n  ".join(others))
        if run.wrote:
            problems.append(f"it wrote {run.wrote}")
        if run.change:
            problems.append(run.change)
        return problems

    def real_day_run(self, label, mode="ok", helper=True):
        """check_real_day.sh --only map on a day of the target's manifest, its tools stand-ins;
        its result is the first line of the raw log's header and its exit status. Each run has
        its own copy of the target, which it alone hashes before and after: the hash shows that
        the run wrote nothing into the tree it ran in and changed nothing of its .git, a stop
        included. Runs side by side on one tree would see each other's git: a `git status`
        makes and removes .git/index.lock, which another run's hash could find in one walk
        and not the next. The copy's index is refreshed by the test's own git first, so that
        the run's `git status` finds the stat data current and has nothing to write."""
        target = Target.build_shell()
        root = Scratch.folder(f"real-day-tree-{label}-{mode}") / "tree"
        shutil.copytree(target.root, root, symlinks=True)
        own_git("-C", str(root), "update-index", "-q", "--refresh")
        if not helper:
            (root / "scripts" / "git_env.sh").unlink()
        bash = Scratch.program("bash")
        # The logs go to the run's own folder, which the script is told of by a wrapper.
        script = ('logs="$1"; shift; ITCH_REAL_DAY_LOGS="$logs/logs" '
                  'ITCH_REAL_DAY_RESULTS="$logs/results" "$@"; code=$?; '
                  'if [ -f "$logs/logs/map_01022020_fresh.log" ]; then '
                  'read -r line <"$logs/logs/map_01022020_fresh.log"; '
                  'echo "RESULT_LINE $line"; fi; '
                  'exit $code')
        rest = Scratch.no_git_path if mode == "notfound" else Scratch.base.get("PATH", os.defpath)
        variables = {} if label == "none" else variables_of(label)
        run = run_child(f"real-day-{label}-{mode}",
                        [bash, "-c", script, "bash", "{run}", bash,
                         str(root / "scripts" / "check_real_day.sh"), "--only", "map", "01022020"],
                        root, variables, mode=mode,
                        path=os.pathsep.join((str(root / "stubs"), rest)),
                        hash_also=[("the run's copy of the target", root)])
        line = next((text[len("RESULT_LINE "):] for text in run.output.splitlines()
                     if text.startswith("RESULT_LINE ")), None)
        run.result = [line, run.code]
        run.wrote = [str(path) for path in (run.folder / "logs", run.folder / "results")
                     if path.exists()] if mode != "ok" or not helper else []
        return run

    def test_check_real_day_sh(self):
        target = Target.build_shell()
        runs = in_parallel([lambda label=label: self.real_day_run(label)
                            for label in ("none", *SET_LABELS)])
        self.expect_clean(runs, [f"run_commit {target.short} (clean)", 0],
                          pieces=SHELL_SITES["scripts/check_real_day.sh"][1])

    def test_check_real_day_sh_fails_closed(self):
        results = in_parallel(
            [lambda mode=mode: (mode, self.real_day_run("dir-tree", mode)) for mode in FAILURES]
            + [lambda: ("absent", self.real_day_run("dir-tree", helper=False))])
        said = {**SAID, "absent": "scripts/git_env.sh could not be read"}
        for mode, run in results:
            with self.subTest(mode=mode):
                problems = self.stopped_problems(run, said[mode], "nothing was run")
                if problems:
                    self.fail(run.report(problems))

    def check_sh_run(self, label, mode="ok", helper=True):
        """check.sh --only gates in a scratch copy, its tools stand-ins that record which listed
        variables each was started with."""
        template = Target.build_check()
        folder = Scratch.folder(f"check-sh-{label}-{mode}")
        shutil.copytree(template, folder / "check", symlinks=True)
        repo, stubs = folder / "check" / "repo", folder / "check" / "stubs"
        if not helper:
            (repo / "scripts" / "git_env.sh").unlink()
        records = folder / "check" / "records"
        records.mkdir()
        bash = Scratch.program("bash")
        rest = Scratch.no_git_path if mode == "notfound" else "/usr/bin:/bin"
        variables = {} if label == "none" else variables_of(label)
        stopping = mode != "ok" or not helper
        run = run_child(f"check-sh-{label}-{mode}",
                        [bash, str(repo / "scripts" / "check.sh"), "--only", "gates"],
                        repo, variables, mode=mode, extra={"STUB_RECORDS": str(records)},
                        path=os.pathsep.join((str(stubs), rest)),
                        hash_also=[("the check's scratch copy", repo)] if stopping else [])
        seen = sorted(line.strip() for path in records.iterdir()
                      for line in path.read_text(encoding="utf-8").splitlines())
        run.result = [run.code, seen]
        run.wrote = [str(repo / "build")] if stopping and (repo / "build").exists() else []
        return run

    def test_check_sh(self):
        runs = in_parallel([lambda label=label: self.check_sh_run(label)
                            for label in ("none", *SET_LABELS)])
        # A launcher starts no git of its own: its children's records show its clearing.
        # The gates stage starts three: gates.py, test_gates.py and check_commit_ids.py.
        self.expect_clean(runs, [0, ["python3", "python3", "python3"]], started=False)

    def test_check_sh_fails_closed(self):
        results = in_parallel([lambda mode=mode: (mode, self.check_sh_run("dir-tree", mode))
                               for mode in FAILURES] +
                              [lambda: ("absent", self.check_sh_run("dir-tree", helper=False))])
        said = {**SAID, "absent": "scripts/git_env.sh could not be read"}
        for mode, run in results:
            with self.subTest(mode=mode):
                problems = self.stopped_problems(run, said[mode], "no stage was run")
                if run.result[1]:
                    problems.append(f"a stage ran: {run.result[1]}")
                if problems:
                    self.fail(run.report(problems))


def add_site_tests():
    for name in SNIPPETS:
        setattr(Sites, f"test_{name}", lambda self, name=name: self.check_snippet(name))
        setattr(Sites, f"test_{name}_fails_closed",
                lambda self, name=name: self.check_snippet_fails_closed(name))
    for name in UNITTEST_SITES:
        setattr(Sites, f"test_{name}", lambda self, name=name: self.check_unittest(name))
        setattr(Sites, f"test_{name}_fails_closed",
                lambda self, name=name: self.check_unittest_fails_closed(name))


add_site_tests()


# ---- the configure

class CMakeConfigure(unittest.TestCase):
    """This project's CMakeLists.txt, configured for real into scratch build folders."""

    DEPENDENCIES = ("benchmark", "hdr_histogram", "mimalloc")
    # As small as the check allows: no tests, tools or fuzz targets; the benchmarks, which take
    # the benchmark library, and mimalloc, whose describe runs in a tree with a .git.
    OPTIONS = ("-DITCH_BUILD_TESTS=OFF", "-DITCH_BUILD_TOOLS=OFF", "-DITCH_BUILD_FUZZ=OFF",
               "-DITCH_BUILD_BENCH=ON", "-DITCH_MIMALLOC=ON")
    VERSION = re.compile(r"^-- Google Benchmark version: (\S+), normalized to (\S+)$", re.MULTILINE)
    NOTHING = "git environment: no git can be started"

    @classmethod
    def setUpClass(cls):
        scratch = Scratch.ensure()
        path = scratch.base.get("PATH", os.defpath)
        cmake = Scratch.program("cmake")
        if cmake is None:
            raise AssertionError("test_git_env: cmake is not on PATH, so the configure cannot be "
                                 "checked; put cmake on PATH (it is not skipped)")
        cls.cmake = cmake
        # Ninja where it is on PATH, else make's generator; with neither, say so here rather
        # than let every configure fail on CMake's own message about a missing build program.
        if shutil.which("ninja", path=path):
            cls.generator = ["-G", "Ninja"]
        elif shutil.which("make", path=path):
            cls.generator = ["-G", "Unix Makefiles"]
        else:
            raise AssertionError("test_git_env: neither ninja nor make is on PATH, so the "
                                 "configure cannot be checked; put one on PATH (it is not "
                                 "skipped)")
        root = scratch.root / "cmake"
        root.mkdir()
        names = ["CMakeLists.txt", "CMakePresets.json", "cmake", "src", "include", "bench"]
        cls.with_git = root / "with-git"
        cls.exported = root / "exported"
        cls.no_helper = root / "no-helper"
        for tree in (cls.with_git, cls.exported, cls.no_helper):
            tree.mkdir()
            copy_tree(REPO_ROOT, tree, names)
        (cls.no_helper / "cmake" / "ItchGitEnv.cmake").unlink()
        own_git("init", "-q", str(cls.with_git))
        commit_all(cls.with_git, "the target's commit")
        cls.sources = cls.dependency_sources(root / "deps")
        if len(cls.sources) < len(cls.DEPENDENCIES):
            cls.sources = cls.fetched_once(root)

    @classmethod
    def dependency_sources(cls, deps):
        """-DFETCHCONTENT_SOURCE_DIR_<NAME> for each dependency a build folder of this tree, or
        of one it is inside, has fetched. Each is copied first, so that the configure reads
        no file inside a work tree: the benchmark library runs `git describe --dirty` in its
        own source folder, which in a build folder would read, and refresh the index of, the
        repository around it. Otherwise the configure fetches it, as any fresh one does."""
        found = []
        deps.mkdir()
        for name in cls.DEPENDENCIES:
            for folder in (REPO_ROOT, *REPO_ROOT.parents):
                builds = folder / "build"
                if not (folder / "CMakeLists.txt").is_file() or not builds.is_dir():
                    continue
                candidates = sorted(builds.glob(f"*/_deps/{name}-src/CMakeLists.txt"),
                                    key=lambda p: (p.parts[-4] != "release", str(p)))
                if candidates:
                    copy = deps / f"{name}-src"
                    shutil.copytree(candidates[0].parent, copy, symlinks=True,
                                    ignore=shutil.ignore_patterns(".git"))
                    found.append(f"-DFETCHCONTENT_SOURCE_DIR_{name.upper()}={copy}")
                    break
        return found

    @classmethod
    def fetched_once(cls, root):
        """Where no build folder has them, one configure with no variable set fetches the
        dependencies, as any fresh configure does, and the rest read its copies: configures
        running side by side would each write the same archive into the tree's download
        folder."""
        build = root / "build-fetch"
        argv = [cls.cmake, "-S", str(cls.exported), "-B", str(build), *cls.generator,
                *cls.OPTIONS]
        run = run_child("cmake-fetch", argv, cls.exported)
        sources = [f"-DFETCHCONTENT_SOURCE_DIR_{name.upper()}={build / '_deps' / f'{name}-src'}"
                   for name in cls.DEPENDENCIES]
        missing = [name for name in cls.DEPENDENCIES
                   if not (build / "_deps" / f"{name}-src" / "CMakeLists.txt").is_file()]
        if run.code != 0 or missing:
            raise AssertionError("test_git_env: no build folder has the dependencies, and a "
                                 f"configure could not fetch {missing or 'them'}:\n"
                                 + "\n".join(run.output.splitlines()[-20:]))
        return sources

    def configure(self, label, tree, variables=None, mode="ok", path=None, extra=(), env=None):
        build = Scratch.root / "cmake" / f"build-{label}"
        self.assertFalse(build.exists())
        argv = [self.cmake, "-S", str(tree), "-B", str(build), *self.generator, *self.OPTIONS,
                *self.sources, *extra]
        run = run_child(f"cmake-{label}", argv, tree, variables, mode=mode, path=path,
                        extra=env)
        found = self.VERSION.search(run.output)
        run.version_line = found.group(0) if found else None
        commands = build / "compile_commands.json"
        defines = commands.read_text(encoding="utf-8") if commands.is_file() else ""
        run.result = [found.group(1) if found else None, "MI_GIT_DESCRIBE" in defines]
        run.describes = [start for start in run.starts if start.argv[:1] == ["describe"]]
        return run

    def expect_configured(self, runs, mimalloc_describes, nothing_to_clear=False):
        baseline, *rest = runs
        for run in runs:
            with self.subTest(variables=run.label):
                problems = []
                if run.code != 0:
                    problems.append("the configure failed")
                carried = [start for start in run.starts if start.variables]
                if carried:
                    problems.append("git was started with git's repository-location variables:\n"
                                    + "\n".join("  " + start.text() for start in carried))
                if not nothing_to_clear:
                    if not any("--match" in start.argv for start in run.describes):
                        problems.append("the benchmark library started no `git describe`, so "
                                        "this test no longer shows its clearing: it must be "
                                        "changed to show it some other way")
                    if mimalloc_describes and not any(start.argv == ["describe"]
                                                      for start in run.describes):
                        problems.append("mimalloc started no `git describe` in a tree with a "
                                        ".git, so this test no longer shows its clearing")
                elif self.NOTHING not in flat(run.output):
                    problems.append(f"the configure did not say {self.NOTHING!r}")
                if run.version_line is None:
                    problems.append("no \"Google Benchmark version:\" line")
                elif CALLER_TAG[1:] in run.version_line:
                    problems.append(f"the benchmark library took the caller's tag as its "
                                    f"version: {run.version_line}")
                if run is not baseline and run.result != baseline.result:
                    problems.append(f"it gave version and MI_GIT_DESCRIBE {run.result}, and with "
                                    f"no variable set {baseline.result}: {run.version_line}")
                if run.result[1]:
                    problems.append("mimalloc was given MI_GIT_DESCRIBE")
                if run.change:
                    problems.append(run.change)
                if problems:
                    self.fail(run.report(problems + [f"  version line: {run.version_line}"]))

    def test_a_tree_with_its_own_git(self):
        runs = in_parallel([lambda: self.configure("with-git-none", self.with_git)] +
                           [lambda label=label: self.configure(f"with-git-{label}", self.with_git,
                                                               variables_of(label))
                            for label in ("index", "tree", "dir-tree", "every")], CMAKE_JOBS)
        self.expect_configured(runs, mimalloc_describes=True)

    def test_an_exported_tree(self):
        runs = in_parallel([lambda: self.configure("exported-none", self.exported),
                            lambda: self.configure("exported-dir-tree", self.exported,
                                                   variables_of("dir-tree"))], CMAKE_JOBS)
        self.expect_configured(runs, mimalloc_describes=False)

    def test_a_machine_without_git(self):
        """Simulated: git is on no folder of PATH, and CMAKE_DISABLE_FIND_PACKAGE_Git turns off
        find_package(Git), the finder the helper and both libraries use; or the finder is given
        a git, as a cached one, that cannot be started."""
        missing = Scratch.root / "cmake" / "no-such" / "git"
        runs = in_parallel([lambda: self.configure("exported-none-2", self.exported),
                            lambda: self.configure("no-git", self.exported,
                                                   variables_of("dir-tree"), mode="notfound",
                                                   extra=["-DCMAKE_DISABLE_FIND_PACKAGE_Git=ON"]),
                            lambda: self.configure("cached-git", self.exported,
                                                   variables_of("dir-tree"), mode="notfound",
                                                   extra=[f"-DGIT_EXECUTABLE={missing}"])],
                           CMAKE_JOBS)
        baseline, *rest = runs
        for run in rest:
            with self.subTest(case=run.label):
                if run.code != 0 or self.NOTHING not in flat(run.output):
                    self.fail(run.report(["the configure did not succeed saying there is "
                                          "nothing to clear"]))
                self.assertEqual(run.result, baseline.result, run.version_line)
                self.assertEqual(run.change, "")

    def test_git_found_only_by_cmakes_finder(self):
        """git on no folder of PATH, but the stand-in where find_package(Git) looks first."""
        def finder(label, variables):
            def go():
                folder = Scratch.root / "cmake" / f"finder-{label}"
                folder.mkdir()
                bin_dir = stand_in(folder, "ok")
                run = self.configure(f"finder-{label}", self.with_git, variables,
                                     mode="notfound", extra=[f"-DCMAKE_PROGRAM_PATH={bin_dir}"])
                run.starts = read_starts(folder)
                run.describes = [start for start in run.starts if start.argv[:1] == ["describe"]]
                return run
            return go
        runs = in_parallel([finder("none", {}), finder("dir-tree", variables_of("dir-tree"))],
                           CMAKE_JOBS)
        self.expect_configured(runs, mimalloc_describes=True)
        for run in runs:
            self.assertTrue(any(start.query() for start in run.starts),
                            "the helper did not ask the git the finder found for the list")

    def test_a_name_only_the_finders_git_lists_reaches_no_git(self):
        """git by name gives git's list, and the git CMake's finder names, which the fetched
        code starts, lists NEWER_NAME as well, as a git of another version would: none of the
        finder's git's starts holds NEWER_NAME or a name on git's list."""
        self.assertNotIn(NEWER_NAME, Scratch.names, "git now lists the test's extra name")
        folder = Scratch.root / "cmake" / "finder-longer"
        folder.mkdir()
        bin_dir = stand_in(folder, "longer")
        run = self.configure("finder-longer", self.with_git, variables_of("dir-tree"),
                             extra=[f"-DCMAKE_PROGRAM_PATH={bin_dir}"],
                             env={NEWER_NAME: "the caller's"})
        finders = read_starts(folder)
        problems = []
        if run.code != 0:
            problems.append("the configure failed")
        if not any(start.argv[:1] == ["describe"] for start in finders):
            problems.append("the finder's git was not started for the fetched code's `git "
                            "describe`, so this test no longer shows the git it starts")
        held = [start.text() for start in finders if NEWER_NAME in start.git_variables]
        if held:
            problems.append(f"the git the finder names, which the fetched code starts, was "
                            f"started with {NEWER_NAME}, which only its list holds:\n  " +
                            "\n  ".join(held))
        carried = [start.text() for start in run.starts + finders if start.variables]
        if carried:
            problems.append("git was started with git's repository-location variables:\n  " +
                            "\n  ".join(carried))
        if run.change:
            problems.append(run.change)
        if problems:
            self.fail(run.report(problems))

    # With no git by name, CMake's finder is kept out of the system's folders too, where a git
    # may be.
    NO_SYSTEM_GIT = "-DCMAKE_FIND_USE_CMAKE_SYSTEM_PATH=FALSE"

    def root_configure(self, label, mode="ok", new=True, var=False):
        """A configure with dir-tree's variables and NEWER_NAME set, and a stand-in of mode
        "longer" in the folder GIT_ROOT names, as a variable of the environment or, with var,
        given with -D; with new, CMP0144 made NEW where a policy version leaves it unset, as the
        fetched code's do, so that its finder searches GIT_ROOT; with mode "notfound", no git on
        PATH and CMake's finder kept out of the system's folders: (the run, the GIT_ROOT
        stand-in's starts)."""
        self.assertNotIn(NEWER_NAME, Scratch.names, "git now lists the test's extra name")
        upper = Scratch.root / "cmake" / f"{label}-upper-root"
        upper.mkdir()
        stand_in(upper, "longer")
        env = {NEWER_NAME: "the caller's"}
        extra = ["-DCMAKE_POLICY_DEFAULT_CMP0144=NEW"] if new else []
        if var:
            extra.append(f"-DGIT_ROOT={upper}")
        else:
            env["GIT_ROOT"] = str(upper)
        if mode == "notfound":
            extra.append(self.NO_SYSTEM_GIT)
        run = self.configure(label, self.with_git, variables_of("dir-tree"), mode=mode,
                             extra=extra, env=env)
        return run, read_starts(upper)

    @staticmethod
    def root_problems(run, upper, listed=True):
        """What no configure may do: fail, start a git with a name on git's list set, or with
        NEWER_NAME where the GIT_ROOT git is the one whose list is taken (listed), or change the
        caller."""
        problems = [] if run.code == 0 else ["the configure failed"]
        held = [start.text() for start in run.starts + upper
                if (listed and NEWER_NAME in start.git_variables) or start.variables]
        if held:
            problems.append(f"git was started with {NEWER_NAME}, which only the GIT_ROOT git "
                            "lists, or with git's repository-location variables:\n  " +
                            "\n  ".join(held))
        if run.change:
            problems.append(run.change)
        return problems

    def test_a_name_only_the_git_root_git_lists_reaches_no_git(self):
        """CMP0144 NEW for the fetched code, so its finder names the git in the folder GIT_ROOT
        points at before git by name, which answers: the fetched code starts that git, as it
        does without the helper, the helper has asked it, and NEWER_NAME, which only its list
        holds, reaches no start of any git."""
        run, upper = self.root_configure("upper-root")
        problems = self.root_problems(run, upper)
        if not any(start.query() for start in upper):
            problems.append("the helper did not ask the git in the folder GIT_ROOT points at")
        if not any(start.argv[:1] == ["describe"] for start in upper):
            problems.append("the fetched code did not start the git in the folder GIT_ROOT "
                            "points at, which its finder names first")
        if problems:
            self.fail(run.report(problems))

    def test_with_no_git_by_name_the_git_root_git_is_found_and_asked(self):
        """CMP0144 NEW for the fetched code, no git on PATH, CMake's finder kept out of the
        system's folders, and a git in the folder GIT_ROOT points at: the fetched code's finder
        names it, so the helper's finds it, asks it and clears its names, and does not say that
        no git can be started."""
        run, upper = self.root_configure("upper-root-no-git", mode="notfound")
        problems = self.root_problems(run, upper)
        if self.NOTHING in flat(run.output):
            problems.append(f"the configure said {self.NOTHING!r}")
        if not any(start.query() for start in upper):
            problems.append("the helper did not ask the git in the folder GIT_ROOT points at")
        if not any(start.argv[:1] == ["describe"] for start in upper):
            problems.append("the fetched code did not start the git in the folder GIT_ROOT "
                            "points at, so this test no longer shows the git it starts")
        if problems:
            self.fail(run.report(problems))

    def test_git_root_steers_the_helper_only_where_it_steers_the_fetched_code(self):
        """CMP0144 left unset, as the fetched code's policy versions leave it, so its finder
        searches no GIT_ROOT: given with -D, with git by name, the fetched code starts git by
        name and the GIT_ROOT git is never started; of the environment, with no git on PATH and
        the finder kept out of the system's folders, no git is started at all and the configure
        says so."""
        runs = in_parallel([lambda: self.root_configure("upper-root-var", new=False, var=True),
                            lambda: self.root_configure("upper-root-unset-no-git", new=False,
                                                        mode="notfound")], CMAKE_JOBS)
        for (run, upper), by_name in zip(runs, (True, False)):
            with self.subTest(case=run.label):
                problems = self.root_problems(run, upper, listed=False)
                if upper:
                    problems.append("the git in the folder GIT_ROOT points at was started:\n  " +
                                    "\n  ".join(start.text() for start in upper))
                if by_name and not any(start.argv[:1] == ["describe"] for start in run.starts):
                    problems.append("the fetched code did not start git by name")
                if not by_name and (run.starts or self.NOTHING not in flat(run.output)):
                    problems.append(f"a git was started, or the configure did not say "
                                    f"{self.NOTHING!r}")
                if problems:
                    self.fail(run.report(problems))

    def test_no_list_stops_the_configure(self):
        modes = [mode for mode in HELPER_FAILURES if mode != "notfound"]
        runs = in_parallel([lambda mode=mode: (mode, self.configure(
            f"stopped-{mode}", self.with_git, variables_of("dir-tree"), mode=mode))
                            for mode in modes], CMAKE_JOBS)
        for mode, run in runs:
            with self.subTest(mode=mode):
                problems = []
                if run.code == 0:
                    problems.append("the configure went on and succeeded")
                if "git environment:" not in run.output or \
                        CMAKE_SAID[mode] not in cmake_errors(run.output):
                    problems.append(f"it did not stop with a CMake Error saying "
                                    f"{CMAKE_SAID[mode]!r}")
                others = [start.text() for start in run.starts if not start.query()]
                if others:
                    problems.append("git was started other than for the list:\n  " +
                                    "\n  ".join(others))
                if run.change:
                    problems.append(run.change)
                if problems:
                    self.fail(run.report(problems))

    def test_a_git_killed_on_the_list_query_stops_the_configure(self):
        """A stand-in that answers --version and kills itself with a signal on the list query:
        found by the finder (it is on CMAKE_PROGRAM_PATH and first on PATH), or, with the finder
        turned off, by name only, which the helper's `git --version` tells from no git."""
        cases = [(f"killed-{signal}", f"killed-{signal}", ["-DCMAKE_PROGRAM_PATH={run}/bin"])
                 for signal in ("SEGV", "TERM", "KILL")]
        cases.append(("killed-no-finder", "killed-SEGV", ["-DCMAKE_DISABLE_FIND_PACKAGE_Git=ON"]))
        runs = in_parallel([lambda label=label, mode=mode, extra=extra: (label, self.configure(
            f"stopped-{label}", self.with_git, variables_of("dir-tree"), mode=mode, extra=extra))
            for label, mode, extra in cases], CMAKE_JOBS)
        for label, run in runs:
            with self.subTest(case=label):
                problems = []
                if run.code == 0:
                    problems.append("the configure went on and succeeded")
                errors = cmake_errors(run.output)
                if not all(said in errors for said in UNFINISHED) or \
                        "rev-parse --local-env-vars" not in errors:
                    problems.append(f"it did not stop with a CMake Error saying {UNFINISHED!r}")
                if not any(start.query() for start in run.starts):
                    problems.append("the stand-in was never asked for the list")
                others = [start.text() for start in run.starts
                          if not start.query() and start.argv[:1] != ["--version"]]
                carried = [start.text() for start in run.starts if start.variables]
                if others or carried:
                    problems.append("git was started after the list query, or with listed "
                                    "variables:\n  " + "\n  ".join(others + carried))
                if run.change:
                    problems.append(run.change)
                if problems:
                    self.fail(run.report(problems))

    def test_a_cached_git_that_cannot_run_stops_the_configure(self):
        """A file that exists and is not a program, given as GIT_EXECUTABLE, with no git on
        PATH: a git the finder names that exists, which the helper does not take for none."""
        unrunnable = Scratch.root / "cmake" / "not-a-program" / "git"
        unrunnable.parent.mkdir()
        unrunnable.write_text("not a program\n", encoding="utf-8")
        unrunnable.chmod(0o644)
        run = self.configure("unrunnable-git", self.exported, variables_of("dir-tree"),
                             mode="notfound", extra=[f"-DGIT_EXECUTABLE={unrunnable}"])
        errors = cmake_errors(run.output)
        problems = []
        if run.code == 0:
            problems.append("the configure went on and succeeded")
        if not all(said in errors for said in UNFINISHED) or str(unrunnable) not in errors:
            problems.append(f"it did not stop with a CMake Error naming {unrunnable} and saying "
                            f"{UNFINISHED!r}")
        if self.NOTHING in flat(run.output):
            problems.append("it took a git that exists for no git")
        if problems:
            self.fail(run.report(problems))

    def test_a_finders_git_that_cannot_be_started_stops_the_configure(self):
        """git by name gives its list, and the git the finder names, given as GIT_EXECUTABLE,
        exists and cannot be started: a file that is not a program, or a directory. The
        configure stops with the helper's message naming that git, and starts no git but for
        the list by name."""
        folder = Scratch.root / "cmake" / "unstartable-with-git-by-name"
        (folder / "directory" / "git").mkdir(parents=True)
        (folder / "file").mkdir()
        (folder / "file" / "git").write_text("not a program\n", encoding="utf-8")
        (folder / "file" / "git").chmod(0o644)
        runs = in_parallel([lambda kind=kind: self.configure(
            f"unstartable-{kind}-with-git-by-name", self.with_git, variables_of("dir-tree"),
            extra=[f"-DGIT_EXECUTABLE={folder / kind / 'git'}"])
            for kind in ("file", "directory")], CMAKE_JOBS)
        for kind, run in zip(("file", "directory"), runs):
            with self.subTest(case=kind):
                unstartable = folder / kind / "git"
                errors = cmake_errors(run.output)
                problems = []
                if run.code == 0:
                    problems.append("the configure went on and succeeded")
                if not all(said in errors for said in UNFINISHED) or str(unstartable) not in errors:
                    problems.append(f"it did not stop with a CMake Error naming {unstartable} "
                                    f"and saying {UNFINISHED!r}")
                if [start.argv for start in run.starts] != [QUERY_ARGS]:
                    problems.append("git was started other than once, for the list by name:\n  " +
                                    "\n  ".join(start.text() for start in run.starts))
                if run.change:
                    problems.append(run.change)
                if problems:
                    self.fail(run.report(problems))

    def test_a_tree_without_the_helper_stops_at_the_include(self):
        """Without cmake/ItchGitEnv.cmake the configure stops at its include, with the stop's
        message in a CMake Error, before any dependency: no git is started at all."""
        build = Scratch.root / "cmake" / "build-no-helper"
        run = self.configure("no-helper", self.no_helper, variables_of("dir-tree"))
        errors = cmake_errors(run.output)
        problems = []
        if run.code == 0:
            problems.append("the configure went on without cmake/ItchGitEnv.cmake")
        if MISSING_HELPER not in errors:
            problems.append(f"it did not stop with a CMake Error saying {MISSING_HELPER!r}")
        if "include could not find" in errors:
            problems.append("CMake gave its own error for the include too")
        if run.starts:
            problems.append("git was started:\n  " +
                            "\n  ".join(start.text() for start in run.starts))
        generated = [name for name in ("build.ninja", "Makefile") if (build / name).exists()]
        if generated:
            problems.append(f"it generated {generated}")
        if run.change:
            problems.append(run.change)
        if problems:
            self.fail(run.report(problems))

if __name__ == "__main__":
    unittest.main()
